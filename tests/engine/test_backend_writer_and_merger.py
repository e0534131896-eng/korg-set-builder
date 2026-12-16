"""Comprehensive Backend tests: lossless writers, patchers, cleaner, exporter, and merger."""

from pathlib import Path
import pytest

from korg_pa.dependency_graph import SetDependencyGraph
from korg_pa.kmp import parse_kmp_bytes, serialize_kmp_bytes
from korg_pa.korf import parse_korf_file
from korg_pa.merger import (
    clean_unused_pcm,
    export_performances_to_new_set,
    export_styles_to_new_set,
    merge_performances_into_set,
    merge_styles_into_set,
)
from korg_pa.oc31 import decompress_oc3x
from korg_pa.pcg import parse_sound_chunk, remap_sound_chunk
from korg_pa.pcm import PcmLimitExceededError
from korg_pa.performance import ProgramChangeSeq, parse_performance_chunk, remap_performance_chunk

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"
SET_34 = SETS_ROOT / "34-1.SET"
SET_NEW = SETS_ROOT / "NEWNAME.SET"


def test_kmp_lossless_roundtrip_both_sets():
    for sdir in (SET_34, SET_NEW):
        raw = decompress_oc3x(parse_korf_file(sdir / "MULTISMP/RAM.KMP").data_chunks[0].payload)
        rebuilt = serialize_kmp_bytes(parse_kmp_bytes(raw))
        assert rebuilt == raw


def test_pcg_and_performance_identity_patch_roundtrip():
    # Identity patch on every Sound & Drum Kit in 34-1.SET must be byte-identical
    for fp in sorted((SET_34 / "SOUND").glob("*.PCG")):
        kf = parse_korf_file(fp)
        for chunk in kf.data_chunks:
            raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
            assert remap_sound_chunk(raw, chunk.tag, ms_map={}, ds_map={}) == raw

    # Identity patch on Performances & Style Performances in 34-1.SET must be byte-identical
    for fp in (SET_34 / "PERFORM/BANK01.PRF", SET_34 / "STYLE/USER01.STY"):
        kf = parse_korf_file(fp)
        for entry, chunk in zip(kf.toc_entries, kf.data_chunks):
            if entry.resource_type in (0x01, 0x07):
                raw = decompress_oc3x(chunk.payload) if chunk.is_compressed else chunk.payload
                assert remap_performance_chunk(raw, chunk.tag, sound_slot_map={}) == raw


def test_pcg_and_performance_actual_remap():
    # Verify actual Sound MS remapping
    kf = parse_korf_file(SET_34 / "SOUND/USER01.PCG")
    c0 = kf.data_chunks[0]
    raw0 = decompress_oc3x(c0.payload)
    orig = parse_sound_chunk(raw0, c0.tag)
    old_refs = orig.ram_multisample_refs()
    assert len(old_refs) > 0
    old_id, old_num = old_refs[0]
    patched = remap_sound_chunk(raw0, c0.tag, ms_map={(old_id, old_num): (0x123456789ABCDEF0, 77)})
    reparsed = parse_sound_chunk(patched, c0.tag)
    assert (0x123456789ABCDEF0, 77) in reparsed.ram_multisample_refs()

    # Verify actual Performance/STS PCS remapping
    kf_sty = parse_korf_file(SET_34 / "STYLE/FAVORITE01.STY")
    sts_chunk = next(
        c for e, c in zip(kf_sty.toc_entries, kf_sty.data_chunks)
        if e.resource_type == 0x07 and e.slot_index == 0
    )
    sts_raw = decompress_oc3x(sts_chunk.payload)
    orig_perf = parse_performance_chunk(sts_raw, sts_chunk.tag, is_style_perf=True)
    urefs = orig_perf.user_sound_refs()
    assert len(urefs) > 0
    first_ref = urefs[0]
    new_pcs = ProgramChangeSeq(msb=121, lsb=65, sound_set=0, pc=99)
    patched_sts = remap_performance_chunk(
        sts_raw, sts_chunk.tag, {(first_ref.pcs.user_bank_file.upper(), first_ref.pcs.pc): new_pcs}
    )
    reparsed_perf = parse_performance_chunk(patched_sts, sts_chunk.tag, is_style_perf=True)
    assert any(t.pcs == new_pcs for t in reparsed_perf.tracks)


@pytest.mark.slow
def test_clean_unused_pcm_on_newname_set(tmp_path: Path):
    out = tmp_path / "CLEANED.SET"
    report = clean_unused_pcm(SET_NEW, out)
    assert report.pcm_samples_removed == 31
    assert report.final_pcm_count == 702 - 31
    assert report.final_pcm_mib < 91.0  # Freed ~5.98 MiB from 95.96 MiB!

    # Re-parse cleaned .SET completely and verify 0 unused PCM & intact dependency graph
    g = SetDependencyGraph(out)
    assert len(g.find_unused_pcm_samples()) == 0
    assert len(g.styles) == 580
    assert len(g.sounds_by_key) == 278


