"""Parser and serializer for Korg Pa600 MULTISMP/RAM.KMP (MultiSamples Format 3.0).

Verified byte-for-byte against `34-1.SET/MULTISMP/RAM.KMP` (83,453 bytes) and
`NEWNAME.SET/MULTISMP/RAM.KMP` (112,149 bytes).
"""

from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import List, Tuple

from .korf import KorfFile, parse_korf_file
from .oc31 import decompress_oc3x


class KmpParseError(ValueError):
    """Raised when RAM.KMP data cannot be parsed."""


@dataclass
class SampleEntry:
    unknown1: int
    unknown2: int
    packed_data: int
    bank_number: int
    unknown8: int
    unknown9: Tuple[int, ...]  # 8 x uint32
    unknown5: int
    unknown10: int
    unknown11: int
    unknown12: int
    unknown13: int
    compression_coeffs: Tuple[int, int]
    unknown14: int
    name: str
    sample_id: int
    unknown15: int
    unknown16: int
    unknown17: int
    original_note: int
    raw_name: bytes = b""

    @property
    def sample_type(self) -> int:
        return self.packed_data & 0x0F

    @property
    def sample_flags(self) -> int:
        return (self.packed_data >> 7) & 0x1FF


@dataclass
class DrumSampleEntry:
    sample_index_left: int
    sample_index_right: int
    unknown3: int
    unknown4: int
    bank_number: int
    family: int
    unknown7: int
    unknown8: int
    name: str
    unknown9: int
    unknown10: int
    unknown11: int
    unknown12: int
    drum_sample_id: int
    raw_name: bytes = b""


@dataclass
class KeyboardZone:
    sample_number: int
    unknown1: int
    to_note: int
    original_note: int
    unknown3: int
    pitch: int
    level: int
    unknown4: int
    unknown5: int


@dataclass
class MultiSampleEntry:
    unknown1: int
    name: str
    key_zone_base_index: int
    key_zone_index: Tuple[int, ...]  # 128 bytes
    n_key_zones: int
    unknown3: int
    multisample_id: int
    raw_name: bytes = b""


@dataclass
class MultiSamplesData:
    version: int
    samples: List[SampleEntry]
    drum_samples: List[DrumSampleEntry]
    keyboard_zones: List[KeyboardZone]
    multisamples: List[MultiSampleEntry]

    def sample_indices_for_multisample(self, ms_index: int) -> List[int]:
        """Return unique non-negative SampleEntry indices referenced by a multisample."""
        ms = self.multisamples[ms_index]
        seen: list[int] = []
        for z_offset in range(ms.n_key_zones):
            z_idx = ms.key_zone_base_index + z_offset
            if 0 <= z_idx < len(self.keyboard_zones):
                s_idx = self.keyboard_zones[z_idx].sample_number
                if s_idx >= 0 and s_idx not in seen:
                    seen.append(s_idx)
        return seen


def parse_kmp_bytes(raw: bytes) -> MultiSamplesData:
    if len(raw) < 10:
        raise KmpParseError(f"RAM.KMP payload too short: {len(raw)} bytes")

    version, n_samp, n_drum, n_zones, n_ms = struct.unpack_from(">HHHHH", raw, 0)
    if version != 3:
        raise KmpParseError(f"Unsupported RAM.KMP version {version} (expected 3)")

    pos = 10
    samples: List[SampleEntry] = []
    for _ in range(n_samp):
        if pos + 99 > len(raw):
            raise KmpParseError("Truncated SampleEntry in RAM.KMP")
        u1, u2, packed, bank, u8 = struct.unpack_from(">hhHBI", raw, pos)
        u9 = struct.unpack_from(">8I", raw, pos + 11)
        u5, u10, u11, u12, u13, c0, c1, u14 = struct.unpack_from(">BIIIIhhI", raw, pos + 43)
        raw_name = raw[pos + 68 : pos + 84]
        name = raw_name.split(b"\x00", 1)[0].decode("latin-1")
        sid, u15, u16, u17, orig_note = struct.unpack_from(">QBBIB", raw, pos + 84)
        pos += 99
        samples.append(
            SampleEntry(
                unknown1=u1,
                unknown2=u2,
                packed_data=packed,
                bank_number=bank,
                unknown8=u8,
                unknown9=u9,
                unknown5=u5,
                unknown10=u10,
                unknown11=u11,
                unknown12=u12,
                unknown13=u13,
                compression_coeffs=(c0, c1),
                unknown14=u14,
                name=name,
                sample_id=sid,
                unknown15=u15,
                unknown16=u16,
                unknown17=u17,
                original_note=orig_note,
                raw_name=raw_name,
            )
        )

    drum_samples: List[DrumSampleEntry] = []
    for _ in range(n_drum):
        if pos + 48 > len(raw):
            raise KmpParseError("Truncated DrumSampleEntry in RAM.KMP")
        sl, sr, u3, u4, bank, fam, u7, u8 = struct.unpack_from(">hhhhBbBb", raw, pos)
        raw_name = raw[pos + 12 : pos + 36]
        name = raw_name.split(b"\x00", 1)[0].decode("latin-1")
        u9, u10, u11, u12, dsid = struct.unpack_from(">bbbbQ", raw, pos + 36)
        pos += 48
        drum_samples.append(
            DrumSampleEntry(
                sample_index_left=sl,
                sample_index_right=sr,
                unknown3=u3,
                unknown4=u4,
                bank_number=bank,
                family=fam,
                unknown7=u7,
                unknown8=u8,
                name=name,
                unknown9=u9,
                unknown10=u10,
                unknown11=u11,
                unknown12=u12,
                drum_sample_id=dsid,
                raw_name=raw_name,
            )
        )

    keyboard_zones: List[KeyboardZone] = []
    for _ in range(n_zones):
        if pos + 20 > len(raw):
            raise KmpParseError("Truncated KeyboardZone in RAM.KMP")
        snum, u1, to_note, orig_note, u3, pitch, level, u4 = struct.unpack_from(
            ">hBBBBhbb", raw, pos
        )
        # Bytes 10..18 are 9 zero bytes, byte 19 is unknown5
        u5 = struct.unpack_from(">b", raw, pos + 19)[0]
        pos += 20
        keyboard_zones.append(
            KeyboardZone(
                sample_number=snum,
                unknown1=u1,
                to_note=to_note,
                original_note=orig_note,
                unknown3=u3,
                pitch=pitch,
                level=level,
                unknown4=u4,
                unknown5=u5,
            )
        )

    multisamples: List[MultiSampleEntry] = []
    for _ in range(n_ms):
        if pos + 166 > len(raw):
            raise KmpParseError("Truncated MultiSampleEntry in RAM.KMP")
        u1 = struct.unpack_from(">H", raw, pos)[0]
        raw_name = raw[pos + 2 : pos + 26]
        name = raw_name.split(b"\x00", 1)[0].decode("latin-1")
        kz_base = struct.unpack_from(">H", raw, pos + 26)[0]
        kz_idx = tuple(raw[pos + 28 : pos + 156])
        n_kz, u3, msid = struct.unpack_from(">BBQ", raw, pos + 156)
        pos += 166
        multisamples.append(
            MultiSampleEntry(
                unknown1=u1,
                name=name,
                key_zone_base_index=kz_base,
                key_zone_index=kz_idx,
                n_key_zones=n_kz,
                unknown3=u3,
                multisample_id=msid,
                raw_name=raw_name,
            )
        )

    if pos != len(raw):
        raise KmpParseError(f"RAM.KMP trailing bytes: parsed {pos} != total {len(raw)}")

    return MultiSamplesData(
        version=version,
        samples=samples,
        drum_samples=drum_samples,
        keyboard_zones=keyboard_zones,
        multisamples=multisamples,
    )


