"""Backend engine for cleaning, minimal-exporting, and merging Korg Pa600 .SET folders.

Provides three verified operations:
  1. `clean_unused_pcm(src_set, out_set)` — removes unreferenced PCM samples &
     re-indexes RAM.KMP while preserving all Styles, Sounds, Drum Kits, etc.
  2. `export_styles_to_new_set(src_set, style_refs, out_set)` — builds a minimal
     self-contained .SET containing only the chosen Styles and their transitive
     dependencies (Sounds, Drum Kits, MultiSamples, DrumSamples, PCM).
  3. `merge_styles_into_set(base_set, donor_set, style_refs, out_set)` — copies
     chosen Styles + transitive dependencies from `donor_set` into `base_set`,
     deduplicating PCM samples (by ID and audio SHA-256), remapping all IDs and
     bank slots, and strictly enforcing the 96 MiB Pa600 User PCM limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import os
from pathlib import Path
import shutil
import stat
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from .dependency_graph import SetDependencyGraph
from .kmp import (
    DrumSampleEntry,
    KeyboardZone,
    MultiSampleEntry,
    MultiSamplesData,
    SampleEntry,
    serialize_kmp_bytes,
)
from .korf import KorfBuildItem, KorfChunk, KorfFile, KorfTocEntry, build_korf_bytes, parse_korf_file
from .oc31 import compress_oc31, decompress_oc3x
from .pcg import SoundEntry, remap_sound_chunk
from .pcm import PA600_MAX_PCM_BYTES, PcmLimitExceededError, PcmSample, pack_pcm_banks
from .performance import (
    ProgramChangeSeq,
    extract_v1_keyboard_block,
    parse_sty_midi_tracks,
    remap_performance_chunk,
    remap_sty_midi_chunk,
    scale_pad_volumes,
    set_pad_track0_volume,
    set_style_tempo,
    splice_v1_sts_blocks,
)

KMP_CHUNK_TAG = b"\x11\x03\x00\x38"

# Pa600 User Sound bank metadata: (filename, toc_bank_id, msb, lsb)
USER_SOUND_BANKS = [
    ("USER01.PCG", 0x09, 121, 64),
    ("USER02.PCG", 0x0A, 121, 65),
]
USER_DK_BANK = ("USERDK.PCG", 0x0B, 120, 64)

# Pa600 Style bank filenames and their TOC bank_id
STYLE_BANK_IDS: Dict[str, int] = {
    "USER01.STY": 0x11,
    "USER02.STY": 0x12,
    "USER03.STY": 0x13,
    **{f"FAVORITE{i:02d}.STY": 0x13 + i for i in range(1, 13)},
}

# Pa600 Performance bank filenames and their TOC bank_id (40 slots per bank)
PERF_BANK_IDS: Dict[str, int] = {
    f"BANK{i:02d}.PRF": i - 1 for i in range(1, 9)
}

# Pa600 Pad bank filenames and their TOC bank_id (32 slots per bank)
PAD_BANK_IDS: Dict[str, int] = {
    f"USER{i:02d}.PAD": 0x13 + i for i in range(1, 11)
}


class MergeError(ValueError):
    """Raised when a merge/export operation cannot allocate slots or resolve items."""


@dataclass
class MergeReport:
    output_dir: Path
    styles_copied: int = 0
    performances_copied: int = 0
    pads_copied: int = 0
    sounds_added: int = 0
    drumkits_added: int = 0
    multisamples_added: int = 0
    multisamples_deduplicated: int = 0
    drum_samples_added: int = 0
    drum_samples_deduplicated: int = 0
    pcm_samples_added: int = 0
    pcm_samples_deduplicated: int = 0
    pcm_samples_removed: int = 0
    final_pcm_count: int = 0
    final_pcm_bytes: int = 0
    warnings: List[str] = field(default_factory=list)

    @property
    def final_pcm_mib(self) -> float:
        return self.final_pcm_bytes / (1024 * 1024)


def _audio_fingerprint(pcm: PcmSample) -> bytes:
    """Content hash of a PCM sample's audio + rate + format for deduplication."""
    h = hashlib.sha256()
    h.update(pcm.sample_rate.to_bytes(4, "big"))
    h.update(bytes([pcm.channels, pcm.bits_per_sample]))
    h.update(pcm.audio_s16be)
    return h.digest()


def _make_writable_tree(root: Path) -> None:
    """Clear Windows read-only attributes (common on Korg .SET files) under `root`."""
    if not root.exists():
        return
    for p in [root, *root.rglob("*")]:
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass


def _safe_rmtree(path: Path) -> None:
    if path.exists():
        _make_writable_tree(path)
        shutil.rmtree(path)


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.unlink()
    path.write_bytes(data)


def _write_kmp_file(out_path: Path, kmp: MultiSamplesData) -> None:
    raw = serialize_kmp_bytes(kmp)
    comp = compress_oc31(raw)
    item = KorfBuildItem(
        name="RAM",
        resource_type=0x05,
        bank_id=0x01,
        slot_index=0x00,
        extra_meta=b"\x03\x00\x00",
        chunk_tag=KMP_CHUNK_TAG,
        payload=comp,
    )
    _write_bytes(out_path, build_korf_bytes([item]))


def _write_pcm_dir(pcm_dir: Path, samples: List[PcmSample], max_bytes: int = PA600_MAX_PCM_BYTES) -> int:
    _safe_rmtree(pcm_dir)
    pcm_dir.mkdir(parents=True, exist_ok=True)
    packed = pack_pcm_banks(samples, max_total_bytes=max_bytes)
    total_disk = 0
    for fname, fbytes in packed:
        _write_bytes(pcm_dir / fname, fbytes)
        total_disk += len(fbytes)
    return total_disk


def _compress_if_needed(raw: bytes, tag: bytes) -> bytes:
    if tag[3] & 0x20:
        return compress_oc31(raw)
    return raw


