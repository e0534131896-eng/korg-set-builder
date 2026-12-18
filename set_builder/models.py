"""Data models and .SET dependency precomputation for the Set Builder MVP."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import sys
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from korg_pa.dependency_graph import SetDependencyGraph
from korg_pa.korf import parse_korf_file
from korg_pa.oc31 import decompress_oc3x
from korg_pa.performance import PerformanceInfo, parse_sty_midi_tracks

DEFAULT_SETS_ROOT: Path = (
    Path(sys.executable).resolve().parent / "sets"
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent / "sets"
)

STYLE_BANKS: List[Tuple[str, str]] = [
    *[(f"FAVORITE{i:02d}.STY", f"Fav {i}") for i in range(1, 13)],
    *[(f"USER{i:02d}.STY", f"User {i}") for i in range(1, 4)],
]
STYLE_FILE_TO_LABEL = {f.upper(): lbl for f, lbl in STYLE_BANKS}
STYLE_LABEL_TO_FILE = {lbl: f.upper() for f, lbl in STYLE_BANKS}

PERF_BANKS: List[Tuple[str, str]] = [(f"BANK{i:02d}.PRF", f"Perf {i}") for i in range(1, 9)]
PERF_FILE_TO_LABEL = {f.upper(): lbl for f, lbl in PERF_BANKS}
PERF_LABEL_TO_FILE = {lbl: f.upper() for f, lbl in PERF_BANKS}

PAD_BANKS: List[Tuple[str, str]] = [(f"USER{i:02d}.PAD", f"Pad {i}") for i in range(1, 11)]
PAD_FILE_TO_LABEL = {f.upper(): lbl for f, lbl in PAD_BANKS}
PAD_LABEL_TO_FILE = {lbl: f.upper() for f, lbl in PAD_BANKS}

STS_SECTIONS = ("STS1", "STS2", "STS3", "STS4")


def slot_to_page_pos(slot_idx: int) -> Tuple[str, int]:
    return f"P{(slot_idx // 8) + 1}", (slot_idx % 8) + 1


def page_pos_to_slot(page_str: str, pos_num: int) -> int:
    return (int(page_str[1:]) - 1) * 8 + (pos_num - 1)


@dataclass
class SectionDeps:
    pcm_hashes: Dict[bytes, int] = field(default_factory=dict)
    sound_keys: Set[Tuple[str, int, int]] = field(default_factory=set)
    dk_keys: Set[Tuple[str, int, int]] = field(default_factory=set)
    sound_names: List[str] = field(default_factory=list)
    sound_sizes: Dict[str, int] = field(default_factory=dict)


@dataclass
class BuilderItem:
    kind: str  # "style", "perf", or "pad"
    set_name: str
    set_dir: Path
    bank_file: str
    bank_label: str
    slot_index: int
    page_label: str
    pos_num: int
    name: str
    raw_bytes: int
    pcm_hashes: Dict[bytes, int]
    sound_keys: Set[Tuple[str, int, int]]
    dk_keys: Set[Tuple[str, int, int]]
    section_deps: Dict[str, SectionDeps] = field(default_factory=dict)
    format_name: str = ""
    sts_names: Dict[str, str] = field(default_factory=dict)
    tempo: Optional[int] = None

    def deps_for_sts(
        self,
        enabled_sts: Sequence[str],
        sts_override_deps: Optional[Dict[str, SectionDeps]] = None,
    ) -> Tuple[Dict[bytes, int], Set[Tuple[str, int, int]], Set[Tuple[str, int, int]]]:
        if not self.section_deps and not sts_override_deps:
            return self.pcm_hashes, self.sound_keys, self.dk_keys
        pcm: Dict[bytes, int] = {}
        snd: Set[Tuple[str, int, int]] = set()
        dk: Set[Tuple[str, int, int]] = set()
        acc = self.section_deps.get("Accompany")
        if acc:
            pcm.update(acc.pcm_hashes)
            snd.update(acc.sound_keys)
            dk.update(acc.dk_keys)
        for sec in enabled_sts:
            sd = (sts_override_deps.get(sec) if sts_override_deps else None) or self.section_deps.get(sec)
            if sd:
                pcm.update(sd.pcm_hashes)
                snd.update(sd.sound_keys)
                dk.update(sd.dk_keys)
        return pcm, snd, dk


@dataclass
class SelectedEntry:
    item: BuilderItem
    dst_bank: str
    dst_slot: int
    sts_mask: Tuple[str, ...] = STS_SECTIONS
    custom_name: Optional[str] = None
    sts_overrides: Dict[str, Tuple[str, str, int]] = field(default_factory=dict)
    tempo_override: Optional[int] = None
    pad_volume_pct: int = 100

    def effective_name(self) -> str:
        return self.custom_name if self.custom_name else self.item.name

    def deps(
        self,
        perf_lookup: Optional[Dict[Tuple[str, str, int], BuilderItem]] = None,
    ) -> Tuple[Dict[bytes, int], Set[Tuple[str, int, int]], Set[Tuple[str, int, int]]]:
        if self.item.kind == "style":
            ov_deps: Optional[Dict[str, SectionDeps]] = None
            if self.sts_overrides and perf_lookup is not None:
                ov_deps = {}
                for sec, p_ref in self.sts_overrides.items():
                    p_item = perf_lookup.get(p_ref)
                    if p_item is not None and "Keyboard" in p_item.section_deps:
                        ov_deps[sec] = p_item.section_deps["Keyboard"]
            return self.item.deps_for_sts(self.sts_mask, sts_override_deps=ov_deps)
        return self.item.pcm_hashes, self.item.sound_keys, self.item.dk_keys


def _resolve_perf_sections(
    dg: SetDependencyGraph,
    sn: str,
    perf: PerformanceInfo,
    sound_pcm_cache: Dict[Tuple[str, int], Dict[bytes, int]],
    pcm_hash_cache: Dict[Tuple[str, int], Tuple[bytes, int]],
) -> Tuple[Dict[str, SectionDeps], Dict[bytes, int], Set[Tuple[str, int, int]], Set[Tuple[str, int, int]]]:
    section_deps: Dict[str, SectionDeps] = {}
    all_pcm: Dict[bytes, int] = {}
    all_snd: Set[Tuple[str, int, int]] = set()
    all_dk: Set[Tuple[str, int, int]] = set()

    for trk in perf.user_sound_refs():
        bf = trk.pcs.user_bank_file
        if not bf:
            continue
        snd_key = (bf.upper(), trk.pcs.pc)
        snd = dg.sounds_by_key.get(snd_key)
        if snd is None:
            continue
        sd = section_deps.setdefault(trk.section, SectionDeps())
        if snd.name not in sd.sound_names:
            sd.sound_names.append(snd.name)
        if snd.is_drum_kit:
            sd.dk_keys.add((sn, snd.bank_id, snd.slot_index))
            all_dk.add((sn, snd.bank_id, snd.slot_index))
        else:
            sd.sound_keys.add((sn, snd.bank_id, snd.slot_index))
            all_snd.add((sn, snd.bank_id, snd.slot_index))
        cached_pcm = sound_pcm_cache.get(snd_key)
        if cached_pcm is None:
            cached_pcm = {}
            for p in dg.resolve_sound_dependencies(snd).pcm_samples:
                pkey = (p.source_file, p.slot_index)
                entry = pcm_hash_cache.get(pkey)
                if entry is None:
                    entry = (hashlib.sha256(p.audio_s16be).digest(), len(p.audio_s16be) + len(p.raw_header))
                    pcm_hash_cache[pkey] = entry
                h, sz = entry
                cached_pcm[h] = sz
            sound_pcm_cache[snd_key] = cached_pcm
        sd.sound_sizes[snd.name] = sum(cached_pcm.values())
        sd.pcm_hashes.update(cached_pcm)
        all_pcm.update(cached_pcm)

    return section_deps, all_pcm, all_snd, all_dk


def load_set_items(
    set_dir: Path,
    set_name: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> Tuple[List[BuilderItem], List[BuilderItem], List[BuilderItem]]:
    """Load all Styles, Performances, and Pads from a .SET folder."""
    sn = set_name or set_dir.stem

    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, 100, msg)

    def _dg_progress(cur: int, total: int, msg: str) -> None:
        pct = int(65 * cur / max(1, total))
        _emit(pct, f"{sn}: {msg}")

    dg = SetDependencyGraph(set_dir, progress_cb=_dg_progress)
    sound_pcm_cache: Dict[Tuple[str, int], Dict[bytes, int]] = {}
    pcm_hash_cache: Dict[Tuple[str, int], Tuple[bytes, int]] = {}

    styles: List[BuilderItem] = []
    n_styles = len(dg.styles)
    for idx, st in enumerate(dg.styles, start=1):
        if idx == 1 or idx == n_styles or idx % 15 == 0:
            _emit(65 + int(20 * idx / max(1, n_styles)), f"{sn}: מנתח מקצבים ({idx}/{n_styles})...")
        sec_deps, pcm_hashes, snd_keys, dk_keys = _resolve_perf_sections(
            dg, sn, st, sound_pcm_cache, pcm_hash_cache
        )
        bf = st.source_file.upper()
        page_lbl, pos_num = slot_to_page_pos(st.slot_index)
        styles.append(
            BuilderItem(
                kind="style",
                set_name=sn,
                set_dir=set_dir,
                bank_file=bf,
                bank_label=STYLE_FILE_TO_LABEL.get(bf, bf),
                slot_index=st.slot_index,
                page_label=page_lbl,
                pos_num=pos_num,
                name=st.name,
                raw_bytes=sum(pcm_hashes.values()),
                pcm_hashes=pcm_hashes,
                sound_keys=snd_keys,
                dk_keys=dk_keys,
                section_deps=sec_deps,
                format_name=st.format_name,
                sts_names=dict(st.sts_names),
                tempo=getattr(st, "tempo", None),
            )
        )

    perfs: List[BuilderItem] = []
    n_perfs = len(dg.performances)
    for idx, pf in enumerate(dg.performances, start=1):
        if idx == 1 or idx == n_perfs or idx % 15 == 0:
            _emit(85 + int(10 * idx / max(1, n_perfs)), f"{sn}: מנתח Performances ({idx}/{n_perfs})...")
        pf_sec_deps, pcm_hashes, snd_keys, dk_keys = _resolve_perf_sections(
            dg, sn, pf, sound_pcm_cache, pcm_hash_cache
        )
        bf = pf.source_file.upper()
        page_lbl, pos_num = slot_to_page_pos(pf.slot_index)
        perfs.append(
            BuilderItem(
                kind="perf",
                set_name=sn,
                set_dir=set_dir,
                bank_file=bf,
                bank_label=PERF_FILE_TO_LABEL.get(bf, bf),
                slot_index=pf.slot_index,
                page_label=page_lbl,
                pos_num=pos_num,
                name=pf.name,
                raw_bytes=sum(pcm_hashes.values()),
                pcm_hashes=pcm_hashes,
                sound_keys=snd_keys,
                dk_keys=dk_keys,
                section_deps=pf_sec_deps,
                format_name=pf.format_name,
            )
        )

    pads: List[BuilderItem] = []
    pad_dir = set_dir / "PAD"
    if pad_dir.is_dir():
        pad_files = sorted(pad_dir.glob("*.PAD"))
        for f_idx, fp in enumerate(pad_files, start=1):
            _emit(95 + int(5 * f_idx / max(1, len(pad_files))), f"{sn}: מנתח פאדים ({f_idx}/{len(pad_files)})...")
            kf = parse_korf_file(fp)
            bf = fp.name.upper()
            for e, c in zip(kf.toc_entries, kf.data_chunks):
                if e.resource_type != 0x09:
                    continue
                raw = decompress_oc3x(c.payload) if c.is_compressed else c.payload
                pcm_hashes: Dict[bytes, int] = {}
                snd_keys: Set[Tuple[str, int, int]] = set()
                dk_keys: Set[Tuple[str, int, int]] = set()
                for tr in parse_sty_midi_tracks(raw):
                    ub = tr.pcs.user_bank_file
                    if not ub:
                        continue
                    snd_key = (ub.upper(), tr.pcs.pc)
                    snd = dg.sounds_by_key.get(snd_key)
                    if snd is None:
                        continue
                    if snd.is_drum_kit:
                        dk_keys.add((sn, snd.bank_id, snd.slot_index))
                    else:
                        snd_keys.add((sn, snd.bank_id, snd.slot_index))
                    cached_pcm = sound_pcm_cache.get(snd_key)
                    if cached_pcm is None:
                        cached_pcm = {}
                        for p in dg.resolve_sound_dependencies(snd).pcm_samples:
                            pkey = (p.source_file, p.slot_index)
                            entry = pcm_hash_cache.get(pkey)
                            if entry is None:
                                entry = (
                                    hashlib.sha256(p.audio_s16be).digest(),
                                    len(p.audio_s16be) + len(p.raw_header),
                                )
                                pcm_hash_cache[pkey] = entry
                            h, sz = entry
                            cached_pcm[h] = sz
                        sound_pcm_cache[snd_key] = cached_pcm
                    pcm_hashes.update(cached_pcm)
                page_lbl, pos_num = slot_to_page_pos(e.slot_index)
                pads.append(
                    BuilderItem(
                        kind="pad",
                        set_name=sn,
                        set_dir=set_dir,
                        bank_file=bf,
                        bank_label=PAD_FILE_TO_LABEL.get(bf, bf),
                        slot_index=e.slot_index,
                        page_label=page_lbl,
                        pos_num=pos_num,
                        name=e.name,
                        raw_bytes=sum(pcm_hashes.values()),
                        pcm_hashes=pcm_hashes,
                        sound_keys=snd_keys,
                        dk_keys=dk_keys,
                    )
                )

    _emit(100, f"{sn}: הטעינה הושלמה")
    return styles, perfs, pads