def _encode_fixed_name(name: str, raw_name: bytes, length: int) -> bytes:
    if len(raw_name) == length:
        return raw_name
    enc = name.encode("latin-1")[:length]
    return enc.ljust(length, b"\x00")


def serialize_kmp_bytes(kmp: MultiSamplesData) -> bytes:
    """Serialize MultiSamplesData back to uncompressed MultiSamples Format 3.0 bytes."""
    if kmp.version != 3:
        raise KmpParseError(f"Only version 3 serialization is supported (got {kmp.version})")

    out = bytearray()
    out.extend(
        struct.pack(
            ">HHHHH",
            kmp.version,
            len(kmp.samples),
            len(kmp.drum_samples),
            len(kmp.keyboard_zones),
            len(kmp.multisamples),
        )
    )

    for s in kmp.samples:
        out.extend(struct.pack(">hhHBI", s.unknown1, s.unknown2, s.packed_data, s.bank_number, s.unknown8))
        out.extend(struct.pack(">8I", *s.unknown9))
        out.extend(
            struct.pack(
                ">BIIIIhhI",
                s.unknown5,
                s.unknown10,
                s.unknown11,
                s.unknown12,
                s.unknown13,
                s.compression_coeffs[0],
                s.compression_coeffs[1],
                s.unknown14,
            )
        )
        out.extend(_encode_fixed_name(s.name, s.raw_name, 16))
        out.extend(struct.pack(">QBBIB", s.sample_id, s.unknown15, s.unknown16, s.unknown17, s.original_note))

    for d in kmp.drum_samples:
        out.extend(
            struct.pack(
                ">hhhhBbBb",
                d.sample_index_left,
                d.sample_index_right,
                d.unknown3,
                d.unknown4,
                d.bank_number,
                d.family,
                d.unknown7,
                d.unknown8,
            )
        )
        out.extend(_encode_fixed_name(d.name, d.raw_name, 24))
        out.extend(struct.pack(">bbbbQ", d.unknown9, d.unknown10, d.unknown11, d.unknown12, d.drum_sample_id))

    for z in kmp.keyboard_zones:
        out.extend(
            struct.pack(
                ">hBBBBhbb",
                z.sample_number,
                z.unknown1,
                z.to_note,
                z.original_note,
                z.unknown3,
                z.pitch,
                z.level,
                z.unknown4,
            )
        )
        out.extend(b"\x00" * 9)
        out.extend(struct.pack(">b", z.unknown5))

    for m in kmp.multisamples:
        out.extend(struct.pack(">H", m.unknown1))
        out.extend(_encode_fixed_name(m.name, m.raw_name, 24))
        out.extend(struct.pack(">H", m.key_zone_base_index))
        out.extend(bytes(m.key_zone_index))
        out.extend(struct.pack(">BBQ", m.n_key_zones, m.unknown3, m.multisample_id))

    return bytes(out)


def parse_kmp_file(path) -> MultiSamplesData:
    kf: KorfFile = parse_korf_file(path)
    chunk = kf.data_chunks[0]
    raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
    return parse_kmp_bytes(raw)