def _load_korf_items_map(path: Path) -> List[KorfBuildItem]:
    if not path.exists():
        return []
    kf = parse_korf_file(path)
    items: List[KorfBuildItem] = []
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        items.append(
            KorfBuildItem(
                name=e.name,
                resource_type=e.resource_type,
                bank_id=e.bank_id,
                slot_index=e.slot_index,
                extra_meta=e.extra_meta,
                chunk_tag=c.tag,
                payload=c.payload,
                raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
            )
        )
    return items


def clean_unused_pcm(
    src_set: Path | str,
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Copy `src_set` to `out_set` removing all PCM samples not referenced by any Sound/DrumKit."""
    src = Path(src_set)
    dst = Path(out_set)
    _safe_rmtree(dst)
    shutil.copytree(src, dst)
    _make_writable_tree(dst)

    g = SetDependencyGraph(src)
    used_kmp_indices: Set[int] = set()
    sample_id_to_idx = {s.sample_id: i for i, s in enumerate(g.kmp.samples)}
    for snd in g.sounds_by_key.values():
        sdeps = g.resolve_sound_dependencies(snd)
        for ks in sdeps.kmp_samples:
            if ks.sample_id in sample_id_to_idx:
                used_kmp_indices.add(sample_id_to_idx[ks.sample_id])

    # Keep only SampleEntries that are both referenced AND have PCM data
    old_to_new_sample: Dict[int, int] = {}
    new_samples: List[SampleEntry] = []
    new_pcm_list: List[PcmSample] = []
    for old_idx, se in enumerate(g.kmp.samples):
        if old_idx in used_kmp_indices and se.sample_id in g.pcm_by_id:
            old_to_new_sample[old_idx] = len(new_samples)
            new_samples.append(se)
            new_pcm_list.append(g.pcm_by_id[se.sample_id])

    removed_pcm = len(g.pcm_by_id) - len(new_pcm_list)

    # Re-index DrumSampleEntry L/R and KeyboardZone sample_number
    new_drums: List[DrumSampleEntry] = []
    for ds in g.kmp.drum_samples:
        nl = old_to_new_sample.get(ds.sample_index_left, -1) if ds.sample_index_left >= 0 else -1
        nr = old_to_new_sample.get(ds.sample_index_right, -1) if ds.sample_index_right >= 0 else -1
        new_drums.append(replace(ds, sample_index_left=nl, sample_index_right=nr))

    new_zones: List[KeyboardZone] = []
    for kz in g.kmp.keyboard_zones:
        ns = old_to_new_sample.get(kz.sample_number, -1) if kz.sample_number >= 0 else -1
        new_zones.append(replace(kz, sample_number=ns))

    new_kmp = MultiSamplesData(
        version=g.kmp.version,
        samples=new_samples,
        drum_samples=new_drums,
        keyboard_zones=new_zones,
        multisamples=list(g.kmp.multisamples),
    )

    _write_kmp_file(dst / "MULTISMP/RAM.KMP", new_kmp)
    total_disk = _write_pcm_dir(dst / "PCM", new_pcm_list, max_bytes=max_pcm_bytes)

    return MergeReport(
        output_dir=dst,
        pcm_samples_removed=removed_pcm,
        final_pcm_count=len(new_pcm_list),
        final_pcm_bytes=total_disk,
    )


def _extract_raw_style_pair(
    sty_path: Path, slot_index: int
) -> Tuple[KorfBuildItem, KorfBuildItem]:
    """Extract the (0x02 Style MIDI item, 0x07 Style Performance item) pair for a slot."""
    kf = parse_korf_file(sty_path)
    sty_item: Optional[KorfBuildItem] = None
    sts_item: Optional[KorfBuildItem] = None
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        if e.slot_index == slot_index:
            item = KorfBuildItem(
                name=e.name,
                resource_type=e.resource_type,
                bank_id=e.bank_id,
                slot_index=e.slot_index,
                extra_meta=e.extra_meta,
                chunk_tag=c.tag,
                payload=c.payload,
                raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
            )
            if e.resource_type == 0x02:
                sty_item = item
            elif e.resource_type == 0x07:
                sts_item = item
    if sty_item is None or sts_item is None:
        raise MergeError(f"Style slot {slot_index} not found in {sty_path.name}")
    return sty_item, sts_item


def _extract_raw_sound_item(pcg_path: Path, slot_index: int) -> KorfBuildItem:
    kf = parse_korf_file(pcg_path)
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        if e.slot_index == slot_index:
            return KorfBuildItem(
                name=e.name,
                resource_type=e.resource_type,
                bank_id=e.bank_id,
                slot_index=e.slot_index,
                extra_meta=e.extra_meta,
                chunk_tag=c.tag,
                payload=c.payload,
                raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
            )
    raise MergeError(f"Sound slot {slot_index} not found in {pcg_path.name}")


def _extract_raw_perf_item(prf_path: Path, slot_index: int) -> KorfBuildItem:
    kf = parse_korf_file(prf_path)
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        if e.slot_index == slot_index and e.resource_type == 0x01:
            return KorfBuildItem(
                name=e.name,
                resource_type=e.resource_type,
                bank_id=e.bank_id,
                slot_index=e.slot_index,
                extra_meta=e.extra_meta,
                chunk_tag=c.tag,
                payload=c.payload,
                raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
            )
    raise MergeError(f"Performance slot {slot_index} not found in {prf_path.name}")


def _extract_raw_pad_item(pad_path: Path, slot_index: int) -> KorfBuildItem:
    kf = parse_korf_file(pad_path)
    for e, c in zip(kf.toc_entries, kf.data_chunks):
        if e.resource_type == 0x09 and e.slot_index == slot_index:
            return KorfBuildItem(
                name=e.name,
                resource_type=e.resource_type,
                bank_id=e.bank_id,
                slot_index=e.slot_index,
                extra_meta=e.extra_meta,
                chunk_tag=c.tag,
                payload=c.payload,
                raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
            )
    raise MergeError(f"Pad slot {slot_index} not found in {pad_path.name}")


def _merge_core(
    base_dir: Optional[Path],
    donor_dir: Path,
    style_refs: Sequence[Tuple[str, int]],
    out_dir: Path,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
    perf_refs: Sequence[Tuple[str, int]] = (),
    sound_refs: Sequence[Tuple[str, int]] = (),
    pad_refs: Sequence[Tuple[str, int]] = (),
    style_target_slots: Sequence[Optional[Tuple[str, int]]] = (),
    style_sts_masks: Optional[Sequence[Optional[Sequence[str]]]] = None,
    style_tempos: Optional[Sequence[Optional[int]]] = None,
    perf_target_slots: Sequence[Optional[Tuple[str, int]]] = (),
    pad_target_slots: Sequence[Optional[Tuple[str, int]]] = (),
    pad_volumes: Sequence[Optional[int]] = (),
    pad_volume_scales: Sequence[Optional[int]] = (),
    sts_overrides: Sequence[Tuple[str, int, str, str, int]] = (),
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> MergeReport:
    """Core implementation shared by Style & Performance export/merge operations."""
    _safe_rmtree(out_dir)

    total_steps = max(1, len(style_refs) + len(perf_refs) + len(sound_refs) + len(pad_refs) + 2)
    step = 0

    def _emit_progress(msg: str, advance: int = 1) -> None:
        nonlocal step
        step += advance
        if progress_cb is not None:
            progress_cb(min(step, total_steps), total_steps, msg)

    report = MergeReport(output_dir=out_dir)
    donor_g = SetDependencyGraph(donor_dir)

    if base_dir is not None:
        shutil.copytree(base_dir, out_dir)
        _make_writable_tree(out_dir)
        base_g = SetDependencyGraph(base_dir)
        kmp_samples = list(base_g.kmp.samples)
        kmp_drums = list(base_g.kmp.drum_samples)
        kmp_zones = list(base_g.kmp.keyboard_zones)
        kmp_ms = list(base_g.kmp.multisamples)
        pcm_list: List[PcmSample] = [
            base_g.pcm_by_id[s.sample_id] for s in kmp_samples if s.sample_id in base_g.pcm_by_id
        ]
    else:
        for sub in ("GLOBAL", "MULTISMP", "PAD", "PCM", "PERFORM", "SONGBOOK", "SOUND", "STYLE"):
            (out_dir / sub).mkdir(parents=True, exist_ok=True)
        # Copy donor GLOBAL so Pa600 has valid global settings if loaded standalone
        if (donor_dir / "GLOBAL").is_dir():
            for gf in (donor_dir / "GLOBAL").glob("*"):
                if gf.is_file():
                    shutil.copy2(gf, out_dir / "GLOBAL" / gf.name)
        kmp_samples = []
        kmp_drums = []
        kmp_zones = []
        kmp_ms = []
        pcm_list = []

    def _alloc_unique_id(preferred_id: int, used_ids: Set[int]) -> int:
        candidate = preferred_id if preferred_id != 0 else 1
        while candidate in used_ids or candidate == 0:
            candidate = (candidate + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
        return candidate

    # Build lookup tables on target KMP & PCM for deduplication
    target_sample_idx_by_id: Dict[int, int] = {s.sample_id: i for i, s in enumerate(kmp_samples)}
    target_sample_idx_by_fp: Dict[bytes, int] = {}
    for idx, se in enumerate(kmp_samples):
        if base_dir is not None and se.sample_id in base_g.pcm_by_id:
            target_sample_idx_by_fp[_audio_fingerprint(base_g.pcm_by_id[se.sample_id])] = idx

    target_ds_idx_by_id: Dict[int, int] = {d.drum_sample_id: i for i, d in enumerate(kmp_drums)}
    target_ms_idx_by_id: Dict[int, int] = {m.multisample_id: i for i, m in enumerate(kmp_ms)}

    donor_sample_map: Dict[int, int] = {}
    donor_ds_map: Dict[int, Tuple[int, int]] = {}
    donor_ms_map: Dict[int, Tuple[int, int]] = {}

    def _import_donor_sample(donor_sample_idx: int) -> int:
        if donor_sample_idx < 0 or donor_sample_idx >= len(donor_g.kmp.samples):
            return -1
        if donor_sample_idx in donor_sample_map:
            return donor_sample_map[donor_sample_idx]
        se = donor_g.kmp.samples[donor_sample_idx]
        pcm = donor_g.pcm_by_id.get(se.sample_id)
        if pcm is not None:
            fp = _audio_fingerprint(pcm)
            if fp in target_sample_idx_by_fp:
                t_idx = target_sample_idx_by_fp[fp]
                report.pcm_samples_deduplicated += 1
                donor_sample_map[donor_sample_idx] = t_idx
                return t_idx
            if se.sample_id in target_sample_idx_by_id:
                new_sid = _alloc_unique_id(se.sample_id, set(target_sample_idx_by_id.keys()))
                se = replace(se, sample_id=new_sid)
                pcm = replace(
                    pcm,
                    sample_id=new_sid,
                    raw_header=struct.pack(">Q", new_sid) + pcm.raw_header[8:],
                )
            new_idx = len(kmp_samples)
            kmp_samples.append(se)
            pcm_list.append(pcm)
            target_sample_idx_by_id[se.sample_id] = new_idx
            target_sample_idx_by_fp[fp] = new_idx
            report.pcm_samples_added += 1
            donor_sample_map[donor_sample_idx] = new_idx
            return new_idx
        report.warnings.append(f"Donor SampleEntry {donor_sample_idx} ({se.name}) has no PCM data")
        return -1

    def _import_donor_drum_sample(donor_ds_id: int, donor_ds_num: int) -> Tuple[int, int]:
        pair = donor_g.ds_by_id.get(donor_ds_id) if donor_ds_id else None
        if pair is None and 0 <= donor_ds_num < len(donor_g.kmp.drum_samples):
            pair = (donor_ds_num, donor_g.kmp.drum_samples[donor_ds_num])
        if pair is None:
            report.warnings.append(f"Missing donor DrumSample id=0x{donor_ds_id:X} num={donor_ds_num}")
            return (donor_ds_id, donor_ds_num)
        d_idx, ds = pair
        if d_idx in donor_ds_map:
            return donor_ds_map[d_idx]
        new_l = _import_donor_sample(ds.sample_index_left) if ds.sample_index_left >= 0 else -1
        new_r = _import_donor_sample(ds.sample_index_right) if ds.sample_index_right >= 0 else -1
        if ds.drum_sample_id in target_ds_idx_by_id:
            t_idx = target_ds_idx_by_id[ds.drum_sample_id]
            t_ds = kmp_drums[t_idx]
            if t_ds.sample_index_left == new_l and t_ds.sample_index_right == new_r:
                report.drum_samples_deduplicated += 1
                res = (t_ds.drum_sample_id, t_idx)
                donor_ds_map[d_idx] = res
                return res
            new_ds_id = _alloc_unique_id(ds.drum_sample_id, set(target_ds_idx_by_id.keys()))
        else:
            new_ds_id = ds.drum_sample_id
        new_ds = replace(ds, drum_sample_id=new_ds_id, sample_index_left=new_l, sample_index_right=new_r)
        new_idx = len(kmp_drums)
        kmp_drums.append(new_ds)
        target_ds_idx_by_id[new_ds.drum_sample_id] = new_idx
        report.drum_samples_added += 1
        res = (new_ds.drum_sample_id, new_idx)
        donor_ds_map[d_idx] = res
        return res

    def _import_donor_multisample(donor_ms_id: int, donor_ms_num: int) -> Tuple[int, int]:
        pair = donor_g.ms_by_id.get(donor_ms_id) if donor_ms_id else None
        if pair is None and 0 <= donor_ms_num < len(donor_g.kmp.multisamples):
            pair = (donor_ms_num, donor_g.kmp.multisamples[donor_ms_num])
        if pair is None:
            report.warnings.append(f"Missing donor MultiSample id=0x{donor_ms_id:X} num={donor_ms_num}")
            return (donor_ms_id, donor_ms_num)
        m_idx, ms = pair
        if m_idx in donor_ms_map:
            return donor_ms_map[m_idx]
        old_zones = [
            donor_g.kmp.keyboard_zones[ms.key_zone_base_index + z_off]
            for z_off in range(ms.n_key_zones)
        ]
        new_zone_samples = [
            _import_donor_sample(old_z.sample_number) if old_z.sample_number >= 0 else -1
            for old_z in old_zones
        ]
        if ms.multisample_id in target_ms_idx_by_id:
            t_idx = target_ms_idx_by_id[ms.multisample_id]
            t_ms = kmp_ms[t_idx]
            t_zone_samples = [
                kmp_zones[t_ms.key_zone_base_index + z_off].sample_number
                for z_off in range(t_ms.n_key_zones)
            ]
            if (
                t_ms.n_key_zones == ms.n_key_zones
                and t_ms.key_zone_index == ms.key_zone_index
                and t_zone_samples == new_zone_samples
            ):
                report.multisamples_deduplicated += 1
                res = (t_ms.multisample_id, t_idx)
                donor_ms_map[m_idx] = res
                return res
            new_ms_id = _alloc_unique_id(ms.multisample_id, set(target_ms_idx_by_id.keys()))
        else:
            new_ms_id = ms.multisample_id
        new_kz_base = len(kmp_zones)
        for old_z, new_s in zip(old_zones, new_zone_samples):
            kmp_zones.append(replace(old_z, sample_number=new_s))
        new_ms = replace(ms, multisample_id=new_ms_id, key_zone_base_index=new_kz_base)
        new_idx = len(kmp_ms)
        kmp_ms.append(new_ms)
        target_ms_idx_by_id[new_ms.multisample_id] = new_idx
        report.multisamples_added += 1
        res = (new_ms.multisample_id, new_idx)
        donor_ms_map[m_idx] = res
        return res

    # Load existing target SOUND banks into mutable dicts: bank_file -> {slot_idx: KorfBuildItem}
    sound_banks: Dict[str, Dict[int, KorfBuildItem]] = {}
    target_sound_by_fp: Dict[Tuple[bool, bytes], ProgramChangeSeq] = {}
    for fname, _, msb, lsb in USER_SOUND_BANKS + [USER_DK_BANK]:
        is_dk_bank = fname == USER_DK_BANK[0]
        items = _load_korf_items_map(out_dir / "SOUND" / fname)
        sound_banks[fname] = {it.slot_index: it for it in items}
        for it in items:
            raw_b = decompress_oc3x(it.payload) if (it.chunk_tag[3] & 0x20) else it.payload
            fp = (is_dk_bank, hashlib.sha256(it.chunk_tag + raw_b).digest())
            target_sound_by_fp.setdefault(
                fp, ProgramChangeSeq(msb=msb, lsb=lsb, sound_set=0, pc=it.slot_index)
            )

    # Track donor (bank_file_upper, old_pc) -> new ProgramChangeSeq
    donor_sound_slot_map: Dict[Tuple[str, int], ProgramChangeSeq] = {}

    def _allocate_sound_slot(is_dk: bool) -> Tuple[str, int, int, int, int]:
        candidates = [USER_DK_BANK] if is_dk else USER_SOUND_BANKS
        for fname, toc_bank_id, msb, lsb in candidates:
            used = sound_banks[fname]
            for slot in range(128):
                if slot not in used:
                    return (fname, toc_bank_id, msb, lsb, slot)
        kind = "User DrumKit (128/128)" if is_dk else "User Sound (USER01+USER02: 256/256)"
        raise MergeError(f"No free {kind} slots left in target .SET!")

    def _import_donor_sound(donor_bank: str, donor_slot: int) -> ProgramChangeSeq:
        key = (donor_bank.upper(), donor_slot)
        if key in donor_sound_slot_map:
            return donor_sound_slot_map[key]

        snd = donor_g.sounds_by_key.get(key)
        if snd is None:
            raise MergeError(f"Donor sound {donor_bank}[{donor_slot}] not found")

        ms_map: Dict[Tuple[int, int], Tuple[int, int]] = {}
        ds_map: Dict[Tuple[int, int], Tuple[int, int]] = {}
        if snd.is_drum_kit:
            for dsid, dsnum in snd.ram_drum_sample_refs():
                ds_map[(dsid, dsnum)] = _import_donor_drum_sample(dsid, dsnum)
        else:
            for msid, msnum in snd.ram_multisample_refs():
                ms_map[(msid, msnum)] = _import_donor_multisample(msid, msnum)

        raw_item = _extract_raw_sound_item(donor_dir / "SOUND" / donor_bank, donor_slot)
        raw_decomp = (
            decompress_oc3x(raw_item.payload)
            if (raw_item.chunk_tag[3] & 0x20)
            else raw_item.payload
        )
        patched_raw = remap_sound_chunk(raw_decomp, raw_item.chunk_tag, ms_map=ms_map, ds_map=ds_map)

        # Deduplicate identical Sound / DrumKit already present in Target!
        snd_fp = (snd.is_drum_kit, hashlib.sha256(raw_item.chunk_tag + patched_raw).digest())
        if snd_fp in target_sound_by_fp:
            existing_pcs = target_sound_by_fp[snd_fp]
            donor_sound_slot_map[key] = existing_pcs
            return existing_pcs

        patched_payload = _compress_if_needed(patched_raw, raw_item.chunk_tag)

        # Allocate slot in target Sound/DK bank
        tgt_fname, tgt_bank_id, tgt_msb, tgt_lsb, tgt_slot = _allocate_sound_slot(snd.is_drum_kit)
        new_item = KorfBuildItem(
            name=raw_item.name,
            resource_type=raw_item.resource_type,
            bank_id=tgt_bank_id,
            slot_index=tgt_slot,
            extra_meta=raw_item.extra_meta,
            chunk_tag=raw_item.chunk_tag,
            payload=patched_payload,
            raw_name_18=raw_item.raw_name_18,
        )
        sound_banks[tgt_fname][tgt_slot] = new_item
        if snd.is_drum_kit:
            report.drumkits_added += 1
        else:
            report.sounds_added += 1

        pcs = ProgramChangeSeq(msb=tgt_msb, lsb=tgt_lsb, sound_set=0, pc=tgt_slot)
        donor_sound_slot_map[key] = pcs
        target_sound_by_fp[snd_fp] = pcs
        return pcs

    # Load existing target STYLE banks into mutable dicts: sty_fname -> {slot: (sty_item, sts_item)}
    style_banks: Dict[str, Dict[int, Tuple[KorfBuildItem, KorfBuildItem]]] = {}
    for sty_fname in STYLE_BANK_IDS:
        p = out_dir / "STYLE" / sty_fname
        slots_map: Dict[int, Tuple[KorfBuildItem, KorfBuildItem]] = {}
        if p.exists():
            kf = parse_korf_file(p)
            by_slot: Dict[int, Dict[int, KorfBuildItem]] = {}
            for e, c in zip(kf.toc_entries, kf.data_chunks):
                by_slot.setdefault(e.slot_index, {})[e.resource_type] = KorfBuildItem(
                    name=e.name,
                    resource_type=e.resource_type,
                    bank_id=e.bank_id,
                    slot_index=e.slot_index,
                    extra_meta=e.extra_meta,
                    chunk_tag=c.tag,
                    payload=c.payload,
                    raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
                )
            for sl, pair_dict in by_slot.items():
                if 0x02 in pair_dict and 0x07 in pair_dict:
                    slots_map[sl] = (pair_dict[0x02], pair_dict[0x07])
        style_banks[sty_fname] = slots_map

    def _allocate_style_slot(
        preferred_fname: str, preferred_slot: Optional[int] = None
    ) -> Tuple[str, int, int]:
        if (
            preferred_slot is not None
            and preferred_fname in STYLE_BANK_IDS
            and 0 <= preferred_slot < 40
            and preferred_slot not in style_banks[preferred_fname]
        ):
            return (preferred_fname, STYLE_BANK_IDS[preferred_fname], preferred_slot)
        order = [preferred_fname] + [f for f in STYLE_BANK_IDS if f != preferred_fname]
        for fname in order:
            if fname not in STYLE_BANK_IDS:
                continue
            used = style_banks[fname]
            for slot in range(40):  # 40 style slots per Pa600 bank
                if slot not in used:
                    return (fname, STYLE_BANK_IDS[fname], slot)
        raise MergeError("No free Style slots left in target .SET!")

    # Index donor styles by (filename_upper, slot_index)
    donor_styles_by_key = {(st.source_file.upper(), st.slot_index): st for st in donor_g.styles}

    # Copy each requested Style + its transitive dependencies
    for idx_s, (req_fname, req_slot) in enumerate(style_refs):
        st_perf = donor_styles_by_key.get((req_fname.upper(), req_slot))
        if st_perf is None:
            raise MergeError(f"Donor style {req_fname}[{req_slot}] not found in {donor_dir.name}")

        allowed_sections: Optional[Set[str]] = None
        excluded_sections: Optional[Set[str]] = None
        if style_sts_masks is not None and idx_s < len(style_sts_masks) and style_sts_masks[idx_s] is not None:
            allowed_sts = set(style_sts_masks[idx_s] or ())
            allowed_sections = {"Accompany", *allowed_sts}
            excluded_sections = {f"STS{i}" for i in range(1, 5)} - allowed_sts

        # Import all referenced User Sounds & Drum Kits (filtered by STS selection if provided)
        for trk in st_perf.user_sound_refs():
            if allowed_sections is not None and trk.section not in allowed_sections:
                continue
            bfile = trk.pcs.user_bank_file
            if bfile and (bfile.upper(), trk.pcs.pc) in donor_g.sounds_by_key:
                _import_donor_sound(bfile.upper(), trk.pcs.pc)
            elif bfile:
                report.warnings.append(
                    f"Style '{st_perf.name}' ({req_fname}[{req_slot + 1}]) missing ref: "
                    f"{trk.section}.{trk.track_name} -> {bfile.upper()}[{trk.pcs.pc}]"
                )

        sty_item, sts_item = _extract_raw_style_pair(donor_dir / "STYLE" / req_fname, req_slot)
        sty_raw = (
            decompress_oc3x(sty_item.payload)
            if (sty_item.chunk_tag[3] & 0x20)
            else sty_item.payload
        )
        patched_sty_raw = remap_sty_midi_chunk(sty_raw, donor_sound_slot_map)
        patched_sty_payload = (
            _compress_if_needed(patched_sty_raw, sty_item.chunk_tag)
            if patched_sty_raw != sty_raw
            else sty_item.payload
        )

        sts_raw = (
            decompress_oc3x(sts_item.payload)
            if (sts_item.chunk_tag[3] & 0x20)
            else sts_item.payload
        )
        patched_sts_raw = remap_performance_chunk(
            sts_raw, sts_item.chunk_tag, donor_sound_slot_map, exclude_sections=excluded_sections
        )
        tempo_override = (
            style_tempos[idx_s]
            if style_tempos is not None and idx_s < len(style_tempos)
            else None
        )
        if tempo_override is not None:
            patched_sts_raw = set_style_tempo(patched_sts_raw, tempo_override)
        patched_sts_payload = _compress_if_needed(patched_sts_raw, sts_item.chunk_tag)

        tgt_hint = style_target_slots[idx_s] if idx_s < len(style_target_slots) else None
        pref_b = tgt_hint[0].upper() if tgt_hint else req_fname.upper()
        pref_sl = tgt_hint[1] if tgt_hint else None
        tgt_sty_fname, tgt_sty_bank_id, tgt_sty_slot = _allocate_style_slot(pref_b, pref_sl)
        new_sty_item = replace(
            sty_item,
            bank_id=tgt_sty_bank_id,
            slot_index=tgt_sty_slot,
            payload=patched_sty_payload,
        )
        new_sts_item = replace(
            sts_item,
            bank_id=tgt_sty_bank_id,
            slot_index=tgt_sty_slot,
            payload=patched_sts_payload,
        )
        style_banks[tgt_sty_fname][tgt_sty_slot] = (new_sty_item, new_sts_item)
        report.styles_copied += 1
        _emit_progress(f"Styles: {idx_s + 1}/{len(style_refs)} ({st_perf.name})")

    # Load existing target PERFORM banks if any perf_refs were requested
    perf_banks: Dict[str, Dict[int, KorfBuildItem]] = {}
    if perf_refs:
        for prf_fname in PERF_BANK_IDS:
            items = _load_korf_items_map(out_dir / "PERFORM" / prf_fname)
            perf_banks[prf_fname] = {it.slot_index: it for it in items if it.resource_type == 0x01}

        def _allocate_perf_slot(preferred_fname: str) -> Tuple[str, int, int]:
            order = [preferred_fname] + [f for f in PERF_BANK_IDS if f != preferred_fname]
            for fname in order:
                if fname not in PERF_BANK_IDS:
                    continue
                used = perf_banks[fname]
                for slot in range(40):  # 40 performance slots per Pa600 bank
                    if slot not in used:
                        return (fname, PERF_BANK_IDS[fname], slot)
            raise MergeError("No free Performance slots left in target .SET!")

        donor_perfs_by_key = {
            (p.source_file.upper(), p.slot_index): p for p in donor_g.performances
        }

        for idx_p, (req_fname, req_slot) in enumerate(perf_refs):
            perf_info = donor_perfs_by_key.get((req_fname.upper(), req_slot))
            if perf_info is None:
                raise MergeError(
                    f"Donor performance {req_fname}[{req_slot}] not found in {donor_dir.name}"
                )

            for trk in perf_info.user_sound_refs():
                bfile = trk.pcs.user_bank_file
                if bfile and (bfile.upper(), trk.pcs.pc) in donor_g.sounds_by_key:
                    _import_donor_sound(bfile.upper(), trk.pcs.pc)
                elif bfile:
                    report.warnings.append(
                        f"Performance '{perf_info.name}' ({req_fname}[{req_slot + 1}]) missing ref: "
                        f"{trk.section}.{trk.track_name} -> {bfile.upper()}[{trk.pcs.pc}]"
                    )

            prf_item = _extract_raw_perf_item(donor_dir / "PERFORM" / req_fname, req_slot)
            prf_raw = (
                decompress_oc3x(prf_item.payload)
                if (prf_item.chunk_tag[3] & 0x20)
                else prf_item.payload
            )
            patched_prf_raw = remap_performance_chunk(
                prf_raw, prf_item.chunk_tag, donor_sound_slot_map
            )
            patched_prf_payload = _compress_if_needed(patched_prf_raw, prf_item.chunk_tag)

            tgt_prf_fname, tgt_prf_bank_id, tgt_prf_slot = _allocate_perf_slot(req_fname.upper())
            new_prf_item = replace(
                prf_item,
                bank_id=tgt_prf_bank_id,
                slot_index=tgt_prf_slot,
                payload=patched_prf_payload,
            )
            perf_banks[tgt_prf_fname][tgt_prf_slot] = new_prf_item
            report.performances_copied += 1
            _emit_progress(f"Performances: {idx_p + 1}/{len(perf_refs)} ({perf_info.name})")

    # Import standalone requested User Sounds & Drum Kits
    for idx_snd, (req_bank, req_slot) in enumerate(sound_refs):
        _import_donor_sound(req_bank.upper(), req_slot)
        _emit_progress(f"Sounds/DKs: {idx_snd + 1}/{len(sound_refs)}")

    # Load & import requested Pads (PAD/USER01..10.PAD, 32 slots per bank)
    pad_banks: Dict[str, Dict[int, KorfBuildItem]] = {}
    if pad_refs:
        for pad_fname in PAD_BANK_IDS:
            items = _load_korf_items_map(out_dir / "PAD" / pad_fname)
            pad_banks[pad_fname] = {it.slot_index: it for it in items if it.resource_type == 0x09}

        def _allocate_pad_slot(
            preferred_fname: str, preferred_slot: Optional[int] = None
        ) -> Tuple[str, int, int]:
            if (
                preferred_slot is not None
                and preferred_fname in PAD_BANK_IDS
                and 0 <= preferred_slot < 32
                and preferred_slot not in pad_banks[preferred_fname]
            ):
                return (preferred_fname, PAD_BANK_IDS[preferred_fname], preferred_slot)
            order = [preferred_fname] + [f for f in PAD_BANK_IDS if f != preferred_fname]
            for fname in order:
                if fname not in PAD_BANK_IDS:
                    continue
                used = pad_banks[fname]
                for slot in range(32):
                    if slot not in used:
                        return (fname, PAD_BANK_IDS[fname], slot)
            raise MergeError("No free Pad slots left in target .SET!")

        for idx_p, (req_fname, req_slot) in enumerate(pad_refs):
            raw_pad = _extract_raw_pad_item(donor_dir / "PAD" / req_fname, req_slot)
            pad_raw = (
                decompress_oc3x(raw_pad.payload)
                if (raw_pad.chunk_tag[3] & 0x20)
                else raw_pad.payload
            )
            for tr in parse_sty_midi_tracks(pad_raw):
                ub = tr.pcs.user_bank_file
                if ub and (ub.upper(), tr.pcs.pc) in donor_g.sounds_by_key:
                    _import_donor_sound(ub, tr.pcs.pc)

            patched_pad_raw = remap_sty_midi_chunk(pad_raw, donor_sound_slot_map)
            vol_override = pad_volumes[idx_p] if idx_p < len(pad_volumes) else None
            if vol_override is not None:
                patched_pad_raw = set_pad_track0_volume(patched_pad_raw, vol_override)
            vol_scale = pad_volume_scales[idx_p] if idx_p < len(pad_volume_scales) else None
            if vol_scale is not None and vol_scale != 100:
                patched_pad_raw = scale_pad_volumes(patched_pad_raw, vol_scale)

            patched_payload = (
                _compress_if_needed(patched_pad_raw, raw_pad.chunk_tag)
                if patched_pad_raw != pad_raw
                else raw_pad.payload
            )
            tgt_hint = pad_target_slots[idx_p] if idx_p < len(pad_target_slots) else None
            pref_b = tgt_hint[0].upper() if tgt_hint else req_fname.upper()
            pref_sl = tgt_hint[1] if tgt_hint else None
            tgt_fname, tgt_bank_id, tgt_slot = _allocate_pad_slot(pref_b, pref_sl)
            pad_banks[tgt_fname][tgt_slot] = replace(
                raw_pad, bank_id=tgt_bank_id, slot_index=tgt_slot, payload=patched_payload
            )
            report.pads_copied += 1
            _emit_progress(f"Pads: {idx_p + 1}/{len(pad_refs)} ({raw_pad.name})")

    # Write updated PAD/*.PAD banks
    for fname, slot_map in pad_banks.items():
        if not slot_map:
            continue
        ordered = [slot_map[k] for k in sorted(slot_map)]
        _write_bytes(out_dir / "PAD" / fname, build_korf_bytes(ordered))

    # Write updated SOUND/*.PCG banks
    for fname, slot_map in sound_banks.items():
        if not slot_map:
            continue
        ordered = [slot_map[k] for k in sorted(slot_map)]
        _write_bytes(out_dir / "SOUND" / fname, build_korf_bytes(ordered))

    # Apply Performance -> Style STS overrides (PerfV1.0)
    if sts_overrides:
        override_perfs_by_key = {
            (p.source_file.upper(), p.slot_index): p for p in donor_g.performances
        }
        replacements_by_style: Dict[Tuple[str, int], Dict[str, bytes]] = {}
        for tgt_sty_bank, tgt_sty_slot, sts_sec, perf_bank, perf_slot in sts_overrides:
            prf_perf = override_perfs_by_key.get((perf_bank.upper(), perf_slot))
            if prf_perf is None:
                raise MergeError(f"Donor performance {perf_bank}[{perf_slot}] not found in {donor_dir.name}")
            for trk in prf_perf.user_sound_refs():
                bfile = trk.pcs.user_bank_file
                if bfile and (bfile.upper(), trk.pcs.pc) in donor_g.sounds_by_key:
                    _import_donor_sound(bfile.upper(), trk.pcs.pc)
            raw_prf = _extract_raw_perf_item(donor_dir / "PERFORM" / perf_bank, perf_slot)
            prf_raw = (
                decompress_oc3x(raw_prf.payload)
                if (raw_prf.chunk_tag[3] & 0x20)
                else raw_prf.payload
            )
            patched_prf_raw = remap_performance_chunk(prf_raw, raw_prf.chunk_tag, donor_sound_slot_map)
            kbd_block = extract_v1_keyboard_block(patched_prf_raw, raw_prf.chunk_tag)
            replacements_by_style.setdefault((tgt_sty_bank.upper(), tgt_sty_slot), {})[sts_sec] = kbd_block

        for (b_fname, b_slot), repls in replacements_by_style.items():
            pair = style_banks.get(b_fname, {}).get(b_slot)
            if pair is None:
                raise MergeError(f"Target style {b_fname}[{b_slot}] not found for STS override")
            sty_it, sts_it = pair
            sts_raw = (
                decompress_oc3x(sts_it.payload)
                if (sts_it.chunk_tag[3] & 0x20)
                else sts_it.payload
            )
            spliced_raw = splice_v1_sts_blocks(sts_raw, sts_it.chunk_tag, repls)
            spliced_payload = _compress_if_needed(spliced_raw, sts_it.chunk_tag)
            style_banks[b_fname][b_slot] = (sty_it, replace(sts_it, payload=spliced_payload))

    # Write updated STYLE/*.STY banks
    for fname, slot_map in style_banks.items():
        if not slot_map:
            continue
        ordered: List[KorfBuildItem] = []
        for sl in sorted(slot_map):
            sty_it, sts_it = slot_map[sl]
            ordered.append(sty_it)
            ordered.append(sts_it)
        _write_bytes(out_dir / "STYLE" / fname, build_korf_bytes(ordered))

    # Write updated PERFORM/*.PRF banks
    for fname, slot_map in perf_banks.items():
        if not slot_map:
            continue
        ordered = [slot_map[k] for k in sorted(slot_map)]
        _write_bytes(out_dir / "PERFORM" / fname, build_korf_bytes(ordered))

    # Write updated MULTISMP/RAM.KMP and PCM/RAM01..xx.PCM (enforcing 96 MiB cap!)
    _emit_progress("Writing Style, Performance, Pad & Sound banks...")
    new_kmp = MultiSamplesData(
        version=3,
        samples=kmp_samples,
        drum_samples=kmp_drums,
        keyboard_zones=kmp_zones,
        multisamples=kmp_ms,
    )
    _write_kmp_file(out_dir / "MULTISMP/RAM.KMP", new_kmp)
    _emit_progress("Packing PCM samples...")
    total_pcm_disk = _write_pcm_dir(out_dir / "PCM", pcm_list, max_bytes=max_pcm_bytes)

    report.final_pcm_count = len(pcm_list)
    report.final_pcm_bytes = total_pcm_disk
    return report


def export_styles_to_new_set(
    src_set: Path | str,
    style_refs: Sequence[Tuple[str, int]],
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Create a minimal standalone .SET containing only `style_refs` and their dependencies."""
    return _merge_core(
        base_dir=None,
        donor_dir=Path(src_set),
        style_refs=style_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )


def merge_styles_into_set(
    base_set: Path | str,
    donor_set: Path | str,
    style_refs: Sequence[Tuple[str, int]],
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Merge `style_refs` (+ transitive dependencies) from `donor_set` into `base_set`."""
    return _merge_core(
        base_dir=Path(base_set),
        donor_dir=Path(donor_set),
        style_refs=style_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )


def export_performances_to_new_set(
    src_set: Path | str,
    perf_refs: Sequence[Tuple[str, int]],
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Create a minimal standalone .SET containing only `perf_refs` and their dependencies."""
    return _merge_core(
        base_dir=None,
        donor_dir=Path(src_set),
        style_refs=(),
        perf_refs=perf_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )


def merge_performances_into_set(
    base_set: Path | str,
    donor_set: Path | str,
    perf_refs: Sequence[Tuple[str, int]],
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Merge `perf_refs` (+ transitive dependencies) from `donor_set` into `base_set`."""
    return _merge_core(
        base_dir=Path(base_set),
        donor_dir=Path(donor_set),
        style_refs=(),
        perf_refs=perf_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )


def merge_sounds_into_set(
    base_set: Path | str,
    donor_set: Path | str,
    sound_refs: Sequence[Tuple[str, int]],
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Merge standalone `sound_refs` (+ MultiSamples/DrumSamples/PCM) into `base_set`."""
    return _merge_core(
        base_dir=Path(base_set),
        donor_dir=Path(donor_set),
        style_refs=(),
        sound_refs=sound_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )


def apply_style_sts_overrides(
    target_set: Path | str,
    perf_donor_set: Path | str,
    sts_overrides: Sequence[Tuple[str, int, str, str, int]],
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Splice PerfV1.0 Performance KeyboardSettings into target Style STS1..4 slots in-place."""
    tgt_dir = Path(target_set)
    tmp_dir = tgt_dir.with_name(tgt_dir.name + ".__tmp_sts")
    report = _merge_core(
        base_dir=tgt_dir,
        donor_dir=Path(perf_donor_set),
        style_refs=(),
        out_dir=tmp_dir,
        max_pcm_bytes=max_pcm_bytes,
        sts_overrides=sts_overrides,
    )
    _safe_rmtree(tgt_dir)
    tmp_dir.rename(tgt_dir)
    return report


def merge_pads_into_set(
    base_set: Path | str,
    donor_set: Path | str,
    pad_refs: Sequence[Tuple[str, int]],
    out_set: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Merge `pad_refs` from `donor_set` into `base_set`."""
    return _merge_core(
        base_dir=Path(base_set),
        donor_dir=Path(donor_set),
        style_refs=(),
        pad_refs=pad_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )


def merge_items_into_set(
    base_set: Path | str,
    donor_set: Path | str,
    out_set: Path | str,
    style_refs: Sequence[Tuple[str, int]] = (),
    sound_refs: Sequence[Tuple[str, int]] = (),
    pad_refs: Sequence[Tuple[str, int]] = (),
    perf_refs: Sequence[Tuple[str, int]] = (),
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
) -> MergeReport:
    """Merge any combination of Styles, Sounds, Pads, and Performances in one pass."""
    return _merge_core(
        base_dir=Path(base_set),
        donor_dir=Path(donor_set),
        style_refs=style_refs,
        sound_refs=sound_refs,
        pad_refs=pad_refs,
        perf_refs=perf_refs,
        out_dir=Path(out_set),
        max_pcm_bytes=max_pcm_bytes,
    )
