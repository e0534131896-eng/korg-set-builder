"""Parser for Korg Pa600 SOUND/*.PCG (User Sounds and User Drum Kits).

Supports all 7 observed chunk format versions across Pa1X/Pa800/Pa2X/Pa3X/Pa600:
  - Legacy 0.0 (`07 00 00 xx`)
  - Legacy 0.2 (`07 00 02 xx`)
  - Legacy 0.3 (`07 00 03 xx`)
  - Format 0.0 (`10 00 00 xx`)
  - Format 1.0 (`10 01 00 xx`)
  - Format 2.0 (`10 02 00 xx`)
  - Format 3.0 (`10 03 00 xx`)

Extracts RAM Multisample references (from Oscillators) and RAM Drum Sample
references (from Drum Kit key layers) to build the dependency graph.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct
from typing import Dict, List, Optional, Set, Tuple

from .korf import KorfFile, parse_korf_file
from .oc31 import decompress_oc3x

FLAG_IS_DRUM_KIT = 0x02

# Map (tag[0], tag[1], tag[2]) -> numeric format rank
# 0=Legacy0.0, 1=Legacy0.2, 2=Legacy0.3, 3=Fmt0.0, 4=Fmt1.0, 5=Fmt2.0, 6=Fmt3.0
FORMAT_RANKS = {
    (0x07, 0x00, 0x00): 0,
    (0x07, 0x00, 0x02): 1,
    (0x07, 0x00, 0x03): 2,
    (0x10, 0x00, 0x00): 3,
    (0x10, 0x01, 0x00): 4,
    (0x10, 0x02, 0x00): 5,
    (0x10, 0x03, 0x00): 6,
}

FORMAT_NAMES = {
    0: "Legacy0.0",
    1: "Legacy0.2",
    2: "Legacy0.3",
    3: "Format0.0",
    4: "Format1.0",
    5: "Format2.0",
    6: "Format3.0",
}


class PcgParseError(ValueError):
    """Raised when a Sound/DrumKit chunk cannot be parsed."""


@dataclass(frozen=True)
class OscMultiSampleRef:
    multisample_id: int
    multisample_number: int
    source: int  # 0 = ROM, 1 = RAM
    level: int
    reversed: bool = False
    offset: int = 0

    @property
    def is_ram(self) -> bool:
        return self.source == 1


@dataclass(frozen=True)
class OscillatorInfo:
    high: OscMultiSampleRef
    low: OscMultiSampleRef
    vel_switch_low_high: int
    vel_bottom: int
    vel_top: int


@dataclass(frozen=True)
class DrumLayerRef:
    sample_bank_number: int  # 0 = ROM, >0 = RAM
    drum_sample_number: int
    drum_sample_id: int
    level: int
    reversed: int

    @property
    def is_ram(self) -> bool:
        return self.sample_bank_number > 0


@dataclass
class SoundEntry:
    name: str
    bank_file: str
    bank_id: int
    slot_index: int
    format_name: str
    multisample_map: int
    voice_assign_flags: int
    oscillators: List[OscillatorInfo] = field(default_factory=list)
    drum_layers: List[DrumLayerRef] = field(default_factory=list)

    @property
    def is_drum_kit(self) -> bool:
        return bool(self.voice_assign_flags & FLAG_IS_DRUM_KIT)

    def ram_multisample_refs(self) -> List[Tuple[int, int]]:
        """Unique (multisample_id, multisample_number) pairs for RAM oscillators."""
        seen: Set[Tuple[int, int]] = set()
        out: List[Tuple[int, int]] = []
        for osc in self.oscillators:
            for ms in (osc.high, osc.low):
                if ms.is_ram:
                    key = (ms.multisample_id, ms.multisample_number)
                    if key not in seen:
                        seen.add(key)
                        out.append(key)
        return out

    def ram_drum_sample_refs(self) -> List[Tuple[int, int]]:
        """Unique (drum_sample_id, drum_sample_number) pairs for RAM drum layers."""
        seen: Set[Tuple[int, int]] = set()
        out: List[Tuple[int, int]] = []
        for layer in self.drum_layers:
            if layer.is_ram:
                key = (layer.drum_sample_id, layer.drum_sample_number)
                if key not in seen:
                    seen.add(key)
                    out.append(key)
        return out


def _read_osc_ms(raw: bytes, pos: int, rank: int) -> Tuple[OscMultiSampleRef, int]:
    ms_id = 0
    if rank >= 1:
        ms_id = struct.unpack_from(">Q", raw, pos)[0]
        pos += 8

    if rank >= 5:
        ms_num, source, level, rev_b, off_b = struct.unpack_from(">HBBBB", raw, pos)
        pos += 6
        return (
            OscMultiSampleRef(
                multisample_id=ms_id,
                multisample_number=ms_num,
                source=source,
                level=level,
                reversed=bool(rev_b),
                offset=off_b,
            ),
            pos,
        )
    else:
        packed, source, level = struct.unpack_from(">HBB", raw, pos)
        pos += 4
        return (
            OscMultiSampleRef(
                multisample_id=ms_id,
                multisample_number=packed & 0x0FFF,
                source=source,
                level=level,
                reversed=bool(packed & 0x4000),
                offset=8 if (packed & 0x8000) else 0,
            ),
            pos,
        )


def parse_sound_chunk(
    raw: bytes,
    tag: bytes,
    name: str = "",
    bank_file: str = "",
    bank_id: int = 0,
    slot_index: int = 0,
) -> SoundEntry:
    key = (tag[0], tag[1], tag[2])
    if key not in FORMAT_RANKS:
        raise PcgParseError(f"Unsupported Sound chunk tag {tag.hex()} in {bank_file}[{slot_index}]")
    rank = FORMAT_RANKS[key]
    pos = 0

    # 1. multiSampleMap
    if rank >= 3:
        ms_map = struct.unpack_from(">H", raw, pos)[0]
        pos += 2
    else:
        ms_map = 2 if rank >= 1 else 1

    # 2. Embedded name (16 B, removed in Format 3.0)
    if rank < 6:
        pos += 16

    # 3. Unknowns20: voiceAssignModeFlags (1) + unknown1 (5) + optional transposeRange (2)
    voice_flags = raw[pos]
    pos += 6
    if rank >= 1:
        pos += 2

    # 4. Effects
    n_fx = 4 if rank >= 5 else 2
    for _ in range(n_fx):
        if rank >= 5:
            pos += 67  # 1 + 64 + 1 + 1
        elif rank >= 3:
            pos += 66  # 1 + 64 + 1
        else:
            pos += 17  # 16 + 1

    # 5. unknown21 (3) + optional unknowns1 (3 in Fmt2.0+) + unknownPacked (1)
    pos += 3
    if rank >= 5:
        pos += 3
    unknown_packed = raw[pos]
    pos += 1

    # 6. lowPriority (1 in Legacy0.3+)
    if rank >= 2:
        pos += 1

    # 7. unknowns10 (6 in Fmt0.0+) + unknownData (14) + maxTimeAndRange (3 in Fmt1.0+)
    if rank >= 3:
        pos += 6
    pos += 14
    if rank >= 4:
        pos += 3

    # 8. Oscillators
    n_osc = unknown_packed & 0x3F
    oscillators: List[OscillatorInfo] = []
    for _ in range(n_osc):
        high, pos = _read_osc_ms(raw, pos, rank)
        low, pos = _read_osc_ms(raw, pos, rank)
        _delay, vel_sw, vel_bot, vel_top = struct.unpack_from(">BBBB", raw, pos)
        pos += 4
        if rank >= 1:
            pos += 2  # keyboardRange
        if rank >= 3:
            pos += 1  # unknown2
        if rank >= 4:
            pos += 2  # oscTriggerMode + scException
        if rank >= 5:
            pos += 2  # unknown31, unknown32
        if rank >= 2:
            pos += 4  # unknown34
            if rank == 2:
                pos += 4  # SkipUnknownBytes in Legacy0.3 only
        pos += 20  # unknown35
        pos += 4   # octaveTranspose(1) + transpose(1) + tune(2)
        pos += 90  # unknown4
        if rank >= 1:
            pos += 2  # scaledVelocityBottom/Top
        pos += 22  # unknown51
        if rank >= 5:
            pos += 6  # equalizer
        pos += 4   # unknown53
        oscillators.append(
            OscillatorInfo(
                high=high,
                low=low,
                vel_switch_low_high=vel_sw,
                vel_bottom=vel_bot,
                vel_top=vel_top,
            )
        )

    # 9. DrumKitSoundData (if IsDrumKit flag set)
    drum_layers: List[DrumLayerRef] = []
    if voice_flags & FLAG_IS_DRUM_KIT:
        if rank == 0:
            # Legacy 0.0: 128 keys, each with 2 inline 12-byte layers + 8-byte key footer
            for _ in range(128):
                layers_2 = []
                for _ in range(2):
                    bank_num, rev, ds_num, lvl = struct.unpack_from(">BBHb", raw, pos)
                    pos += 12
                    layers_2.append(
                        DrumLayerRef(
                            sample_bank_number=bank_num,
                            drum_sample_number=ds_num,
                            drum_sample_id=0,
                            level=lvl,
                            reversed=rev,
                        )
                    )
                vel_sw = raw[pos + 6]
                pos += 8
                if vel_sw == 1:
                    drum_layers.append(layers_2[0])
                elif vel_sw == 127:
                    drum_layers.append(layers_2[1])
                else:
                    drum_layers.append(layers_2[1])
                    drum_layers.append(layers_2[0])
        else:
            # Legacy 0.2+: 128 keyTable entries (18 bytes each in all versions >= 1:
            # rank 1..4: 2+1+4+2+5+3+1skip = 18; rank 5..6: 2+1+4+1u12+2+5+3 = 18)
            pos += 128 * 18
            packed_layers = struct.unpack_from(">H", raw, pos)[0]
            pos += 2
            has_id = bool(packed_layers & 0x8000)
            n_layers = packed_layers & 0x7FFF
            for _ in range(n_layers):
                bank_num, rev, ds_num, lvl = struct.unpack_from(">BBHb", raw, pos)
                pos += 11  # bank(1)+rev(1)+num(2)+lvl..res(7)
                if rank >= 5:
                    pos += 11  # b(1)+u14(1)+eq(6)+u21(2)+intensity(1)
                else:
                    pos += 1   # skip 1 byte in Legacy0.2..Fmt1.0
                if has_id:
                    ds_id = struct.unpack_from(">Q", raw, pos)[0]
                    pos += 8
                else:
                    ds_id = 0
                drum_layers.append(
                    DrumLayerRef(
                        sample_bank_number=bank_num,
                        drum_sample_number=ds_num,
                        drum_sample_id=ds_id,
                        level=lvl,
                        reversed=rev,
                    )
                )

    if pos != len(raw):
        raise PcgParseError(
            f"Size mismatch in {bank_file}[{slot_index}:{name}] ({FORMAT_NAMES[rank]}): "
            f"parsed {pos} != actual {len(raw)}"
        )

    return SoundEntry(
        name=name,
        bank_file=bank_file,
        bank_id=bank_id,
        slot_index=slot_index,
        format_name=FORMAT_NAMES[rank],
        multisample_map=ms_map,
        voice_assign_flags=voice_flags,
        oscillators=oscillators,
        drum_layers=drum_layers,
    )


def remap_sound_chunk(
    raw: bytes,
    tag: bytes,
    ms_map: Optional[Dict[Tuple[int, int], Tuple[int, int]]] = None,
    ds_map: Optional[Dict[Tuple[int, int], Tuple[int, int]]] = None,
) -> bytes:
    """Return a copy of a decompressed Sound/DrumKit chunk with RAM MS/DS indices/IDs remapped.

    `ms_map` maps `(old_ms_id, old_ms_num)` -> `(new_ms_id, new_ms_num)`.
    `ds_map` maps `(old_ds_id, old_ds_num)` -> `(new_ds_id, new_ds_num)`.
    All other parameter bytes are preserved identically.
    """
    key = (tag[0], tag[1], tag[2])
    if key not in FORMAT_RANKS:
        raise PcgParseError(f"Unsupported Sound chunk tag {tag.hex()}")
    rank = FORMAT_RANKS[key]
    buf = bytearray(raw)
    pos = 0

    if rank >= 3:
        pos += 2  # multiSampleMap
    if rank < 6:
        pos += 16  # embedded name

    voice_flags = buf[pos]
    pos += 6
    if rank >= 1:
        pos += 2  # transposeRange

    n_fx = 4 if rank >= 5 else 2
    for _ in range(n_fx):
        pos += 67 if rank >= 5 else (66 if rank >= 3 else 17)

    pos += 3
    if rank >= 5:
        pos += 3
    unknown_packed = buf[pos]
    pos += 1
    if rank >= 2:
        pos += 1
    if rank >= 3:
        pos += 6
    pos += 14
    if rank >= 4:
        pos += 3

    def _patch_osc_ms(cur_pos: int) -> int:
        id_pos = cur_pos
        ms_id = 0
        if rank >= 1:
            ms_id = struct.unpack_from(">Q", buf, cur_pos)[0]
            cur_pos += 8
        num_pos = cur_pos
        if rank >= 5:
            ms_num, source = struct.unpack_from(">HB", buf, cur_pos)
            if source == 1 and ms_map and (ms_id, ms_num) in ms_map:
                new_id, new_num = ms_map[(ms_id, ms_num)]
                struct.pack_into(">Q", buf, id_pos, new_id)
                struct.pack_into(">H", buf, num_pos, new_num)
            cur_pos += 6
        else:
            packed, source = struct.unpack_from(">HB", buf, cur_pos)
            ms_num = packed & 0x0FFF
            if source == 1 and ms_map and (ms_id, ms_num) in ms_map:
                new_id, new_num = ms_map[(ms_id, ms_num)]
                if rank >= 1:
                    struct.pack_into(">Q", buf, id_pos, new_id)
                new_packed = (packed & 0xF000) | (new_num & 0x0FFF)
                struct.pack_into(">H", buf, num_pos, new_packed)
            cur_pos += 4
        return cur_pos

    n_osc = unknown_packed & 0x3F
    for _ in range(n_osc):
        pos = _patch_osc_ms(pos)  # high
        pos = _patch_osc_ms(pos)  # low
        pos += 4
        if rank >= 1:
            pos += 2
        if rank >= 3:
            pos += 1
        if rank >= 4:
            pos += 2
        if rank >= 5:
            pos += 2
        if rank >= 2:
            pos += 4
            if rank == 2:
                pos += 4
        pos += 20 + 4 + 90
        if rank >= 1:
            pos += 2
        pos += 22
        if rank >= 5:
            pos += 6
        pos += 4

    if voice_flags & FLAG_IS_DRUM_KIT:
        if rank == 0:
            for _ in range(128):
                for _ in range(2):
                    bank_num = buf[pos]
                    ds_num = struct.unpack_from(">H", buf, pos + 2)[0]
                    if bank_num > 0 and ds_map and (0, ds_num) in ds_map:
                        _, new_num = ds_map[(0, ds_num)]
                        struct.pack_into(">H", buf, pos + 2, new_num)
                    pos += 12
                pos += 8
        else:
            pos += 128 * 18
            packed_layers = struct.unpack_from(">H", buf, pos)[0]
            pos += 2
            has_id = bool(packed_layers & 0x8000)
            n_layers = packed_layers & 0x7FFF
            for _ in range(n_layers):
                bank_num = buf[pos]
                num_pos = pos + 2
                ds_num = struct.unpack_from(">H", buf, num_pos)[0]
                pos += 11
                pos += 11 if rank >= 5 else 1
                id_pos = pos
                ds_id = 0
                if has_id:
                    ds_id = struct.unpack_from(">Q", buf, id_pos)[0]
                    pos += 8
                if bank_num > 0 and ds_map and (ds_id, ds_num) in ds_map:
                    new_id, new_num = ds_map[(ds_id, ds_num)]
                    struct.pack_into(">H", buf, num_pos, new_num)
                    if has_id:
                        struct.pack_into(">Q", buf, id_pos, new_id)

    if pos != len(buf):
        raise PcgParseError(f"Remap size mismatch ({FORMAT_NAMES[rank]}): {pos} != {len(buf)}")
    return bytes(buf)


def parse_pcg_file(path: Path | str) -> List[SoundEntry]:
    p = Path(path)
    kf: KorfFile = parse_korf_file(p)
    entries: List[SoundEntry] = []
    for toc_entry, chunk in zip(kf.toc_entries, kf.data_chunks):
        raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
        entries.append(
            parse_sound_chunk(
                raw,
                tag=chunk.tag,
                name=toc_entry.name,
                bank_file=p.name,
                bank_id=toc_entry.bank_id,
                slot_index=toc_entry.slot_index,
            )
        )
    return entries
