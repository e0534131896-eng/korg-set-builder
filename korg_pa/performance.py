"""Parser for Korg Pa600 Performances (`PERFORM/*.PRF`) and Style Performances/STS (`STYLE/*.STY`).

Supports all 3 observed formats in Pa600 `.SET` files:
  - Format 0.2 (`09 00 02 xx`)
  - Format 0.3 (`09 00 03 xx`)
  - Format 1.0 (`09 01 00 xx`) — Pa600 native TLV chunk tree

Extracts all track `ProgramChangeSequence` (`MSB/LSB/PC`) Sound & DrumKit
references from Accompaniment tracks (Drum, Perc, Bass, Acc1..Acc5) and
Keyboard / STS tracks (Low, Upper1..Upper3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct
from typing import Dict, List, Optional, Set, Tuple

from .korf import KorfFile, parse_korf_file
from .oc31 import decompress_oc3x

ACCOMP_TRACK_NAMES = ("Drum", "Perc", "Bass", "Acc1", "Acc2", "Acc3", "Acc4", "Acc5")
KBD_TRACK_NAMES = ("Low", "Upper1", "Upper2", "Upper3")


class PerformanceParseError(ValueError):
    """Raised when a Performance or Style Performance (STS) chunk cannot be parsed."""


@dataclass(frozen=True)
class ProgramChangeSeq:
    msb: int
    lsb: int
    sound_set: int  # 0 = KORG, 2 = XG
    pc: int

    @classmethod
    def from_uint32(cls, val: int) -> "ProgramChangeSeq":
        return cls(
            msb=(val >> 24) & 0xFF,
            lsb=(val >> 16) & 0xFF,
            sound_set=(val >> 8) & 0xFF,
            pc=val & 0xFF,
        )

    def to_uint32(self) -> int:
        return (
            ((self.msb & 0xFF) << 24)
            | ((self.lsb & 0xFF) << 16)
            | ((self.sound_set & 0xFF) << 8)
            | (self.pc & 0xFF)
        )

    @property
    def is_user_sound(self) -> bool:
        """True if this references USER01.PCG (LSB=64), USER02.PCG (LSB=65), or USER03/04."""
        return self.sound_set == 0 and self.msb == 121 and self.lsb in (64, 65, 66, 67)

    @property
    def is_user_drumkit(self) -> bool:
        """True if this references USERDK.PCG (MSB=120, LSB=64)."""
        return self.sound_set == 0 and self.msb == 120 and self.lsb == 64

    @property
    def is_user_resource(self) -> bool:
        return self.is_user_sound or self.is_user_drumkit

    @property
    def user_bank_file(self) -> Optional[str]:
        if self.is_user_drumkit:
            return "USERDK.PCG"
        if self.is_user_sound:
            bank_num = (self.lsb - 64) + 1
            return f"USER{bank_num:02d}.PCG"
        return None

    def label(self) -> str:
        return f"{self.msb}.{self.lsb:03d}.{self.pc:03d}"


@dataclass(frozen=True)
class TrackSoundRef:
    section: str  # "Accompany", "Keyboard", "STS1".."STS4"
    track_name: str
    pcs: ProgramChangeSeq


@dataclass
class PerformanceInfo:
    name: str
    source_file: str
    bank_id: int
    slot_index: int
    format_name: str
    is_style_perf: bool
    tracks: List[TrackSoundRef] = field(default_factory=list)
    sts_names: Dict[str, str] = field(default_factory=dict)
    tempo: Optional[int] = None

    def user_sound_refs(self) -> List[TrackSoundRef]:
        return [t for t in self.tracks if t.pcs.is_user_resource]


def _parse_v0(raw: bytes, is_v03: bool, is_style_perf: bool) -> List[TrackSoundRef]:
    # Outer TLV chunks inside V0.2 / V0.3 payload: find 0x00000008 (v0.2) or 0x00010008 (v0.3)
    pos = 0
    main_payload: Optional[bytes] = None
    main_cid = 0
    while pos + 8 <= len(raw):
        cid, clen = struct.unpack_from(">II", raw, pos)
        if pos + 8 + clen > len(raw):
            raise PerformanceParseError(f"V0 TLV overflow at 0x{pos:X}")
        if cid in (0x00000008, 0x00010008):
            main_payload = raw[pos + 8 : pos + 8 + clen]
            main_cid = cid
            break
        pos += 8 + clen

    if main_payload is None:
        raise PerformanceParseError("Missing main chunk (0x00000008 / 0x00010008) in V0 performance")

    fx_group_size = 138 if (is_v03 or main_cid == 0x00010008) else 42
    p = 12
    n_kbd = main_payload[p]
    p += 2  # nKeyboardSettings + unknown4
    p += 55  # UnknownPart1

    tracks: List[TrackSoundRef] = []

    # AccompanimentSettings: 1B unknown7 + FXGroup + 8 * 37B TrackSettings
    p += 1 + fx_group_size
    for t_idx in range(8):
        pcs_val = struct.unpack_from(">I", main_payload, p + 8)[0]
        tracks.append(
            TrackSoundRef(
                section="Accompany",
                track_name=ACCOMP_TRACK_NAMES[t_idx],
                pcs=ProgramChangeSeq.from_uint32(pcs_val),
            )
        )
        p += 37

    # KeyboardSettings (1 for Performance, up to 4 for STS)
    for k_idx in range(n_kbd):
        sec_name = f"STS{k_idx + 1}" if is_style_perf else "Keyboard"
        p += 57 + 14 + fx_group_size
        for t_idx in range(4):
            pcs_val = struct.unpack_from(">I", main_payload, p + 8)[0]
            tracks.append(
                TrackSoundRef(
                    section=sec_name,
                    track_name=KBD_TRACK_NAMES[t_idx],
                    pcs=ProgramChangeSeq.from_uint32(pcs_val),
                )
            )
            p += 37

    p += 4  # unknown99
    if p != len(main_payload):
        raise PerformanceParseError(
            f"V0 main chunk size mismatch: parsed {p} != {len(main_payload)}"
        )
    return tracks


def _walk_v1_chunks(
    raw: bytes,
    start: int,
    end: int,
    section: str,
    tracks: List[TrackSoundRef],
    counters: Dict[str, int],
    sts_names: Optional[Dict[str, str]] = None,
) -> None:
    pos = start
    while pos + 8 <= end:
        cid, clen = struct.unpack_from(">II", raw, pos)
        cstart = pos + 8
        cend = cstart + clen
        if cend > end:
            raise PerformanceParseError(
                f"V1 TLV overflow at 0x{pos:X}: cid=0x{cid:08X} len={clen}"
            )
        is_leaf = bool(cid & 0x08)
        if not is_leaf:
            next_section = section
            if cid == 0x02000000:
                next_section = "Accompany"
                counters["Accompany"] = 0
            elif cid == 0x03000000:
                k_idx = counters.get("_kbd_group", 0)
                counters["_kbd_group"] = k_idx + 1
                next_section = f"KBD_{k_idx}"
                counters[next_section] = 0
            _walk_v1_chunks(raw, cstart, cend, next_section, tracks, counters, sts_names)
        else:
            if cid == 0x0F000008 and clen >= 5 and sts_names is not None and section.startswith("KBD_"):
                raw_nm = raw[cstart + 4 : cend].split(b"\x00", 1)[0]
                sts_nm = raw_nm.decode("latin-1", errors="replace").strip()
                if sts_nm:
                    sts_names[section] = sts_nm
            elif cid == 0x09000008 and clen >= 16:
                t_idx = struct.unpack_from(">i", raw, cstart)[0]
                pcs_val = struct.unpack_from(">I", raw, cstart + 12)[0]
                if section == "Accompany":
                    tname = ACCOMP_TRACK_NAMES[t_idx] if 0 <= t_idx < 8 else f"AccTrack{t_idx}"
                else:
                    tname = KBD_TRACK_NAMES[t_idx] if 0 <= t_idx < 4 else f"KbdTrack{t_idx}"
                tracks.append(
                    TrackSoundRef(
                        section=section,
                        track_name=tname,
                        pcs=ProgramChangeSeq.from_uint32(pcs_val),
                    )
                )
        pos = cend
    if pos != end:
        raise PerformanceParseError(f"V1 trailing bytes in section {section}: {pos} != {end}")


def _extract_v0_tempo(raw: bytes) -> Optional[int]:
    pos = 0
    while pos + 8 <= len(raw):
        cid, clen = struct.unpack_from(">II", raw, pos)
        cstart = pos + 8
        cend = cstart + clen
        if cend > len(raw):
            return None
        if cid in (0x00000008, 0x00010008):
            if clen >= 18:
                bpm = raw[cstart + 17]
                return bpm if 30 <= bpm <= 250 else None
            return None
        pos = cend
    return None


def _extract_v1_tempo(raw: bytes) -> Optional[int]:
    def _walk(start: int, end: int) -> Optional[int]:
        pos = start
        while pos + 8 <= end:
            cid, clen = struct.unpack_from(">II", raw, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > end:
                return None
            if cid == 0x04000108:
                if clen >= 8:
                    bpm = raw[cstart + 7]
                    return bpm if 30 <= bpm <= 250 else None
                return None
            if not (cid & 0x08):
                res = _walk(cstart, cend)
                if res is not None:
                    return res
            pos = cend
        return None

    return _walk(0, len(raw))


def set_style_tempo(raw: bytes, bpm: int) -> bytes:
    """Return a copy of a decompressed Style 0x07 chunk with Tempo BPM patched (clamped 30..250)."""
    clamped = max(30, min(250, int(bpm)))
    buf = bytearray(raw)

    def _patch_v1(start: int, end: int) -> bool:
        pos = start
        while pos + 8 <= end:
            cid, clen = struct.unpack_from(">II", buf, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > end:
                return False
            if cid == 0x04000108:
                if clen >= 8:
                    buf[cstart + 7] = clamped
                    return True
                return False
            if not (cid & 0x08):
                if _patch_v1(cstart, cend):
                    return True
            pos = cend
        return False

    if not _patch_v1(0, len(buf)):
        pos = 0
        while pos + 8 <= len(buf):
            cid, clen = struct.unpack_from(">II", buf, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > len(buf):
                break
            if cid in (0x00000008, 0x00010008):
                if clen >= 18:
                    buf[cstart + 17] = clamped
                break
            pos = cend

    return bytes(buf)


def parse_performance_chunk(
    raw: bytes,
    tag: bytes,
    name: str = "",
    source_file: str = "",
    bank_id: int = 0,
    slot_index: int = 0,
    is_style_perf: bool = False,
) -> PerformanceInfo:
    key = (tag[0], tag[1], tag[2])
    sts_names: Dict[str, str] = {}
    tempo: Optional[int] = None
    if key == (0x09, 0x00, 0x02):
        tracks = _parse_v0(raw, is_v03=False, is_style_perf=is_style_perf)
        if is_style_perf:
            tempo = _extract_v0_tempo(raw)
        fmt = "PerfV0.2"
    elif key == (0x09, 0x00, 0x03):
        tracks = _parse_v0(raw, is_v03=True, is_style_perf=is_style_perf)
        if is_style_perf:
            tempo = _extract_v0_tempo(raw)
        fmt = "PerfV0.3"
    elif key == (0x09, 0x01, 0x00):
        tracks = []
        counters: Dict[str, int] = {}
        raw_sts_names: Dict[str, str] = {}
        _walk_v1_chunks(raw, 0, len(raw), "Root", tracks, counters, raw_sts_names)
        # Rename KBD_0..KBD_3 to Keyboard or STS1..STS4
        fixed_tracks: List[TrackSoundRef] = []
        for t in tracks:
            if t.section.startswith("KBD_"):
                idx = int(t.section.split("_")[1])
                sec = f"STS{idx + 1}" if is_style_perf else "Keyboard"
                fixed_tracks.append(TrackSoundRef(section=sec, track_name=t.track_name, pcs=t.pcs))
            else:
                fixed_tracks.append(t)
        if is_style_perf:
            for k_sec, k_nm in raw_sts_names.items():
                idx = int(k_sec.split("_")[1])
                sts_names[f"STS{idx + 1}"] = k_nm
            tempo = _extract_v1_tempo(raw)
        tracks = fixed_tracks
        fmt = "PerfV1.0"
    else:
        raise PerformanceParseError(f"Unsupported Performance tag {tag.hex()} in {source_file}")

    return PerformanceInfo(
        name=name,
        source_file=source_file,
        bank_id=bank_id,
        slot_index=slot_index,
        format_name=fmt,
        is_style_perf=is_style_perf,
        tracks=tracks,
        sts_names=sts_names,
        tempo=tempo,
    )


def remap_performance_chunk(
    raw: bytes,
    tag: bytes,
    sound_slot_map: Dict[Tuple[str, int], ProgramChangeSeq],
    exclude_sections: Optional[Set[str]] = None,
) -> bytes:
    """Return a copy of a decompressed Performance/STS chunk with User Sound/DK refs remapped.

    `sound_slot_map` maps `(bank_file_upper, old_pc)` -> new `ProgramChangeSeq`.
    If `exclude_sections` is provided (e.g. `{"STS3", "STS4"}`), tracks in those STS
    sections are reset to Factory ROM Piano (`MSB=121, LSB=0, PC=0`) instead of
    referencing excluded User Sounds. All other bytes are preserved identically.
    """
    buf = bytearray(raw)
    key = (tag[0], tag[1], tag[2])
    fallback_rom_val = ProgramChangeSeq(msb=121, lsb=0, pc=0, sound_set=0).to_uint32()

    def _patch_pcs(offset: int) -> None:
        old_val = struct.unpack_from(">I", buf, offset)[0]
        old_pcs = ProgramChangeSeq.from_uint32(old_val)
        bank_file = old_pcs.user_bank_file
        if bank_file and (bank_file.upper(), old_pcs.pc) in sound_slot_map:
            new_pcs = sound_slot_map[(bank_file.upper(), old_pcs.pc)]
            struct.pack_into(">I", buf, offset, new_pcs.to_uint32())

    if key in ((0x09, 0x00, 0x02), (0x09, 0x00, 0x03)):
        is_v03 = key == (0x09, 0x00, 0x03)
        pos = 0
        main_start = None
        main_end = None
        main_cid = 0
        while pos + 8 <= len(buf):
            cid, clen = struct.unpack_from(">II", buf, pos)
            cend = pos + 8 + clen
            if cend > len(buf):
                break
            if cid in (0x00000008, 0x00010008):
                main_start = pos + 8
                main_end = cend
                main_cid = cid
                break
            pos = cend
        if main_start is None or main_end is None:
            raise PerformanceParseError("Missing V0 main chunk during remap")
        fx_group_size = 138 if (is_v03 or main_cid == 0x00010008) else 42
        p = main_start + 12
        n_kbd = buf[p]
        p += 2 + 55 + 1 + fx_group_size
        for _ in range(8):
            _patch_pcs(p + 8)
            p += 37
        for k_idx in range(n_kbd):
            sec_name = f"STS{k_idx + 1}"
            p += 57 + 14 + fx_group_size
            for _ in range(4):
                if exclude_sections and sec_name in exclude_sections:
                    struct.pack_into(">I", buf, p + 8, fallback_rom_val)
                else:
                    _patch_pcs(p + 8)
                p += 37
        p += 4
        if p != main_end:
            raise PerformanceParseError(f"V0 remap size mismatch: {p} != {main_end}")
    elif key == (0x09, 0x01, 0x00):
        counters: Dict[str, int] = {}

        def _walk_patch(start: int, end: int, cur_sec: str = "Root") -> None:
            pos = start
            while pos + 8 <= end:
                cid, clen = struct.unpack_from(">II", buf, pos)
                cstart = pos + 8
                cend = cstart + clen
                if cend > end:
                    break
                if not (cid & 0x08):
                    next_sec = cur_sec
                    if cid == 0x02000000:
                        next_sec = "Accompany"
                    elif cid == 0x03000000:
                        k_idx = counters.get("_kbd_group", 0)
                        counters["_kbd_group"] = k_idx + 1
                        next_sec = f"STS{k_idx + 1}"
                    _walk_patch(cstart, cend, next_sec)
                elif cid == 0x09000008 and clen >= 16:
                    if exclude_sections and cur_sec in exclude_sections:
                        struct.pack_into(">I", buf, cstart + 12, fallback_rom_val)
                    else:
                        _patch_pcs(cstart + 12)
                pos = cend

        _walk_patch(0, len(buf))
    else:
        raise PerformanceParseError(f"Unsupported Performance tag {tag.hex()} during remap")

    return bytes(buf)


def _patch_v1_kbd_index(kbd_tlv: bytes, k_idx: int) -> bytes:
    """Update the uint32 BE STS index inside a 0x03000000 -> ... -> 0x0f000008 leaf."""
    buf = bytearray(kbd_tlv)

    def _walk(start: int, end: int) -> None:
        pos = start
        while pos + 8 <= end:
            cid, clen = struct.unpack_from(">II", buf, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > end:
                break
            if not (cid & 0x08):
                _walk(cstart, cend)
            elif cid == 0x0F000008 and clen >= 4:
                struct.pack_into(">I", buf, cstart, k_idx)
            pos = cend

    _walk(8, len(buf))
    return bytes(buf)


def extract_v1_keyboard_block(perf_raw: bytes, perf_tag: bytes) -> bytes:
    """Extract the first 0x03000000 KeyboardSettings TLV block from a PerfV1.0 Performance."""
    if tuple(perf_tag[:3]) != (0x09, 0x01, 0x00):
        raise PerformanceParseError("Only PerfV1.0 Performances can be spliced as STS blocks")

    def _find(start: int, end: int) -> Optional[bytes]:
        pos = start
        while pos + 8 <= end:
            cid, clen = struct.unpack_from(">II", perf_raw, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > end:
                break
            if cid == 0x03000000:
                return perf_raw[pos:cend]
            if not (cid & 0x08):
                res = _find(cstart, cend)
                if res is not None:
                    return res
            pos = cend
        return None

    blk = _find(0, len(perf_raw))
    if blk is None:
        raise PerformanceParseError("Missing 0x03000000 KeyboardSettings block in PerfV1.0 Performance")
    return blk


def splice_v1_sts_blocks(
    style_raw: bytes,
    style_tag: bytes,
    replacements: Dict[str, bytes],
) -> bytes:
    """Replace selected STS1..STS4 (0x03000000) blocks in a PerfV1.0 Style chunk."""
    if not replacements:
        return style_raw
    if tuple(style_tag[:3]) != (0x09, 0x01, 0x00):
        raise PerformanceParseError("Only PerfV1.0 Styles support STS block splicing")

    k_counter = [0]

    def _rebuild(start: int, end: int) -> bytes:
        out = bytearray()
        pos = start
        while pos + 8 <= end:
            cid, clen = struct.unpack_from(">II", style_raw, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > end:
                break
            if cid == 0x03000000:
                k_idx = k_counter[0]
                k_counter[0] += 1
                sec = f"STS{k_idx + 1}"
                if sec in replacements:
                    out.extend(_patch_v1_kbd_index(replacements[sec], k_idx))
                else:
                    out.extend(style_raw[pos:cend])
            elif not (cid & 0x08):
                inner = _rebuild(cstart, cend)
                out.extend(struct.pack(">II", cid, len(inner)))
                out.extend(inner)
            else:
                out.extend(style_raw[pos:cend])
            pos = cend
        return bytes(out)

    return _rebuild(0, len(style_raw))


def parse_prf_file(path: Path | str) -> List[PerformanceInfo]:
    p = Path(path)
    kf: KorfFile = parse_korf_file(p)
    out: List[PerformanceInfo] = []
    for entry, chunk in zip(kf.toc_entries, kf.data_chunks):
        raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
        out.append(
            parse_performance_chunk(
                raw,
                tag=chunk.tag,
                name=entry.name,
                source_file=p.name,
                bank_id=entry.bank_id,
                slot_index=entry.slot_index,
                is_style_perf=False,
            )
        )
    return out


def _walk_sty_midi_02000308(buf: bytearray | bytes, callback) -> None:
    """Walk a decompressed STYLE 0x02 TLV tree and invoke `callback(cstart)` on each 0x02000308 chunk."""
    def _walk(start: int, end: int) -> None:
        pos = start
        while pos + 8 <= end:
            cid, clen = struct.unpack_from(">II", buf, pos)
            cstart = pos + 8
            cend = cstart + clen
            if cend > end:
                return
            if cid == 0x02000308 and clen >= 48:
                callback(cstart)
            elif not (cid & 0x08):
                _walk(cstart, cend)
            pos = cend

    _walk(0, len(buf))


def parse_sty_midi_tracks(raw: bytes) -> List[TrackSoundRef]:
    """Extract 8-track Sound/DrumKit references from 0x02000308 tables inside a STYLE 0x02 chunk."""
    tracks: List[TrackSoundRef] = []

    def _on_chunk(cstart: int) -> None:
        for t in range(8):
            off = cstart + t * 6 + 1
            msb, lsb, pc = raw[off], raw[off + 1], raw[off + 2]
            pcs = ProgramChangeSeq(msb=msb, lsb=lsb, sound_set=0, pc=pc)
            tracks.append(
                TrackSoundRef(
                    section="StyleMIDI",
                    track_name=ACCOMP_TRACK_NAMES[t],
                    pcs=pcs,
                )
            )

    _walk_sty_midi_02000308(raw, _on_chunk)
    return tracks


def remap_sty_midi_chunk(
    raw: bytes,
    sound_slot_map: Dict[Tuple[str, int], ProgramChangeSeq],
) -> bytes:
    """Return a copy of a decompressed STYLE 0x02 chunk with 0x02000308 User Sound/DK refs remapped."""
    buf = bytearray(raw)

    def _on_chunk(cstart: int) -> None:
        for t in range(8):
            off = cstart + t * 6 + 1
            msb, lsb, pc = buf[off], buf[off + 1], buf[off + 2]
            old_pcs = ProgramChangeSeq(msb=msb, lsb=lsb, sound_set=0, pc=pc)
            bank_file = old_pcs.user_bank_file
            if bank_file and (bank_file.upper(), pc) in sound_slot_map:
                new_pcs = sound_slot_map[(bank_file.upper(), pc)]
                buf[off] = new_pcs.msb & 0xFF
                buf[off + 1] = new_pcs.lsb & 0xFF
                buf[off + 2] = new_pcs.pc & 0xFF

    _walk_sty_midi_02000308(buf, _on_chunk)
    return bytes(buf)


def set_pad_track0_volume(raw: bytes, volume: int) -> bytes:
    """Return a copy of a decompressed PAD 0x09 chunk with Track 0 volume set in every 0x02000308 table."""
    clamped = max(0, min(127, int(volume)))
    buf = bytearray(raw)

    def _on_chunk(cstart: int) -> None:
        buf[cstart] = clamped

    _walk_sty_midi_02000308(buf, _on_chunk)
    return bytes(buf)


def scale_pad_volumes(raw: bytes, scale_pct: int) -> bytes:
    """Return a copy of a decompressed PAD 0x09 chunk with non-zero track volumes scaled by `scale_pct`%."""
    factor = max(0.0, float(scale_pct)) / 100.0
    buf = bytearray(raw)

    def _on_chunk(cstart: int) -> None:
        for t in range(8):
            off = cstart + t * 6
            vol = buf[off]
            if vol > 0:
                scaled = int(round(vol * factor))
                buf[off] = max(1, min(127, scaled))

    _walk_sty_midi_02000308(buf, _on_chunk)
    return bytes(buf)


def parse_sty_performances(path: Path | str) -> List[PerformanceInfo]:
    """Parse all paired Style Performance / STS chunks (plus 0x02 MIDI track tables) from a STYLE/*.STY file."""
    p = Path(path)
    kf: KorfFile = parse_korf_file(p)
    # Pair Style TOC names & 0x02 MIDI chunks (resource_type == 0x02) with STS chunks (0x07) by slot_index
    style_names: Dict[int, str] = {}
    style_midi_tracks: Dict[int, List[TrackSoundRef]] = {}
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        if e.resource_type == 0x02:
            style_names[e.slot_index] = e.name
            raw02 = decompress_oc3x(c.payload) if c.is_compressed else c.payload
            style_midi_tracks[e.slot_index] = parse_sty_midi_tracks(raw02)

    out: List[PerformanceInfo] = []
    for entry, chunk in zip(kf.toc_entries, kf.data_chunks):
        if entry.resource_type == 0x07:
            raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
            perf = parse_performance_chunk(
                raw,
                tag=chunk.tag,
                name=style_names.get(entry.slot_index, entry.name),
                source_file=p.name,
                bank_id=entry.bank_id,
                slot_index=entry.slot_index,
                is_style_perf=True,
            )
            extra = style_midi_tracks.get(entry.slot_index)
            if extra:
                perf.tracks.extend(extra)
            out.append(perf)
    return out
