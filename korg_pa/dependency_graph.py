"""End-to-end dependency graph for Korg Pa600 .SET files.

Traces the complete resource chain:
  Style / Performance
    -> User Sounds (USER01/02.PCG) & User Drum Kits (USERDK.PCG)
      -> MultiSampleEntry / DrumSampleEntry (MULTISMP/RAM.KMP)
        -> SampleEntry (MULTISMP/RAM.KMP)
          -> PCM audio chunks (PCM/RAM01..99.PCM) & exact RAM byte size
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import sys
from typing import Callable, Dict, List, Optional, Set, Tuple

from .kmp import DrumSampleEntry, MultiSampleEntry, MultiSamplesData, SampleEntry, parse_kmp_file
from .korf import parse_korf_file
from .pcg import SoundEntry, parse_pcg_file
from .pcm import PcmSample, parse_pcm_file
from .performance import PerformanceInfo, parse_prf_file, parse_sty_performances


@dataclass(frozen=True)
class PadInfo:
    name: str
    source_file: str
    bank_id: int
    slot_index: int
    chunk_tag: bytes


@dataclass
class SoundDependencies:
    sound: SoundEntry
    multisamples: List[MultiSampleEntry] = field(default_factory=list)
    drum_samples: List[DrumSampleEntry] = field(default_factory=list)
    kmp_samples: List[SampleEntry] = field(default_factory=list)
    pcm_samples: List[PcmSample] = field(default_factory=list)
    missing_refs: List[str] = field(default_factory=list)

    @property
    def total_pcm_bytes(self) -> int:
        return sum(len(p.audio_s16be) + len(p.raw_header) for p in self.pcm_samples)


@dataclass
class PerformanceDependencies:
    performance: PerformanceInfo
    user_sounds: List[SoundEntry] = field(default_factory=list)
    user_drumkits: List[SoundEntry] = field(default_factory=list)
    multisamples: List[MultiSampleEntry] = field(default_factory=list)
    drum_samples: List[DrumSampleEntry] = field(default_factory=list)
    kmp_samples: List[SampleEntry] = field(default_factory=list)
    pcm_samples: List[PcmSample] = field(default_factory=list)
    missing_refs: List[str] = field(default_factory=list)

    @property
    def total_pcm_bytes(self) -> int:
        return sum(len(p.audio_s16be) + len(p.raw_header) for p in self.pcm_samples)


class SetDependencyGraph:
    """Loaded, indexed read-only dependency graph for a Korg Pa600 .SET folder."""

    def __init__(
        self,
        set_dir: Path | str,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> None:
        def _emit(pct: int, msg: str) -> None:
            if progress_cb is not None:
                progress_cb(pct, 100, msg)

        self.set_dir = Path(set_dir)
        _emit(2, "קורא RAM.KMP...")
        kmp_path = self.set_dir / "MULTISMP" / "RAM.KMP"
        if kmp_path.is_file():
            self.kmp: MultiSamplesData = parse_kmp_file(kmp_path)
        else:
            self.kmp = MultiSamplesData(
                version=3, samples=[], drum_samples=[], keyboard_zones=[], multisamples=[]
            )
        self._sound_deps_cache: Dict[Tuple[str, int], SoundDependencies] = {}

        self.pcm_by_id: Dict[int, PcmSample] = {}
        pcm_files = sorted((self.set_dir / "PCM").glob("*.PCM"))
        for idx, fp in enumerate(pcm_files, start=1):
            _emit(5 + int(30 * idx / max(1, len(pcm_files))), f"קורא PCM ({idx}/{len(pcm_files)})...")
            for sample in parse_pcm_file(fp):
                self.pcm_by_id[sample.sample_id] = sample

        self.ms_by_id: Dict[int, Tuple[int, MultiSampleEntry]] = {
            m.multisample_id: (i, m) for i, m in enumerate(self.kmp.multisamples)
        }
        self.ds_by_id: Dict[int, Tuple[int, DrumSampleEntry]] = {
            d.drum_sample_id: (i, d) for i, d in enumerate(self.kmp.drum_samples)
        }

        # (bank_file_upper, slot_index) -> SoundEntry
        self.sounds_by_key: Dict[Tuple[str, int], SoundEntry] = {}
        pcg_files = sorted((self.set_dir / "SOUND").glob("*.PCG"))
        for idx, fp in enumerate(pcg_files, start=1):
            _emit(35 + int(10 * idx / max(1, len(pcg_files))), f"קורא סאונדים ({idx}/{len(pcg_files)})...")
            for snd in parse_pcg_file(fp):
                self.sounds_by_key[(fp.name.upper(), snd.slot_index)] = snd

        self.performances: List[PerformanceInfo] = []
        prf_files = sorted((self.set_dir / "PERFORM").glob("*.PRF"))
        for idx, fp in enumerate(prf_files, start=1):
            _emit(45 + int(15 * idx / max(1, len(prf_files))), f"קורא Performances ({idx}/{len(prf_files)})...")
            self.performances.extend(parse_prf_file(fp))

        self.styles: List[PerformanceInfo] = []
        if (self.set_dir / "STYLE").is_dir():
            sty_files = sorted((self.set_dir / "STYLE").glob("*.STY"))
            for idx, fp in enumerate(sty_files, start=1):
                _emit(60 + int(30 * idx / max(1, len(sty_files))), f"קורא מקצבים ({idx}/{len(sty_files)})...")
                self.styles.extend(parse_sty_performances(fp))

        _emit(92, "קורא פאדים ו-SongBook...")
        self.pads: List[PadInfo] = []
        if (self.set_dir / "PAD").is_dir():
            for fp in sorted((self.set_dir / "PAD").glob("*.PAD")):
                kf = parse_korf_file(fp)
                for e, c in zip(kf.toc_entries, kf.data_chunks):
                    if e.resource_type == 0x09:
                        self.pads.append(
                            PadInfo(
                                name=e.name,
                                source_file=fp.name,
                                bank_id=e.bank_id,
                                slot_index=e.slot_index,
                                chunk_tag=c.tag,
                            )
                        )

        self.songbook_entries: List[str] = []
        if (self.set_dir / "SONGBOOK").is_dir():
            for fp in sorted((self.set_dir / "SONGBOOK").rglob("*.SBD")):
                if not fp.is_file():
                    continue
                kf = parse_korf_file(fp)
                self.songbook_entries.extend(
                    e.name for e in kf.toc_entries if e.resource_type == 0x0B
                )
        _emit(100, "הושלם פענוח המבנה")

        self.global_files: List[str] = []
        if (self.set_dir / "GLOBAL").is_dir():
            self.global_files = sorted(
                fp.name for fp in (self.set_dir / "GLOBAL").iterdir() if fp.is_file()
            )

    def resolve_sound_dependencies(self, sound: SoundEntry) -> SoundDependencies:
        cache_key = (sound.bank_file.upper(), sound.slot_index)
        cached = self._sound_deps_cache.get(cache_key)
        if cached is not None:
            return cached
        deps = SoundDependencies(sound=sound)
        seen_ms: Set[int] = set()
        seen_ds: Set[int] = set()
        seen_kmp_idx: Set[int] = set()
        seen_pcm_ids: Set[int] = set()

        def _add_kmp_sample(s_idx: int) -> None:
            if s_idx < 0 or s_idx >= len(self.kmp.samples):
                deps.missing_refs.append(f"SampleEntry[{s_idx}]")
                return
            if s_idx in seen_kmp_idx:
                return
            seen_kmp_idx.add(s_idx)
            se = self.kmp.samples[s_idx]
            deps.kmp_samples.append(se)
            pcm = self.pcm_by_id.get(se.sample_id)
            if pcm is not None:
                if se.sample_id not in seen_pcm_ids:
                    seen_pcm_ids.add(se.sample_id)
                    deps.pcm_samples.append(pcm)
            else:
                deps.missing_refs.append(f"PCM(id=0x{se.sample_id:X}, name={se.name.strip()!r})")

        if sound.is_drum_kit:
            for ds_id, ds_num in sound.ram_drum_sample_refs():
                entry_pair = self.ds_by_id.get(ds_id) if ds_id else None
                if entry_pair is None and 0 <= ds_num < len(self.kmp.drum_samples):
                    entry_pair = (ds_num, self.kmp.drum_samples[ds_num])
                if entry_pair is None:
                    deps.missing_refs.append(f"DrumSample(id=0x{ds_id:X}, num={ds_num})")
                    continue
                idx, ds = entry_pair
                if idx in seen_ds:
                    continue
                seen_ds.add(idx)
                deps.drum_samples.append(ds)
                if ds.sample_index_left >= 0:
                    _add_kmp_sample(ds.sample_index_left)
                if ds.sample_index_right >= 0:
                    _add_kmp_sample(ds.sample_index_right)
        else:
            for ms_id, ms_num in sound.ram_multisample_refs():
                entry_pair = self.ms_by_id.get(ms_id) if ms_id else None
                if entry_pair is None and 0 <= ms_num < len(self.kmp.multisamples):
                    entry_pair = (ms_num, self.kmp.multisamples[ms_num])
                if entry_pair is None:
                    deps.missing_refs.append(f"MultiSample(id=0x{ms_id:X}, num={ms_num})")
                    continue
                idx, ms = entry_pair
                if idx in seen_ms:
                    continue
                seen_ms.add(idx)
                deps.multisamples.append(ms)
                for s_idx in self.kmp.sample_indices_for_multisample(idx):
                    _add_kmp_sample(s_idx)

        self._sound_deps_cache[cache_key] = deps
        return deps

    def resolve_performance_dependencies(
        self,
        perf: PerformanceInfo,
        include_sections: Optional[Set[str]] = None,
    ) -> PerformanceDependencies:
        deps = PerformanceDependencies(performance=perf)
        seen_sound_keys: Set[Tuple[str, int]] = set()
        seen_ms_objs: Set[int] = set()
        seen_ds_objs: Set[int] = set()
        seen_kmp_objs: Set[int] = set()
        seen_pcm_ids: Set[int] = set()

        for track in perf.user_sound_refs():
            if include_sections is not None and track.section not in include_sections:
                continue
            bank_file = track.pcs.user_bank_file
            if not bank_file:
                continue
            key = (bank_file.upper(), track.pcs.pc)
            if key in seen_sound_keys:
                continue
            seen_sound_keys.add(key)

            snd = self.sounds_by_key.get(key)
            if snd is None:
                deps.missing_refs.append(
                    f"{track.section}.{track.track_name} -> {bank_file}[{track.pcs.pc}]"
                )
                continue

            if snd.is_drum_kit:
                deps.user_drumkits.append(snd)
            else:
                deps.user_sounds.append(snd)

            sdeps = self.resolve_sound_dependencies(snd)
            deps.missing_refs.extend(sdeps.missing_refs)
            for ms in sdeps.multisamples:
                if id(ms) not in seen_ms_objs:
                    seen_ms_objs.add(id(ms))
                    deps.multisamples.append(ms)
            for ds in sdeps.drum_samples:
                if id(ds) not in seen_ds_objs:
                    seen_ds_objs.add(id(ds))
                    deps.drum_samples.append(ds)
            for ks in sdeps.kmp_samples:
                if id(ks) not in seen_kmp_objs:
                    seen_kmp_objs.add(id(ks))
                    deps.kmp_samples.append(ks)
            for ps in sdeps.pcm_samples:
                if ps.sample_id not in seen_pcm_ids:
                    seen_pcm_ids.add(ps.sample_id)
                    deps.pcm_samples.append(ps)

        return deps

    def find_unused_pcm_samples(self) -> List[PcmSample]:
        """Return PCM samples not referenced by any User Sound or User Drum Kit."""
        used_pcm_ids: Set[int] = set()
        for snd in self.sounds_by_key.values():
            sdeps = self.resolve_sound_dependencies(snd)
            for ps in sdeps.pcm_samples:
                used_pcm_ids.add(ps.sample_id)
        return [p for sid, p in self.pcm_by_id.items() if sid not in used_pcm_ids]


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        print("Usage: python -m korg_pa.dependency_graph <path-to-.SET>")
        return 1
    g = SetDependencyGraph(argv[1])
    unused_pcm = g.find_unused_pcm_samples()
    unused_mb = sum(len(p.audio_s16be) + len(p.raw_header) for p in unused_pcm) / (1024 * 1024)
    print(f"=== Dependency Graph: {g.set_dir.name} ===")
    print(f"Styles: {len(g.styles)}, Performances: {len(g.performances)}, Sounds/DKs: {len(g.sounds_by_key)}")
    print(f"Unused PCM samples (not referenced by any Sound/DK): {len(unused_pcm)} ({unused_mb:.2f} MiB)")

    # Print 3 representative Styles: ROM-only, User Sound, and User Drum Kit + User PCM
    rom_only: Optional[PerformanceDependencies] = None
    user_sound_only: Optional[PerformanceDependencies] = None
    user_dk_pcm: Optional[PerformanceDependencies] = None
    for st in g.styles:
        d = g.resolve_performance_dependencies(st)
        if rom_only is None and not d.user_sounds and not d.user_drumkits:
            rom_only = d
        elif user_sound_only is None and d.user_sounds and not d.user_drumkits and d.pcm_samples:
            user_sound_only = d
        elif user_dk_pcm is None and d.user_drumkits and d.pcm_samples:
            user_dk_pcm = d
        if rom_only and user_sound_only and user_dk_pcm:
            break

    for label, d in [("ROM-only", rom_only), ("User Sound + PCM", user_sound_only), ("User DrumKit + PCM", user_dk_pcm)]:
        if d is None:
            continue
        p = d.performance
        mb = d.total_pcm_bytes / (1024 * 1024)
        print(
            f"\n[{label}] {p.source_file}[{p.slot_index}:{p.name}] ({p.format_name})\n"
            f"  User Sounds ({len(d.user_sounds)}): {[s.name for s in d.user_sounds]}\n"
            f"  User DrumKits ({len(d.user_drumkits)}): {[s.name for s in d.user_drumkits]}\n"
            f"  MultiSamples: {len(d.multisamples)}, DrumSamples: {len(d.drum_samples)}, "
            f"PCM Samples: {len(d.pcm_samples)} ({mb:.2f} MiB)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
