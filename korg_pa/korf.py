"""Read-only parser and lossless container serializer for Korg Pa-series KORF files.

Verified against 290/290 binary files in real Korg Pa600 .SET fixtures
(`34-1.SET` and `NEWNAME.SET`).

Container structure (all integer fields are big-endian):
  - Outer envelope:
      tag   = b"\\x01\\x00\\x01\\x14" (4 bytes)
      len   = uint32 BE (file_size - 8)
  - Inner TLV sequence:
      [0] Header chunk: tag = b"\\x02\\x00\\x00\\x18", len = 12,
          payload = b"\\x0b\\x00\\x00\\x00\\x00\\x00\\x00KORF\\x00"
      [1] TOC chunk:
          - tag = b"\\x05\\x00\\x00\\x18": N fixed 24-byte entries
            (18-byte NUL-padded Latin-1 name + 6-byte metadata:
             [type_id, bank_id, slot_index, sub0, sub1, sub2])
          - tag = b"\\x05\\x01\\x01\\x18": N variable-length TLV records
            (uint16 record_len, uint16 field_count,
             repeated (uint16 field_id, uint16 field_len, bytes),
             4-byte trailing ID/checksum)
      [2..-2] Data chunks: N chunks corresponding 1:1 with TOC entries.
          Bit 0x20 in tag[3] indicates OC31/OC32 compressed payload.
      [-1] Footer offset table: tag = b"\\xfe\\x00\\x00\\x18",
          payload = b"KBEG" + (N+1) * uint32 BE file offsets (TOC + N data chunks)
                    + b"KEND" + uint32 BE (N+1)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct
from typing import Dict, List, Optional, Tuple

OUTER_TAG = b"\x01\x00\x01\x14"
HEADER_TAG = b"\x02\x00\x00\x18"
TOC_FIXED_TAG = b"\x05\x00\x00\x18"
TOC_VAR_TAG = b"\x05\x01\x01\x18"
FOOTER_TAG = b"\xfe\x00\x00\x18"

RESOURCE_TYPE_NAMES: Dict[int, str] = {
    0x01: "Performance",
    0x02: "Style",
    0x03: "GlobalSub",
    0x04: "Sound",
    0x05: "Multisample",
    0x06: "PCM",
    0x07: "StylePerf/STS",
    0x09: "Pad",
    0x0B: "SongBookEntry",
    0x0C: "SongBookList",
    0x13: "LimiterPreset",
}


class KorfParseError(ValueError):
    """Raised when a KORF container fails structural validation."""


@dataclass(frozen=True)
class KorfHeader:
    tag: bytes
    raw_payload: bytes

    @property
    def magic(self) -> bytes:
        return self.raw_payload[7:11]


@dataclass(frozen=True)
class KorfTocEntry:
    index: int
    name: str
    resource_type: int
    bank_id: int
    slot_index: int
    extra_meta: bytes
    # For variable-length TOC (05010118), preserve parsed fields & 4-byte trailer
    var_fields: Tuple[Tuple[int, bytes], ...] = ()
    var_trailer: bytes = b""
    # Raw entry bytes for exact inspection / round-trip verification
    raw_entry: bytes = b""

    @property
    def resource_type_name(self) -> str:
        return RESOURCE_TYPE_NAMES.get(self.resource_type, f"Unknown(0x{self.resource_type:02X})")


@dataclass(frozen=True)
class KorfChunk:
    offset: int
    tag: bytes
    payload: bytes

    @property
    def is_compressed(self) -> bool:
        return bool(self.tag[3] & 0x20)

    @property
    def compression_magic(self) -> Optional[str]:
        if len(self.payload) >= 4 and self.payload[:4] in (b"OC31", b"OC32"):
            return self.payload[:4].decode("ascii")
        return None


@dataclass
class KorfFile:
    source_path: Optional[Path]
    header: KorfHeader
    toc_tag: bytes
    toc_raw: bytes
    toc_entries: List[KorfTocEntry]
    data_chunks: List[KorfChunk]
    footer_offsets: List[int] = field(default_factory=list)

    @property
    def entry_count(self) -> int:
        return len(self.toc_entries)


def _parse_fixed_toc(toc_raw: bytes) -> List[KorfTocEntry]:
    if len(toc_raw) % 24 != 0:
        raise KorfParseError(
            f"Fixed TOC length {len(toc_raw)} is not a multiple of 24 bytes"
        )
    entries: List[KorfTocEntry] = []
    for idx in range(len(toc_raw) // 24):
        rec = toc_raw[idx * 24 : (idx + 1) * 24]
        name_bytes = rec[:18].split(b"\x00", 1)[0]
        name = name_bytes.decode("latin-1")
        meta = rec[18:24]
        entries.append(
            KorfTocEntry(
                index=idx,
                name=name,
                resource_type=meta[0],
                bank_id=meta[1],
                slot_index=meta[2],
                extra_meta=meta[3:6],
                raw_entry=rec,
            )
        )
    return entries


def _parse_var_toc(toc_raw: bytes) -> List[KorfTocEntry]:
    entries: List[KorfTocEntry] = []
    pos = 0
    idx = 0
    while pos < len(toc_raw):
        if pos + 2 > len(toc_raw):
            raise KorfParseError(f"Truncated var-TOC record length at 0x{pos:X}")
        rec_len = struct.unpack(">H", toc_raw[pos : pos + 2])[0]
        if pos + 2 + rec_len > len(toc_raw):
            raise KorfParseError(
                f"Var-TOC record length {rec_len} exceeds TOC bounds at 0x{pos:X}"
            )
        rec = toc_raw[pos + 2 : pos + 2 + rec_len]
        raw_entry = toc_raw[pos : pos + 2 + rec_len]
        pos += 2 + rec_len

        if len(rec) < 2:
            raise KorfParseError(f"Var-TOC record {idx} too short for field count")
        nfields = struct.unpack(">H", rec[0:2])[0]
        rpos = 2
        fields: List[Tuple[int, bytes]] = []
        name = ""
        res_type = 0
        bank_id = 0
        slot_index = 0
        extra_meta = b""

        for _ in range(nfields):
            if rpos + 4 > len(rec):
                raise KorfParseError(f"Truncated field header in var-TOC record {idx}")
            fid, flen = struct.unpack(">HH", rec[rpos : rpos + 4])
            if rpos + 4 + flen > len(rec):
                raise KorfParseError(f"Truncated field payload in var-TOC record {idx}")
            fval = rec[rpos + 4 : rpos + 4 + flen]
            rpos += 4 + flen
            fields.append((fid, fval))
            if fid == 2:
                name = fval.split(b"\x00", 1)[0].decode("latin-1")
            elif fid == 0 and len(fval) >= 3:
                res_type, bank_id, slot_index = fval[0], fval[1], fval[2]
            elif fid == 1:
                extra_meta = fval

        trailer = rec[rpos:]
        if len(trailer) != 4:
            raise KorfParseError(
                f"Expected 4-byte trailer in var-TOC record {idx}, got {len(trailer)} bytes"
            )

        entries.append(
            KorfTocEntry(
                index=idx,
                name=name,
                resource_type=res_type,
                bank_id=bank_id,
                slot_index=slot_index,
                extra_meta=extra_meta,
                var_fields=tuple(fields),
                var_trailer=trailer,
                raw_entry=raw_entry,
            )
        )
        idx += 1

    return entries


def parse_korf_bytes(data: bytes, source_path: Optional[Path] = None) -> KorfFile:
    """Parse and validate a KORF container from raw bytes."""
    if len(data) < 8:
        raise KorfParseError(f"File too short ({len(data)} bytes)")
    if data[:4] != OUTER_TAG:
        raise KorfParseError(
            f"Unexpected outer tag {data[:4].hex()} (expected {OUTER_TAG.hex()})"
        )
    outer_len = struct.unpack(">I", data[4:8])[0]
    if outer_len != len(data) - 8:
        raise KorfParseError(
            f"Outer length mismatch: header={outer_len}, actual={len(data) - 8}"
        )

    pos = 8
    raw_chunks: List[KorfChunk] = []
    while pos < len(data):
        if pos + 8 > len(data):
            raise KorfParseError(f"Truncated chunk header at 0x{pos:X}")
        tag = data[pos : pos + 4]
        clen = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        if pos + 8 + clen > len(data):
            raise KorfParseError(
                f"Chunk {tag.hex()} at 0x{pos:X} length {clen} exceeds file size {len(data)}"
            )
        payload = data[pos + 8 : pos + 8 + clen]
        raw_chunks.append(KorfChunk(offset=pos, tag=tag, payload=payload))
        pos += 8 + clen

    if len(raw_chunks) < 3:
        raise KorfParseError(f"Expected at least 3 inner chunks, found {len(raw_chunks)}")

    hdr_chunk = raw_chunks[0]
    toc_chunk = raw_chunks[1]
    footer_chunk = raw_chunks[-1]
    data_chunks = raw_chunks[2:-1]

    if hdr_chunk.tag != HEADER_TAG:
        raise KorfParseError(f"Unexpected header chunk tag {hdr_chunk.tag.hex()}")
    if hdr_chunk.payload[7:11] != b"KORF":
        raise KorfParseError(f"Missing KORF magic in header chunk: {hdr_chunk.payload.hex()}")

    if toc_chunk.tag == TOC_FIXED_TAG:
        toc_entries = _parse_fixed_toc(toc_chunk.payload)
    elif toc_chunk.tag == TOC_VAR_TAG:
        toc_entries = _parse_var_toc(toc_chunk.payload)
    else:
        raise KorfParseError(f"Unknown TOC chunk tag {toc_chunk.tag.hex()}")

    if len(toc_entries) != len(data_chunks):
        raise KorfParseError(
            f"TOC entry count ({len(toc_entries)}) != data chunk count ({len(data_chunks)})"
        )

    if footer_chunk.tag != FOOTER_TAG:
        raise KorfParseError(f"Unexpected footer chunk tag {footer_chunk.tag.hex()}")
    fpayload = footer_chunk.payload
    if len(fpayload) < 12 or fpayload[:4] != b"KBEG" or fpayload[-8:-4] != b"KEND":
        raise KorfParseError("Malformed KBEG/KEND footer chunk")
    offset_count = struct.unpack(">I", fpayload[-4:])[0]
    if len(fpayload) != 12 + offset_count * 4:
        raise KorfParseError(
            f"Footer length {len(fpayload)} does not match offset_count {offset_count}"
        )
    footer_offsets = list(struct.unpack(f">{offset_count}I", fpayload[4 : 4 + offset_count * 4]))
    expected_offsets = [toc_chunk.offset] + [c.offset for c in data_chunks]
    if footer_offsets != expected_offsets:
        raise KorfParseError("Footer KBEG/KEND offsets do not match actual chunk offsets")

    return KorfFile(
        source_path=source_path,
        header=KorfHeader(tag=hdr_chunk.tag, raw_payload=hdr_chunk.payload),
        toc_tag=toc_chunk.tag,
        toc_raw=toc_chunk.payload,
        toc_entries=toc_entries,
        data_chunks=data_chunks,
        footer_offsets=footer_offsets,
    )


def parse_korf_file(path: Path | str) -> KorfFile:
    p = Path(path)
    return parse_korf_bytes(p.read_bytes(), source_path=p)


DEFAULT_HEADER_PAYLOAD = b"\x0b\x00\x00\x00\x00\x00\x00KORF\x00"


@dataclass(frozen=True)
class KorfBuildItem:
    """Single item to serialize into a fixed-TOC (05000018) KORF file."""

    name: str
    resource_type: int
    bank_id: int
    slot_index: int
    extra_meta: bytes  # 3 bytes
    chunk_tag: bytes   # 4 bytes
    payload: bytes
    raw_name_18: bytes = b""  # Optional exact 18-byte name preservation


def build_korf_bytes(items: List[KorfBuildItem]) -> bytes:
    """Build a valid fixed-TOC (05000018) KORF binary file from scratch."""
    toc_buf = bytearray()
    chunks: List[KorfChunk] = []
    entries: List[KorfTocEntry] = []

    for idx, item in enumerate(items):
        if len(item.extra_meta) != 3:
            raise KorfParseError(f"extra_meta must be 3 bytes, got {len(item.extra_meta)}")
        if len(item.chunk_tag) != 4:
            raise KorfParseError(f"chunk_tag must be 4 bytes, got {len(item.chunk_tag)}")
        if len(item.raw_name_18) == 18:
            name_18 = item.raw_name_18
        else:
            enc = item.name.encode("latin-1", errors="replace")[:17]
            name_18 = enc.ljust(18, b"\x00")
        meta_6 = bytes([item.resource_type, item.bank_id, item.slot_index]) + item.extra_meta
        rec = name_18 + meta_6
        toc_buf.extend(rec)
        entries.append(
            KorfTocEntry(
                index=idx,
                name=item.name,
                resource_type=item.resource_type,
                bank_id=item.bank_id,
                slot_index=item.slot_index,
                extra_meta=item.extra_meta,
                raw_entry=rec,
            )
        )
        chunks.append(KorfChunk(offset=0, tag=item.chunk_tag, payload=item.payload))

    kf = KorfFile(
        source_path=None,
        header=KorfHeader(tag=HEADER_TAG, raw_payload=DEFAULT_HEADER_PAYLOAD),
        toc_tag=TOC_FIXED_TAG,
        toc_raw=bytes(toc_buf),
        toc_entries=entries,
        data_chunks=chunks,
    )
    return serialize_korf(kf)


def serialize_korf(korf: KorfFile) -> bytes:
    """Re-serialize a KorfFile back into a valid KORF binary container.

    Recomputes the outer length and the KBEG/KEND offset table automatically.
    """
    parts: List[bytes] = []
    # Header chunk (starts at offset 8)
    hdr_bytes = korf.header.tag + struct.pack(">I", len(korf.header.raw_payload)) + korf.header.raw_payload
    parts.append(hdr_bytes)

    offsets: List[int] = []
    cur_offset = 8 + len(hdr_bytes)

    # TOC chunk
    offsets.append(cur_offset)
    toc_bytes = korf.toc_tag + struct.pack(">I", len(korf.toc_raw)) + korf.toc_raw
    parts.append(toc_bytes)
    cur_offset += len(toc_bytes)

    # Data chunks
    for chunk in korf.data_chunks:
        offsets.append(cur_offset)
        cbytes = chunk.tag + struct.pack(">I", len(chunk.payload)) + chunk.payload
        parts.append(cbytes)
        cur_offset += len(cbytes)

    # Footer chunk (KBEG + offsets + KEND + count)
    footer_payload = (
        b"KBEG"
        + struct.pack(f">{len(offsets)}I", *offsets)
        + b"KEND"
        + struct.pack(">I", len(offsets))
    )
    footer_bytes = FOOTER_TAG + struct.pack(">I", len(footer_payload)) + footer_payload
    parts.append(footer_bytes)

    inner = b"".join(parts)
    return OUTER_TAG + struct.pack(">I", len(inner)) + inner
