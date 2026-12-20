"""Pre-export validation engine for Korg Pa600 .SET folders."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
from typing import Dict, List, Literal, Optional, Sequence, Set, Tuple
import zipfile

from .dependency_graph import SetDependencyGraph
from .editor import EditOperation, RamEstimate, estimate_session_ram
from .korf import parse_korf_file
from .merger import MergeReport
from .oc31 import decompress_oc3x
from .pcm import PA600_MAX_PCM_BYTES
from .performance import parse_sty_midi_tracks
from .set_loader import inspect_set

Severity = Literal["error", "warning", "info"]


@dataclass(frozen=True)
class ValidationIssue:
    severity: Severity
    category: str
    item_name: str
    source_file: str
    message: str
    suggestion: str = ""


@dataclass
class ValidationReport:
    set_dir: Path
    issues: List[ValidationIssue] = field(default_factory=list)
    pcm_bytes: int = 0
    unused_pcm_count: int = 0
    unused_pcm_bytes: int = 0

    @property
    def errors(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def validate_set_session(
    graph: SetDependencyGraph,
    pending_ops: Sequence[EditOperation] = (),
    donor_graphs: Optional[Dict[Path, SetDependencyGraph]] = None,
) -> ValidationReport:
    """Run structural, reference, duplicate, and 96 MiB RAM checks before export."""
    rep = ValidationReport(set_dir=graph.set_dir)

    # 1. Directory layout checks
    for required in ("STYLE", "SOUND", "MULTISMP", "PCM"):
        if not (graph.set_dir / required).is_dir():
            rep.issues.append(
                ValidationIssue(
                    severity="warning",
                    category="Directory",
                    item_name=required,
                    source_file=str(graph.set_dir.name),
                    message=f"Expected subfolder '{required}/' is missing.",
                    suggestion="Ensure this is a complete Pa600 .SET directory.",
                )
            )

    # 2. RAM limit check (accounting for pending ops)
    est: RamEstimate = estimate_session_ram(graph, pending_ops, donor_graphs=donor_graphs)
    rep.pcm_bytes = est.projected_bytes
    unused = graph.find_unused_pcm_samples()
    rep.unused_pcm_count = len(unused)
    rep.unused_pcm_bytes = est.unused_bytes

    if est.exceeds_limit:
        rep.issues.append(
            ValidationIssue(
                severity="error",
                category="PCM RAM",
                item_name="User PCM",
                source_file="PCM/*.PCM",
                message=(
                    f"Projected PCM size ({est.projected_mib:.2f} MiB) exceeds "
                    f"Pa600 96.00 MiB hardware limit."
                ),
                suggestion="Clean unused PCM samples or remove large Styles/Sounds before exporting.",
            )
        )
    elif est.projected_bytes > int(PA600_MAX_PCM_BYTES * 0.90):
        rep.issues.append(
            ValidationIssue(
                severity="warning",
                category="PCM RAM",
                item_name="User PCM",
                source_file="PCM/*.PCM",
                message=f"PCM usage is near capacity ({est.projected_mib:.2f} / 96.00 MiB).",
                suggestion="Consider cleaning unused PCM samples to leave headroom.",
            )
        )

    if unused:
        rep.issues.append(
            ValidationIssue(
                severity="info",
                category="PCM Cleanup",
                item_name=f"{len(unused)} unused samples",
                source_file="PCM/*.PCM",
                message=f"Found {len(unused)} unreferenced PCM samples ({est.unused_mib:.2f} MiB).",
                suggestion="Use 'Clean Unused PCM' to reclaim RAM.",
            )
        )

    # 3. Missing references in Styles
    for st in graph.styles:
        deps = graph.resolve_performance_dependencies(st)
        for mref in deps.missing_refs:
            rep.issues.append(
                ValidationIssue(
                    severity="warning",
                    category="Style Reference",
                    item_name=st.name,
                    source_file=f"{st.source_file}[{st.slot_index + 1}]",
                    message=f"Missing reference: {mref}",
                    suggestion="Verify the referenced User Sound/DrumKit exists in SOUND/*.PCG.",
                )
            )

    # 4. Missing references in User Sounds & Drum Kits
    for (bfile, slot), snd in sorted(graph.sounds_by_key.items()):
        sdeps = graph.resolve_sound_dependencies(snd)
        for mref in sdeps.missing_refs:
            rep.issues.append(
                ValidationIssue(
                    severity="warning",
                    category="Sound Reference",
                    item_name=snd.name,
                    source_file=f"{bfile}[{slot + 1}]",
                    message=f"Missing sample reference: {mref}",
                    suggestion="Check MULTISMP/RAM.KMP and PCM/RAM*.PCM integrity.",
                )
            )

    # 5. Duplicate Style names within the same bank
    seen_style_names: Dict[tuple[str, str], int] = {}
    for st in graph.styles:
        k = (st.source_file.upper(), st.name.strip().lower())
        if k in seen_style_names:
            rep.issues.append(
                ValidationIssue(
                    severity="info",
                    category="Duplicate Name",
                    item_name=st.name,
                    source_file=f"{st.source_file}[{st.slot_index + 1}]",
                    message=f"Duplicate style name in {st.source_file} (also at slot {seen_style_names[k] + 1}).",
                    suggestion="Consider renaming to avoid confusion on the keyboard.",
                )
            )
        else:
            seen_style_names[k] = st.slot_index

    return rep


def export_set_as_zip(set_dir: Path | str, zip_path: Path | str) -> Path:
    """Archive a .SET directory into a portable .zip file preserving `<SET_NAME>/...` structure."""
    src = Path(set_dir)
    dst = Path(zip_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(src.rglob("*")):
            if fp.is_file():
                arcname = f"{src.name}/{fp.relative_to(src).as_posix()}"
                zf.write(fp, arcname)
    return dst


def write_merge_report_file(report: MergeReport, out_path: Path | str) -> Path:
    """Write a human-readable merge summary report alongside the exported .SET."""
    p = Path(out_path)
    lines = [
        "=== PA SET Studio — Merge & Export Report ===",
        f"Output SET          : {report.output_dir}",
        f"Styles Copied       : {report.styles_copied}",
        f"Performances Copied : {report.performances_copied}",
        f"Pads Copied         : {report.pads_copied}",
        f"User Sounds Added   : {report.sounds_added}",
        f"User DrumKits Added : {report.drumkits_added}",
        f"MultiSamples Added  : {report.multisamples_added} (deduplicated: {report.multisamples_deduplicated})",
        f"DrumSamples Added   : {report.drum_samples_added} (deduplicated: {report.drum_samples_deduplicated})",
        f"PCM Samples Added   : {report.pcm_samples_added} (deduplicated: {report.pcm_samples_deduplicated})",
        f"PCM Samples Removed : {report.pcm_samples_removed}",
        f"Final PCM Count     : {report.final_pcm_count}",
        f"Final PCM Size      : {report.final_pcm_mib:.2f} MiB / 96.00 MiB",
    ]
    if report.warnings:
        lines.append("")
        lines.append(f"Warnings ({len(report.warnings)}):")
        for w in report.warnings:
            lines.append(f"  - {w}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def verify_built_set(
    out_set: Path,
    source_map: Dict[str, Path],
    sets_root: Path,
    style_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]],
    pad_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]], List[Optional[int]]]],
    style_sts_masks: Optional[Dict[str, List[Optional[Tuple[str, ...]]]]] = None,
    perf_ops: Optional[Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]]] = None,
    expected_style_names: Optional[Dict[Tuple[str, int], str]] = None,
    expected_perf_names: Optional[Dict[Tuple[str, int], str]] = None,
    sts_override_sections: Optional[Dict[Tuple[str, int], Set[str]]] = None,
) -> bool:
    """Verify actual built SET size, bank limits, slot placement, STS exclusions, Pad volumes, and audio parity."""
    print("Running post-build verification...")
    summary = inspect_set(out_set)
    pcm_dir = out_set / "PCM"
    pcm_files = sorted(pcm_dir.glob("*.PCM")) if pcm_dir.is_dir() else []
    actual_pcm_mb = summary.pcm_payload_bytes / (1024 * 1024)
    actual_disk_mb = summary.pcm_disk_bytes / (1024 * 1024)
    total_set_mb = sum(f.stat().st_size for f in out_set.rglob("*") if f.is_file()) / (1024 * 1024)
    limit_mb = PA600_MAX_PCM_BYTES / (1024 * 1024)

    print(
        f"  Actual PCM RAM:  {actual_pcm_mb:.2f} / {limit_mb:.2f} MiB "
        f"({summary.pcm_sample_count} samples, {len(pcm_files)}/99 RAM*.PCM banks)"
    )
    print(f"  Actual PCM disk: {actual_disk_mb:.2f} MiB | Total .SET folder: {total_set_mb:.2f} MiB")
    print(
        f"  Actual Items:    Styles={summary.style_count}, Pads={summary.pad_count}, "
        f"Sounds={summary.sound_count}/256, DrumKits={summary.drumkit_count}/128"
    )

    ok = True
    if summary.pcm_payload_bytes > PA600_MAX_PCM_BYTES:
        print(f"  ERROR: Actual PCM RAM exceeds {limit_mb:.0f} MiB limit!")
        ok = False
    if len(pcm_files) > 99:
        print(f"  ERROR: PCM bank count {len(pcm_files)} exceeds 99!")
        ok = False
    if summary.sound_count > 256:
        print(f"  ERROR: User Sound count {summary.sound_count} exceeds 256!")
        ok = False
    if summary.drumkit_count > 128:
        print(f"  ERROR: User DrumKit count {summary.drumkit_count} exceeds 128!")
        ok = False

    def _resolve_src(sn: str) -> Path:
        return source_map[sn] if sn in source_map else sets_root / f"{sn}.SET"

    dg_out = SetDependencyGraph(out_set)
    dst_styles = {(st.source_file.upper(), st.slot_index): st for st in dg_out.styles}

    slot_mismatches = 0
    missing_style_audio = 0
    sts_leak_refs = 0
    for sn, (src_refs, dst_refs) in style_ops.items():
        dg_src = SetDependencyGraph(_resolve_src(sn))
        src_styles = {(st.source_file.upper(), st.slot_index): st for st in dg_src.styles}
        masks_for_sn = style_sts_masks.get(sn) if style_sts_masks else None
        for idx_s, ((s_bf, s_sl), (d_bf, d_sl)) in enumerate(zip(src_refs, dst_refs)):
            d_key = (d_bf.upper(), d_sl)
            st_src = src_styles[(s_bf.upper(), s_sl)]
            st_dst = dst_styles.get(d_key)
            exp_name = (
                expected_style_names.get(d_key, st_src.name)
                if expected_style_names
                else st_src.name
            )
            if st_dst is None or st_dst.name != exp_name:
                slot_mismatches += 1
                continue
            mask = masks_for_sn[idx_s] if (masks_for_sn and idx_s < len(masks_for_sn)) else None
            inc_secs = {"Accompany", *mask} if mask is not None else None
            h_src = {
                hashlib.sha256(p.audio_s16be).digest()
                for p in dg_src.resolve_performance_dependencies(st_src, include_sections=inc_secs).pcm_samples
            }
            h_dst = {
                hashlib.sha256(p.audio_s16be).digest()
                for p in dg_out.resolve_performance_dependencies(st_dst, include_sections=inc_secs).pcm_samples
            }
            if h_src - h_dst:
                missing_style_audio += 1
            if inc_secs is not None:
                ov_secs = (
                    sts_override_sections.get(d_key, set())
                    if sts_override_sections
                    else set()
                )
                excl = {f"STS{i}" for i in range(1, 5)} - inc_secs - ov_secs
                for trk in st_dst.user_sound_refs():
                    if trk.section in excl:
                        sts_leak_refs += 1

    perf_mismatches = 0
    missing_perf_audio = 0
    if perf_ops:
        dst_perfs = {(pf.source_file.upper(), pf.slot_index): pf for pf in dg_out.performances}
        for sn, (src_refs, dst_refs) in perf_ops.items():
            dg_src = SetDependencyGraph(_resolve_src(sn))
            src_perfs = {(pf.source_file.upper(), pf.slot_index): pf for pf in dg_src.performances}
            for (s_bf, s_sl), (d_bf, d_sl) in zip(src_refs, dst_refs):
                d_key = (d_bf.upper(), d_sl)
                pf_src = src_perfs[(s_bf.upper(), s_sl)]
                pf_dst = dst_perfs.get(d_key)
                exp_name = (
                    expected_perf_names.get(d_key, pf_src.name)
                    if expected_perf_names
                    else pf_src.name
                )
                if pf_dst is None or pf_dst.name != exp_name:
                    perf_mismatches += 1
                    continue
                h_src = {
                    hashlib.sha256(p.audio_s16be).digest()
                    for p in dg_src.resolve_performance_dependencies(pf_src).pcm_samples
                }
                h_dst = {
                    hashlib.sha256(p.audio_s16be).digest()
                    for p in dg_out.resolve_performance_dependencies(pf_dst).pcm_samples
                }
                if h_src - h_dst:
                    missing_perf_audio += 1

    pad_mismatches = 0
    pad_vol_mismatches = 0
    pad_missing_sounds = 0
    out_pads: Dict[Tuple[str, int], Tuple[str, bytes]] = {}
    pad_out_dir = out_set / "PAD"
    if pad_out_dir.is_dir():
        for fp in sorted(pad_out_dir.glob("*.PAD")):
            kf = parse_korf_file(fp)
            for e, c in zip(kf.toc_entries, kf.data_chunks):
                if e.resource_type == 0x09:
                    raw = decompress_oc3x(c.payload) if c.is_compressed else c.payload
                    out_pads[(fp.name.upper(), e.slot_index)] = (e.name, raw)

    for sn, (src_refs, dst_refs, vols) in pad_ops.items():
        for (_, _), (d_bf, d_sl), exp_vol in zip(src_refs, dst_refs, vols):
            item = out_pads.get((d_bf.upper(), d_sl))
            if item is None:
                pad_mismatches += 1
                continue
            _, raw = item
            if exp_vol is not None:
                pos = raw.find(b"\x02\x00\x03\x08")
                if pos >= 0 and pos + 9 <= len(raw) and raw[pos + 8] != max(0, min(127, exp_vol)):
                    pad_vol_mismatches += 1
            for tr in parse_sty_midi_tracks(raw):
                ub = tr.pcs.user_bank_file
                if ub in ("USER01.PCG", "USER02.PCG", "USERDK.PCG"):
                    if (ub.upper(), tr.pcs.pc) not in dg_out.sounds_by_key:
                        pad_missing_sounds += 1

    print(
        f"  Integrity:       style_slot_mismatches={slot_mismatches}, "
        f"style_missing_audio={missing_style_audio}, "
        f"sts_leak_refs={sts_leak_refs}, "
        f"perf_slot_mismatches={perf_mismatches}, "
        f"perf_missing_audio={missing_perf_audio}, "
        f"pad_slot_mismatches={pad_mismatches}, "
        f"pad_vol_mismatches={pad_vol_mismatches}, "
        f"pad_missing_sounds={pad_missing_sounds}"
    )
    if any([
        slot_mismatches,
        missing_style_audio,
        sts_leak_refs,
        perf_mismatches,
        missing_perf_audio,
        pad_mismatches,
        pad_vol_mismatches,
        pad_missing_sounds,
    ]):
        ok = False
    return ok