@pytest.mark.slow
def test_export_minimal_single_style_set(tmp_path: Path):
    out = tmp_path / "MINIMAL.SET"
    # Export FAVORITE01.STY[0:Lebedig-1@] (0x07 + 0x02 StyleMIDI tables)
    report = export_styles_to_new_set(SET_34, [("FAVORITE01.STY", 0)], out)
    assert report.styles_copied == 1
    assert report.sounds_added >= 5
    assert report.drumkits_added >= 1
    assert report.final_pcm_count + report.pcm_samples_deduplicated >= 120
    assert 13.5 < report.final_pcm_mib < 25.0

    # Re-parse the exported minimal .SET and verify EVERY dependency (including 0x02 StyleMIDI) resolves!
    g = SetDependencyGraph(out)
    assert len(g.styles) == 1
    deps = g.resolve_performance_dependencies(g.styles[0])
    assert len(deps.missing_refs) == 0
    assert len(deps.pcm_samples) == report.final_pcm_count


@pytest.mark.slow
def test_cross_set_merge_with_dedup_and_integrity(tmp_path: Path):
    out = tmp_path / "MERGED.SET"
    # Merge FAVORITE01.STY[0:G.Freilach 1] from NEWNAME.SET into 34-1.SET
    report = merge_styles_into_set(SET_34, SET_NEW, [("FAVORITE01.STY", 0)], out)
    assert report.styles_copied == 1
    assert report.sounds_added >= 2
    assert report.drumkits_added >= 1
    assert report.final_pcm_mib < 96.0
    # MultiSample + DrumSample deduplication saved ~5 MiB (2 MS + 9 DS already in 34-1.SET!)
    assert report.multisamples_deduplicated > 0
    assert report.drum_samples_deduplicated > 0
    assert report.pcm_samples_added < 80

    # Full post-merge integrity check!
    g = SetDependencyGraph(out)
    merged_style = next(st for st in g.styles if st.name == "G.Freilach 1")
    deps = g.resolve_performance_dependencies(merged_style)
    assert len(deps.missing_refs) == 0
    assert len(deps.user_sounds) >= 2
    assert len(deps.user_drumkits) >= 1
    assert 1 <= len(deps.pcm_samples) <= 120


@pytest.mark.slow
def test_96mb_limit_enforcement(tmp_path: Path):
    out = tmp_path / "OVERFLOW.SET"
    # Merging a 14.10 MiB style from 34-1.SET into NEWNAME.SET (already 95.96 MiB) must raise!
    with pytest.raises(PcmLimitExceededError):
        merge_styles_into_set(SET_NEW, SET_34, [("FAVORITE01.STY", 0)], out)


@pytest.mark.slow
def test_export_and_merge_performances_including_missing_refs(tmp_path: Path):
    g_new = SetDependencyGraph(SET_NEW)
    g_34 = SetDependencyGraph(SET_34)

    # Pick one Performance with User Sound + PCM and NO missing refs, and one WITH missing refs
    clean_perf = next(
        p
        for p in g_new.performances
        if (d := g_new.resolve_performance_dependencies(p)).pcm_samples and not d.missing_refs
    )
    missing_perf = next(
        p
        for p in g_new.performances
        if g_new.resolve_performance_dependencies(p).missing_refs
    )

    # 1. Export both Performances to a minimal standalone SET (must not crash on missing refs!)
    exp_dir = tmp_path / "EXPORT_PERFS.SET"
    exp_rep = export_performances_to_new_set(
        SET_NEW,
        [
            (clean_perf.source_file, clean_perf.slot_index),
            (missing_perf.source_file, missing_perf.slot_index),
        ],
        exp_dir,
    )
    assert exp_rep.performances_copied == 2
    assert len(exp_rep.warnings) >= 1
    assert any("missing ref" in w for w in exp_rep.warnings)

    g_exp = SetDependencyGraph(exp_dir)
    assert len(g_exp.performances) == 2
    exp_clean = next(p for p in g_exp.performances if p.name == clean_perf.name)
    assert g_exp.resolve_performance_dependencies(exp_clean).missing_refs == []

    # 2. Merge both Performances into 34-1.SET
    merge_dir = tmp_path / "MERGED_PERFS.SET"
    m_rep = merge_performances_into_set(
        SET_34,
        SET_NEW,
        [
            (clean_perf.source_file, clean_perf.slot_index),
            (missing_perf.source_file, missing_perf.slot_index),
        ],
        merge_dir,
    )
    assert m_rep.performances_copied == 2
    assert len(m_rep.warnings) >= 1

    g_merged = SetDependencyGraph(merge_dir)
    assert len(g_merged.performances) == len(g_34.performances) + 2
    merged_clean = [p for p in g_merged.performances if p.name == clean_perf.name][-1]
    assert g_merged.resolve_performance_dependencies(merged_clean).missing_refs == []
