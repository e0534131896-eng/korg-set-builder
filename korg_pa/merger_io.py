"""Low-level file I/O, KORF extraction, and unused-PCM cleanup helpers for korg_pa.merger."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import os
from pathlib import Path
import shutil
import stat
from typing import Callable, Dict, List, Optional, Set, Tuple

from .dependency_graph import SetDependencyGraph
from .kmp import (
    DrumSampleEntry,
    KeyboardZone,
    MultiSamplesData,
    SampleEntry,
    serialize_kmp_bytes,
)
from .korf import KorfBuildItem, KorfChunk, KorfFile, KorfTocEntry, build_korf_bytes, parse_korf_file
from .oc31 import compress_oc31, decompress_oc3x
from .pcm import PA600_MAX_PCM_BYTES, PcmSample, pack_pcm_banks

KMP_CHUNK_TAG = b"\x11\x03\x00\x38"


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


def _write_pcm_dir(
    pcm_dir: Path,
    samples: List[PcmSample],
    max_bytes: int = PA600_MAX_PCM_BYTES,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> int:
    _safe_rmtree(pcm_dir)
    pcm_dir.mkdir(parents=True, exist_ok=True)
    packed = pack_pcm_banks(samples, max_total_bytes=max_bytes)
    total_disk = 0
    total_planned = max(1, sum(len(fb) for _, fb in packed))
    for idx, (fname, fbytes) in enumerate(packed):
        _write_bytes(pcm_dir / fname, fbytes)
        total_disk += len(fbytes)
        if progress_cb is not None:
            progress_cb(
                total_disk,
                total_planned,
                f"Writing PCM bank {idx + 1}/{len(packed)} ({fname})...",
            )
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


