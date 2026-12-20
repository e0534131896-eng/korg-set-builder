"""Backend editing, dry-run RAM estimation, and atomic commit engine for Korg Pa600 .SETs.

Supports in-memory staged operations (`EditOperation`) over a base `.SET`:
  - Style Rename, Move (bank/slot), and Delete
  - User Sound / DrumKit Rename, Move (with automatic STS & Performance remapping), and Delete
  - Cross-SET Style Imports (via `merger.merge_styles_into_set`)
  - Unused PCM Cleanup (via `merger.clean_unused_pcm`)
  - Fast `estimate_session_ram` dry-run without disk I/O
  - Atomic `commit_edit_session` with automatic backup on in-place Save
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
import shutil
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union
import uuid

from .dependency_graph import SetDependencyGraph
from .korf import KorfBuildItem, build_korf_bytes, parse_korf_file
from .merger import (
    MergeReport,
    PAD_BANK_IDS,
    PERF_BANK_IDS,
    STYLE_BANK_IDS,
    USER_DK_BANK,
    USER_SOUND_BANKS,
    _audio_fingerprint,
    _compress_if_needed,
    _load_korf_items_map,
    _make_writable_tree,
    _merge_core,
    _safe_rmtree,
    _write_bytes,
    clean_unused_pcm,
)
from .oc31 import decompress_oc3x
from .pcm import PA600_MAX_PCM_BYTES
from .performance import PerformanceInfo, ProgramChangeSeq, remap_performance_chunk, remap_sty_midi_chunk

MAX_KORG_NAME_LEN = 17

_SOUND_BANK_META: Dict[str, Tuple[int, int, int]] = {
    fname: (toc_bank_id, msb, lsb)
    for fname, toc_bank_id, msb, lsb in [*USER_SOUND_BANKS, USER_DK_BANK]
}


class EditError(ValueError):
    """Raised when an edit operation is invalid or conflicts with .SET state."""


@dataclass(frozen=True)
class RenameStyleOp:
    bank_file: str
    slot_index: int
    new_name: str


@dataclass(frozen=True)
class DeleteStyleOp:
    bank_file: str
    slot_index: int


@dataclass(frozen=True)
class MoveStyleOp:
    src_bank: str
    src_slot: int
    dst_bank: str
    dst_slot: int


@dataclass(frozen=True)
class RenameSoundOp:
    bank_file: str
    slot_index: int
    new_name: str


@dataclass(frozen=True)
class DeleteSoundOp:
    bank_file: str
    slot_index: int


@dataclass(frozen=True)
class MoveSoundOp:
    src_bank: str
    src_slot: int
    dst_bank: str
    dst_slot: int


@dataclass(frozen=True)
class RenamePerfOp:
    bank_file: str
    slot_index: int
    new_name: str


@dataclass(frozen=True)
class DeletePerfOp:
    bank_file: str
    slot_index: int


@dataclass(frozen=True)
class MovePerfOp:
    src_bank: str
    src_slot: int
    dst_bank: str
    dst_slot: int


@dataclass(frozen=True)
class ImportStylesOp:
    donor_dir: Path
    style_refs: Tuple[Tuple[str, int], ...]
    target_slots: Tuple[Optional[Tuple[str, int]], ...] = ()
    style_sts_masks: Optional[Tuple[Optional[Tuple[str, ...]], ...]] = None
    style_tempos: Optional[Tuple[Optional[int], ...]] = None


@dataclass(frozen=True)
class ImportPerformancesOp:
    donor_dir: Path
    perf_refs: Tuple[Tuple[str, int], ...]
    target_slots: Tuple[Optional[Tuple[str, int]], ...] = ()


@dataclass(frozen=True)
class ImportSoundsOp:
    donor_dir: Path
    sound_refs: Tuple[Tuple[str, int], ...]
    target_slots: Tuple[Optional[Tuple[str, int]], ...] = ()


@dataclass(frozen=True)
class ImportPadsOp:
    donor_dir: Path
    pad_refs: Tuple[Tuple[str, int], ...]
    target_slots: Tuple[Optional[Tuple[str, int]], ...] = ()
    pad_volumes: Tuple[Optional[int], ...] = ()
    pad_volume_scales: Tuple[Optional[int], ...] = ()


@dataclass(frozen=True)
class RenamePadOp:
    bank_file: str
    slot_index: int
    new_name: str


@dataclass(frozen=True)
class CleanUnusedPcmOp:
    pass


EditOperation = Union[
    RenameStyleOp,
    DeleteStyleOp,
    MoveStyleOp,
    RenameSoundOp,
    DeleteSoundOp,
    MoveSoundOp,
    RenamePerfOp,
    DeletePerfOp,
    MovePerfOp,
    RenamePadOp,
    ImportStylesOp,
    ImportPerformancesOp,
    ImportSoundsOp,
    ImportPadsOp,
    CleanUnusedPcmOp,
]


@dataclass(frozen=True)
class RamEstimate:
    current_bytes: int
    delta_bytes: int
    projected_bytes: int
    unused_bytes: int
    limit_bytes: int = PA600_MAX_PCM_BYTES

    @property
    def exceeds_limit(self) -> bool:
        return self.projected_bytes > self.limit_bytes

    @property
    def current_mib(self) -> float:
        return self.current_bytes / (1024 * 1024)

    @property
    def delta_mib(self) -> float:
        return self.delta_bytes / (1024 * 1024)

    @property
    def projected_mib(self) -> float:
        return self.projected_bytes / (1024 * 1024)

    @property
    def unused_mib(self) -> float:
        return self.unused_bytes / (1024 * 1024)


def validate_korg_name(name: str) -> str:
    """Validate and normalize a Pa600 resource name (1..17 Latin-1 chars)."""
    cleaned = name.strip()
    if not cleaned:
        raise EditError("Name cannot be empty.")
    if len(cleaned) > MAX_KORG_NAME_LEN:
        raise EditError(f"Name '{cleaned}' exceeds {MAX_KORG_NAME_LEN} characters.")
    try:
        cleaned.encode("latin-1")
    except UnicodeEncodeError as exc:
        raise EditError("Name must contain Latin-1 / ASCII characters only.") from exc
    return cleaned


def sound_bank_pcs(bank_file: str, slot_index: int) -> ProgramChangeSeq:
    """Return the ProgramChangeSeq (MSB/LSB/PC) for a User Sound or DrumKit slot."""
    key = bank_file.upper()
    if key not in _SOUND_BANK_META:
        raise EditError(f"Unknown User Sound bank: {bank_file}")
    if not (0 <= slot_index < 128):
        raise EditError(f"Sound slot_index out of range (0..127): {slot_index}")
    _, msb, lsb = _SOUND_BANK_META[key]
    return ProgramChangeSeq(msb=msb, lsb=lsb, sound_set=0, pc=slot_index)


def find_sound_referencers(
    graph: SetDependencyGraph, bank_file: str, slot_index: int
) -> List[PerformanceInfo]:
    """Return all Styles and Performances that reference `(bank_file, slot_index)`."""
    target = (bank_file.upper(), slot_index)
    refs: List[PerformanceInfo] = []
    for perf in [*graph.styles, *graph.performances]:
        for trk in perf.user_sound_refs():
            bfile = trk.pcs.user_bank_file
            if bfile and (bfile.upper(), trk.pcs.pc) == target:
                refs.append(perf)
                break
    return refs


def estimate_session_ram(
    base_graph: Optional[SetDependencyGraph],
    pending_ops: Sequence[EditOperation],
    donor_graphs: Optional[Mapping[Path, SetDependencyGraph]] = None,
) -> RamEstimate:
    """Fast in-memory dry-run estimation of User PCM RAM usage after pending_ops."""
    if base_graph is not None:
        pcm_dir = base_graph.set_dir / "PCM"
        disk_pcm_bytes = (
            sum(fp.stat().st_size for fp in pcm_dir.glob("*.PCM") if fp.is_file())
            if pcm_dir.is_dir()
            else 0
        )
        current_bytes = (
            disk_pcm_bytes
            if disk_pcm_bytes > 0
            else sum(len(p.raw_chunk_bytes) for p in base_graph.pcm_by_id.values())
        )
    else:
        current_bytes = 0

    # Track deleted sounds so CleanUnusedPcmOp reflects freed PCM accurately
    deleted_sounds: Set[Tuple[str, int]] = set()
    clean_requested = False
    import_style_ops: List[ImportStylesOp] = []
    import_perf_ops: List[ImportPerformancesOp] = []
    import_sound_ops: List[ImportSoundsOp] = []

    for op in pending_ops:
        if isinstance(op, DeleteSoundOp):
            deleted_sounds.add((op.bank_file.upper(), op.slot_index))
        elif isinstance(op, MoveSoundOp):
            key = (op.src_bank.upper(), op.src_slot)
            if key in deleted_sounds:
                deleted_sounds.discard(key)
        elif isinstance(op, CleanUnusedPcmOp):
            clean_requested = True
        elif isinstance(op, ImportStylesOp):
            import_style_ops.append(op)
        elif isinstance(op, ImportPerformancesOp):
            import_perf_ops.append(op)
        elif isinstance(op, ImportSoundsOp):
            import_sound_ops.append(op)

    # Determine unused PCM in base_graph
    has_imports = bool(import_style_ops or import_perf_ops or import_sound_ops)
    used_pcm_ids: Set[int] = set()
    if base_graph is not None:
        for key, snd in base_graph.sounds_by_key.items():
            if key in deleted_sounds:
                continue
            sdeps = base_graph.resolve_sound_dependencies(snd)
            for ps in sdeps.pcm_samples:
                used_pcm_ids.add(ps.sample_id)

        unused_bytes = sum(
            len(p.raw_chunk_bytes)
            for sid, p in base_graph.pcm_by_id.items()
            if sid not in used_pcm_ids
        )
        known_ids: Set[int] = set(used_pcm_ids) if clean_requested else set(base_graph.pcm_by_id.keys())
        known_fps: Set[bytes] = (
            {
                _audio_fingerprint(p)
                for sid, p in base_graph.pcm_by_id.items()
                if sid in known_ids
            }
            if has_imports
            else set()
        )
    else:
        unused_bytes = 0
        known_ids = set()
        known_fps = set()

    added_bytes = 0
    local_donor_cache: Dict[Path, SetDependencyGraph] = dict(donor_graphs or {})

    def _get_donor(dpath: Path) -> SetDependencyGraph:
        dg = local_donor_cache.get(dpath)
        if dg is None:
            dg = SetDependencyGraph(dpath)
            local_donor_cache[dpath] = dg
        return dg

    def _accumulate_perf_pcm(
        dg: SetDependencyGraph,
        perf: PerformanceInfo,
        include_sections: Optional[Set[str]] = None,
    ) -> None:
        nonlocal added_bytes
        pdeps = dg.resolve_performance_dependencies(perf, include_sections=include_sections)
        for pcm in pdeps.pcm_samples:
            if pcm.sample_id in known_ids:
                continue
            fp = _audio_fingerprint(pcm)
            if fp in known_fps:
                continue
            known_ids.add(pcm.sample_id)
            known_fps.add(fp)
            added_bytes += len(pcm.raw_chunk_bytes)

    for imp in import_style_ops:
        dg = _get_donor(Path(imp.donor_dir))
        styles_by_key = {(st.source_file.upper(), st.slot_index): st for st in dg.styles}
        for idx_s, (fname, slot) in enumerate(imp.style_refs):
            st = styles_by_key.get((fname.upper(), slot))
            if st is not None:
                mask = (
                    imp.style_sts_masks[idx_s]
                    if imp.style_sts_masks is not None and idx_s < len(imp.style_sts_masks)
                    else None
                )
                inc_secs = {"Accompany", *mask} if mask is not None else None
                _accumulate_perf_pcm(dg, st, include_sections=inc_secs)

    for imp_p in import_perf_ops:
        dg = _get_donor(Path(imp_p.donor_dir))
        perfs_by_key = {(p.source_file.upper(), p.slot_index): p for p in dg.performances}
        for fname, slot in imp_p.perf_refs:
            pf = perfs_by_key.get((fname.upper(), slot))
            if pf is not None:
                _accumulate_perf_pcm(dg, pf)

    for imp_s in import_sound_ops:
        dg = _get_donor(Path(imp_s.donor_dir))
        for bfile, slot in imp_s.sound_refs:
            snd = dg.sounds_by_key.get((bfile.upper(), slot))
            if snd is not None:
                sdeps = dg.resolve_sound_dependencies(snd)
                for pcm in sdeps.pcm_samples:
                    if pcm.sample_id in known_ids:
                        continue
                    fp = _audio_fingerprint(pcm)
                    if fp in known_fps:
                        continue
                    known_ids.add(pcm.sample_id)
                    known_fps.add(fp)
                    added_bytes += len(pcm.raw_chunk_bytes)

    removed_bytes = unused_bytes if clean_requested else 0
    delta_bytes = added_bytes - removed_bytes
    projected_bytes = max(0, current_bytes + delta_bytes)

    return RamEstimate(
        current_bytes=current_bytes,
        delta_bytes=delta_bytes,
        projected_bytes=projected_bytes,
        unused_bytes=unused_bytes,
    )


def _load_style_banks(style_dir: Path) -> Dict[str, Dict[int, Tuple[KorfBuildItem, KorfBuildItem]]]:
    banks: Dict[str, Dict[int, Tuple[KorfBuildItem, KorfBuildItem]]] = {}
    for fname in STYLE_BANK_IDS:
        p = style_dir / fname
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
        banks[fname] = slots_map
    return banks


def _write_style_banks(
    style_dir: Path, banks: Dict[str, Dict[int, Tuple[KorfBuildItem, KorfBuildItem]]]
) -> None:
    for fname, slot_map in banks.items():
        target = style_dir / fname
        if not slot_map:
            if target.exists():
                target.unlink()
            continue
        ordered: List[KorfBuildItem] = []
        for sl in sorted(slot_map):
            sty_it, sts_it = slot_map[sl]
            ordered.append(sty_it)
            ordered.append(sts_it)
        _write_bytes(target, build_korf_bytes(ordered))


def _load_sound_banks(sound_dir: Path) -> Dict[str, Dict[int, KorfBuildItem]]:
    banks: Dict[str, Dict[int, KorfBuildItem]] = {}
    for fname in _SOUND_BANK_META:
        items = _load_korf_items_map(sound_dir / fname)
        banks[fname] = {it.slot_index: it for it in items}
    return banks


def _write_sound_banks(sound_dir: Path, banks: Dict[str, Dict[int, KorfBuildItem]]) -> None:
    for fname, slot_map in banks.items():
        target = sound_dir / fname
        if not slot_map:
            if target.exists():
                target.unlink()
            continue
        ordered = [slot_map[k] for k in sorted(slot_map)]
        _write_bytes(target, build_korf_bytes(ordered))


def _load_perf_banks(perf_dir: Path) -> Dict[str, Dict[int, KorfBuildItem]]:
    banks: Dict[str, Dict[int, KorfBuildItem]] = {}
    for fname in PERF_BANK_IDS:
        items = _load_korf_items_map(perf_dir / fname)
        banks[fname] = {it.slot_index: it for it in items if it.resource_type == 0x01}
    return banks


def _write_perf_banks(perf_dir: Path, banks: Dict[str, Dict[int, KorfBuildItem]]) -> None:
    for fname, slot_map in banks.items():
        target = perf_dir / fname
        if not slot_map:
            if target.exists():
                target.unlink()
            continue
        ordered = [slot_map[k] for k in sorted(slot_map)]
        _write_bytes(target, build_korf_bytes(ordered))


def _remap_all_performances_in_dir(
    set_dir: Path, slot_remap: Dict[Tuple[str, int], ProgramChangeSeq]
) -> None:
    """Remap User Sound references in all STYLE/*.STY and PERFORM/*.PRF files."""
    if not slot_remap:
        return

    style_dir = set_dir / "STYLE"
    if style_dir.is_dir():
        for fp in sorted(style_dir.glob("*.STY")):
            kf = parse_korf_file(fp)
            new_items: List[KorfBuildItem] = []
            changed = False
            for e, c in zip(kf.toc_entries, kf.data_chunks):
                payload = c.payload
                if e.resource_type == 0x07:
                    raw = decompress_oc3x(payload) if (c.tag[3] & 0x20) else payload
                    patched = remap_performance_chunk(raw, c.tag, slot_remap)
                    if patched != raw:
                        payload = _compress_if_needed(patched, c.tag)
                        changed = True
                elif e.resource_type == 0x02:
                    raw = decompress_oc3x(payload) if (c.tag[3] & 0x20) else payload
                    patched = remap_sty_midi_chunk(raw, slot_remap)
                    if patched != raw:
                        payload = _compress_if_needed(patched, c.tag)
                        changed = True
                new_items.append(
                    KorfBuildItem(
                        name=e.name,
                        resource_type=e.resource_type,
                        bank_id=e.bank_id,
                        slot_index=e.slot_index,
                        extra_meta=e.extra_meta,
                        chunk_tag=c.tag,
                        payload=payload,
                        raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
                    )
                )
            if changed:
                _write_bytes(fp, build_korf_bytes(new_items))

    perf_dir = set_dir / "PERFORM"
    if perf_dir.is_dir():
        for fp in sorted(perf_dir.glob("*.PRF")):
            kf = parse_korf_file(fp)
            new_items = []
            changed = False
            for e, c in zip(kf.toc_entries, kf.data_chunks):
                raw = decompress_oc3x(c.payload) if (c.tag[3] & 0x20) else c.payload
                patched = remap_performance_chunk(raw, c.tag, slot_remap)
                payload = c.payload
                if patched != raw:
                    payload = _compress_if_needed(patched, c.tag)
                    changed = True
                new_items.append(
                    KorfBuildItem(
                        name=e.name,
                        resource_type=e.resource_type,
                        bank_id=e.bank_id,
                        slot_index=e.slot_index,
                        extra_meta=e.extra_meta,
                        chunk_tag=c.tag,
                        payload=payload,
                        raw_name_18=e.raw_entry[:18] if len(e.raw_entry) == 24 else b"",
                    )
                )
            if changed:
                _write_bytes(fp, build_korf_bytes(new_items))


def _apply_local_edits(set_dir: Path, ops: Sequence[EditOperation]) -> None:
    """Apply Rename, Delete, and Move operations to `set_dir` in-place."""
    style_ops = [o for o in ops if isinstance(o, (RenameStyleOp, DeleteStyleOp, MoveStyleOp))]
    sound_ops = [o for o in ops if isinstance(o, (RenameSoundOp, DeleteSoundOp, MoveSoundOp))]
    perf_ops = [o for o in ops if isinstance(o, (RenamePerfOp, DeletePerfOp, MovePerfOp))]
    pad_ops = [o for o in ops if isinstance(o, RenamePadOp)]

    if style_ops:
        style_dir = set_dir / "STYLE"
        banks = _load_style_banks(style_dir)
        for op in style_ops:
            if isinstance(op, RenameStyleOp):
                b = op.bank_file.upper()
                if b not in banks or op.slot_index not in banks[b]:
                    raise EditError(f"Style {b}[{op.slot_index}] not found for rename.")
                new_name = validate_korg_name(op.new_name)
                sty_it, sts_it = banks[b][op.slot_index]
                banks[b][op.slot_index] = (
                    replace(sty_it, name=new_name, raw_name_18=b""),
                    replace(sts_it, name=new_name, raw_name_18=b""),
                )
            elif isinstance(op, DeleteStyleOp):
                b = op.bank_file.upper()
                if b not in banks or op.slot_index not in banks[b]:
                    raise EditError(f"Style {b}[{op.slot_index}] not found for delete.")
                del banks[b][op.slot_index]
            elif isinstance(op, MoveStyleOp):
                sb, db = op.src_bank.upper(), op.dst_bank.upper()
                if sb not in banks or op.src_slot not in banks[sb]:
                    raise EditError(f"Source style {sb}[{op.src_slot}] not found.")
                if db not in STYLE_BANK_IDS or not (0 <= op.dst_slot < 40):
                    raise EditError(f"Invalid destination style slot {db}[{op.dst_slot}].")
                if op.dst_slot in banks[db]:
                    raise EditError(f"Destination style slot {db}[{op.dst_slot}] is occupied.")
                sty_it, sts_it = banks[sb].pop(op.src_slot)
                dst_bank_id = STYLE_BANK_IDS[db]
                banks[db][op.dst_slot] = (
                    replace(sty_it, bank_id=dst_bank_id, slot_index=op.dst_slot),
                    replace(sts_it, bank_id=dst_bank_id, slot_index=op.dst_slot),
                )
        _write_style_banks(style_dir, banks)

    if sound_ops:
        sound_dir = set_dir / "SOUND"
        sbanks = _load_sound_banks(sound_dir)
        # Track cumulative PCS remapping if a sound is moved
        pcs_remap: Dict[Tuple[str, int], ProgramChangeSeq] = {}
        # Also track original (bank, slot) -> current (bank, slot) for chained moves
        origin_of: Dict[Tuple[str, int], Tuple[str, int]] = {}

        for op in sound_ops:
            if isinstance(op, RenameSoundOp):
                b = op.bank_file.upper()
                if b not in sbanks or op.slot_index not in sbanks[b]:
                    raise EditError(f"Sound {b}[{op.slot_index}] not found for rename.")
                new_name = validate_korg_name(op.new_name)
                it = sbanks[b][op.slot_index]
                sbanks[b][op.slot_index] = replace(it, name=new_name, raw_name_18=b"")
            elif isinstance(op, DeleteSoundOp):
                b = op.bank_file.upper()
                if b not in sbanks or op.slot_index not in sbanks[b]:
                    raise EditError(f"Sound {b}[{op.slot_index}] not found for delete.")
                del sbanks[b][op.slot_index]
                orig_key = origin_of.pop((b, op.slot_index), None)
                if orig_key is not None:
                    pcs_remap.pop(orig_key, None)
            elif isinstance(op, MoveSoundOp):
                sb, db = op.src_bank.upper(), op.dst_bank.upper()
                if sb not in sbanks or op.src_slot not in sbanks[sb]:
                    raise EditError(f"Source sound {sb}[{op.src_slot}] not found.")
                if db not in _SOUND_BANK_META or not (0 <= op.dst_slot < 128):
                    raise EditError(f"Invalid destination sound slot {db}[{op.dst_slot}].")
                is_src_dk = sb == USER_DK_BANK[0]
                is_dst_dk = db == USER_DK_BANK[0]
                if is_src_dk != is_dst_dk:
                    raise EditError("Cannot move a Drum Kit into a Sound bank or vice versa.")
                if op.dst_slot in sbanks[db]:
                    raise EditError(f"Destination sound slot {db}[{op.dst_slot}] is occupied.")
                it = sbanks[sb].pop(op.src_slot)
                dst_bank_id, _, _ = _SOUND_BANK_META[db]
                sbanks[db][op.dst_slot] = replace(it, bank_id=dst_bank_id, slot_index=op.dst_slot)

                orig_key = origin_of.pop((sb, op.src_slot), (sb, op.src_slot))
                origin_of[(db, op.dst_slot)] = orig_key
                pcs_remap[orig_key] = sound_bank_pcs(db, op.dst_slot)

        _write_sound_banks(sound_dir, sbanks)
        if pcs_remap:
            _remap_all_performances_in_dir(set_dir, pcs_remap)

    if perf_ops:
        perf_dir = set_dir / "PERFORM"
        pbanks = _load_perf_banks(perf_dir)
        for op in perf_ops:
            if isinstance(op, RenamePerfOp):
                b = op.bank_file.upper()
                if b not in pbanks or op.slot_index not in pbanks[b]:
                    raise EditError(f"Performance {b}[{op.slot_index}] not found for rename.")
                new_name = validate_korg_name(op.new_name)
                it = pbanks[b][op.slot_index]
                pbanks[b][op.slot_index] = replace(it, name=new_name, raw_name_18=b"")
            elif isinstance(op, DeletePerfOp):
                b = op.bank_file.upper()
                if b not in pbanks or op.slot_index not in pbanks[b]:
                    raise EditError(f"Performance {b}[{op.slot_index}] not found for delete.")
                del pbanks[b][op.slot_index]
            elif isinstance(op, MovePerfOp):
                sb, db = op.src_bank.upper(), op.dst_bank.upper()
                if sb not in pbanks or op.src_slot not in pbanks[sb]:
                    raise EditError(f"Source performance {sb}[{op.src_slot}] not found.")
                if db not in PERF_BANK_IDS or not (0 <= op.dst_slot < 40):
                    raise EditError(f"Invalid destination performance slot {db}[{op.dst_slot}].")
                if op.dst_slot in pbanks[db]:
                    raise EditError(f"Destination performance slot {db}[{op.dst_slot}] is occupied.")
                it = pbanks[sb].pop(op.src_slot)
                dst_bank_id = PERF_BANK_IDS[db]
                pbanks[db][op.dst_slot] = replace(it, bank_id=dst_bank_id, slot_index=op.dst_slot)
        _write_perf_banks(perf_dir, pbanks)

    if pad_ops:
        pad_dir = set_dir / "PAD"
        pad_banks: Dict[str, Dict[int, KorfBuildItem]] = {}
        for fname in PAD_BANK_IDS:
            p = pad_dir / fname
            items = _load_korf_items_map(p) if p.is_file() else []
            pad_banks[fname] = {it.slot_index: it for it in items if it.resource_type == 0x09}
        for op in pad_ops:
            b = op.bank_file.upper()
            if b not in pad_banks or op.slot_index not in pad_banks[b]:
                raise EditError(f"Pad {b}[{op.slot_index}] not found for rename.")
            new_name = validate_korg_name(op.new_name)
            it = pad_banks[b][op.slot_index]
            pad_banks[b][op.slot_index] = replace(it, name=new_name, raw_name_18=b"")
        for fname, slot_map in pad_banks.items():
            p = pad_dir / fname
            if slot_map:
                _write_bytes(p, build_korf_bytes([slot_map[k] for k in sorted(slot_map)]))
            elif p.is_file():
                p.unlink()


def commit_edit_session(
    base_dir: Optional[Path | str],
    pending_ops: Sequence[EditOperation],
    out_dir: Path | str,
    max_pcm_bytes: int = PA600_MAX_PCM_BYTES,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> MergeReport:
    """Apply all `pending_ops` atomically, verify the output, and write to `out_dir`.

    If `base_dir` is None, creates a brand-new `.SET` from the staged import operations.
    If `out_dir` resolves to `base_dir`, a timestamped backup of `base_dir` is created
    before replacing it.
    """
    base_path = Path(base_dir).resolve() if base_dir is not None else None
    out_path = Path(out_dir).resolve()
    if base_path is not None and not base_path.is_dir():
        raise FileNotFoundError(f"Base .SET directory not found: {base_path}")

    uid = uuid.uuid4().hex[:8]
    work_a = out_path.parent / f".korg_stage_a_{uid}"
    work_b = out_path.parent / f".korg_stage_b_{uid}"

    try:
        import_types = (ImportStylesOp, ImportPerformancesOp, ImportSoundsOp, ImportPadsOp)
        local_ops = [
            op
            for op in pending_ops
            if not isinstance(op, (*import_types, CleanUnusedPcmOp))
        ]
        import_ops = [op for op in pending_ops if isinstance(op, import_types)]
        clean_requested = any(isinstance(op, CleanUnusedPcmOp) for op in pending_ops)

        agg_report = MergeReport(output_dir=out_path)
        current_dir: Optional[Path] = None

        # Consolidate import ops sharing the same resolved donor_dir (first-seen order)
        donor_batches: Dict[Path, Dict[str, list]] = {}
        for op in import_ops:
            dkey = Path(op.donor_dir).resolve()
            batch = donor_batches.get(dkey)
            if batch is None:
                batch = {
                    "style_refs": [],
                    "style_target_slots": [],
                    "style_sts_masks": [],
                    "style_tempos": [],
                    "perf_refs": [],
                    "perf_target_slots": [],
                    "sound_refs": [],
                    "pad_refs": [],
                    "pad_target_slots": [],
                    "pad_volumes": [],
                    "pad_volume_scales": [],
                }
                donor_batches[dkey] = batch
            if isinstance(op, ImportStylesOp):
                n = len(op.style_refs)
                batch["style_refs"].extend(op.style_refs)
                for i in range(n):
                    batch["style_target_slots"].append(
                        op.target_slots[i] if i < len(op.target_slots) else None
                    )
                    batch["style_sts_masks"].append(
                        op.style_sts_masks[i]
                        if (op.style_sts_masks is not None and i < len(op.style_sts_masks))
                        else None
                    )
                    batch["style_tempos"].append(
                        op.style_tempos[i]
                        if (op.style_tempos is not None and i < len(op.style_tempos))
                        else None
                    )
            elif isinstance(op, ImportPerformancesOp):
                n = len(op.perf_refs)
                batch["perf_refs"].extend(op.perf_refs)
                for i in range(n):
                    batch["perf_target_slots"].append(
                        op.target_slots[i] if i < len(op.target_slots) else None
                    )
            elif isinstance(op, ImportSoundsOp):
                batch["sound_refs"].extend(op.sound_refs)
            else:
                n = len(op.pad_refs)
                batch["pad_refs"].extend(op.pad_refs)
                for i in range(n):
                    batch["pad_target_slots"].append(
                        op.target_slots[i] if i < len(op.target_slots) else None
                    )
                    batch["pad_volumes"].append(
                        op.pad_volumes[i] if i < len(op.pad_volumes) else None
                    )
                    batch["pad_volume_scales"].append(
                        op.pad_volume_scales[i] if i < len(op.pad_volume_scales) else None
                    )

        def _batch_weight(batch: Dict[str, list]) -> int:
            total_refs = (
                len(batch["style_refs"])
                + len(batch["perf_refs"])
                + len(batch["sound_refs"])
                + len(batch["pad_refs"])
            )
            return max(1, total_refs + 2)

        grand_total = (
            sum(_batch_weight(b) for b in donor_batches.values())
            + (1 if clean_requested else 0)
            + 1
        )
        completed_units = 0
        last_reported = 0

        if base_path is not None:
            shutil.copytree(base_path, work_a)
            _make_writable_tree(work_a)
            current_dir = work_a
            if local_ops:
                _apply_local_edits(current_dir, local_ops)
        elif not donor_batches:
            raise EditError("Cannot save an empty new SET with no imported items.")

        for dkey, batch in donor_batches.items():
            next_dir = work_b if current_dir == work_a else work_a
            op_units = _batch_weight(batch)
            base_offset = completed_units

            def _sub_cb(
                cur: int, tot: int, msg: str, _off: int = base_offset, _units: int = op_units
            ) -> None:
                nonlocal last_reported
                if progress_cb is not None:
                    frac = max(0.0, min(1.0, cur / max(1, tot)))
                    scaled_cur = min(_off + int(round(_units * frac)), grand_total)
                    if scaled_cur < last_reported:
                        scaled_cur = last_reported
                    last_reported = scaled_cur
                    progress_cb(scaled_cur, grand_total, msg)

            sts_masks_arg = (
                batch["style_sts_masks"]
                if any(m is not None for m in batch["style_sts_masks"])
                else None
            )
            tempos_arg = (
                batch["style_tempos"]
                if any(t is not None for t in batch["style_tempos"])
                else None
            )
            rep = _merge_core(
                base_dir=current_dir,
                donor_dir=dkey,
                style_refs=batch["style_refs"],
                perf_refs=batch["perf_refs"],
                sound_refs=batch["sound_refs"],
                pad_refs=batch["pad_refs"],
                style_target_slots=batch["style_target_slots"],
                style_sts_masks=sts_masks_arg,
                style_tempos=tempos_arg,
                perf_target_slots=batch["perf_target_slots"],
                pad_target_slots=batch["pad_target_slots"],
                pad_volumes=batch["pad_volumes"],
                pad_volume_scales=batch["pad_volume_scales"],
                out_dir=next_dir,
                max_pcm_bytes=max_pcm_bytes,
                progress_cb=_sub_cb if progress_cb is not None else None,
            )
            completed_units += op_units
            last_reported = max(last_reported, min(completed_units, grand_total))
            agg_report.styles_copied += rep.styles_copied
            agg_report.performances_copied += rep.performances_copied
            agg_report.pads_copied += rep.pads_copied
            agg_report.sounds_added += rep.sounds_added
            agg_report.drumkits_added += rep.drumkits_added
            agg_report.multisamples_added += rep.multisamples_added
            agg_report.multisamples_deduplicated += rep.multisamples_deduplicated
            agg_report.drum_samples_added += rep.drum_samples_added
            agg_report.drum_samples_deduplicated += rep.drum_samples_deduplicated
            agg_report.pcm_samples_added += rep.pcm_samples_added
            agg_report.pcm_samples_deduplicated += rep.pcm_samples_deduplicated
            agg_report.warnings.extend(rep.warnings)
            agg_report.final_pcm_count = rep.final_pcm_count
            agg_report.final_pcm_bytes = rep.final_pcm_bytes
            current_dir = next_dir

        assert current_dir is not None
        if base_path is None and local_ops:
            _apply_local_edits(current_dir, local_ops)

        if clean_requested:
            if progress_cb is not None:
                last_reported = max(last_reported, min(completed_units, grand_total))
                progress_cb(last_reported, grand_total, "Cleaning unused PCM...")
            next_dir = work_b if current_dir == work_a else work_a
            rep = clean_unused_pcm(
                src_set=current_dir,
                out_set=next_dir,
                max_pcm_bytes=max_pcm_bytes,
            )
            agg_report.pcm_samples_removed += rep.pcm_samples_removed
            agg_report.final_pcm_count = rep.final_pcm_count
            agg_report.final_pcm_bytes = rep.final_pcm_bytes
            current_dir = next_dir
            completed_units += 1
            last_reported = max(last_reported, min(completed_units, grand_total))

        # Verify structural integrity of staged .SET before committing
        if progress_cb is not None:
            last_reported = max(last_reported, min(completed_units, grand_total))
            progress_cb(last_reported, grand_total, "Validation: verifying output .SET...")
        verified_g = SetDependencyGraph(current_dir)
        if agg_report.final_pcm_count == 0 and verified_g.pcm_by_id:
            agg_report.final_pcm_count = len(verified_g.pcm_by_id)
            pcm_dir = current_dir / "PCM"
            agg_report.final_pcm_bytes = (
                sum(fp.stat().st_size for fp in pcm_dir.glob("*.PCM") if fp.is_file())
                if pcm_dir.is_dir()
                else 0
            )

        # Create backup if overwriting base_dir in-place
        if out_path == base_path:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            backup_path = base_path.parent / f"{base_path.name}.backup_{stamp}"
            shutil.copytree(base_path, backup_path)
            _make_writable_tree(backup_path)

        old_backup_tmp: Optional[Path] = None
        if out_path.exists():
            _make_writable_tree(out_path)
            old_backup_tmp = out_path.parent / f".korg_old_{uid}"
            out_path.rename(old_backup_tmp)
        try:
            shutil.move(str(current_dir), str(out_path))
        except Exception:
            if old_backup_tmp is not None and old_backup_tmp.exists() and not out_path.exists():
                try:
                    old_backup_tmp.rename(out_path)
                except OSError:
                    pass
            raise
        if old_backup_tmp is not None:
            _safe_rmtree(old_backup_tmp)
        if progress_cb is not None:
            progress_cb(grand_total, grand_total, "Build complete.")
        return agg_report
    finally:
        _safe_rmtree(work_a)
        _safe_rmtree(work_b)
