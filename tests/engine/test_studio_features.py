"""Tests for PA SET Studio features: PAD & Sound merge, validator, project save/load, ZIP export."""

from __future__ import annotations

import struct
from pathlib import Path
import zipfile
import pytest

from korg_pa.dependency_graph import SetDependencyGraph
from korg_pa.editor import ImportPadsOp, ImportSoundsOp, ImportStylesOp, RenameStyleOp, commit_edit_session
from korg_pa.korf import parse_korf_file
from korg_pa.oc31 import decompress_oc3x
from korg_pa.performance import (
    parse_performance_chunk,
    parse_sty_performances,
    scale_pad_volumes,
    set_style_tempo,
)
from korg_pa.project import StudioProject, load_project, save_project
from korg_pa.validator import export_set_as_zip, validate_set_session, write_merge_report_file

ROOT = Path(__file__).resolve().parents[2]
SET_34 = ROOT / "sets/34-1.SET"
SET_NEWNAME = ROOT / "sets/NEWNAME.SET"


@pytest.mark.slow
def test_pad_and_sound_independent_merge(tmp_path: Path) -> None:
    g_base = SetDependencyGraph(SET_34)
    g_donor = SetDependencyGraph(SET_NEWNAME)
    assert len(g_base.pads) == 126
    assert len(g_donor.pads) == 175

    pad = g_donor.pads[0]
    snd_key = next(iter(g_donor.sounds_by_key))
    out_dir = tmp_path / "merged_pad_snd.SET"

    rep = commit_edit_session(
        SET_34,
        [
            ImportPadsOp(SET_NEWNAME, ((pad.source_file, pad.slot_index),)),
            ImportSoundsOp(SET_NEWNAME, (snd_key,)),
        ],
        out_dir,
    )
    assert rep.pads_copied == 1
    assert rep.sounds_added + rep.drumkits_added == 1

    g_out = SetDependencyGraph(out_dir)
    assert len(g_out.pads) == len(g_base.pads) + 1
    assert len(g_out.sounds_by_key) == len(g_base.sounds_by_key) + 1

    # Write merge report + ZIP export
    rep_file = write_merge_report_file(rep, tmp_path / "report.txt")
    assert rep_file.is_file() and "Pads Copied" in rep_file.read_text(encoding="utf-8")

    zpath = export_set_as_zip(out_dir, tmp_path / "merged.zip")
    with zipfile.ZipFile(zpath, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith("MULTISMP/RAM.KMP") for n in names)


@pytest.mark.slow
def test_validator_and_project_roundtrip(tmp_path: Path) -> None:
    g_nn = SetDependencyGraph(SET_NEWNAME)
    vrep = validate_set_session(g_nn)
    assert vrep.is_valid  # 95.96 MiB < 96 MiB, so warnings/info only
    assert vrep.unused_pcm_count == 31

    proj = StudioProject(
        name="MyMerge",
        target_set=SET_34,
        source_sets=[SET_34, SET_NEWNAME],
        pending_ops=[
            RenameStyleOp("FAVORITE01.STY", 0, "Renamed1"),
            ImportPadsOp(SET_NEWNAME, (("USER01.PAD", 0),)),
        ],
    )
    pfile = save_project(proj, tmp_path / "test.pasetproj.json")
    loaded = load_project(pfile)
    assert loaded.name == "MyMerge"
    assert loaded.target_set == SET_34
    assert len(loaded.source_sets) == 2
    assert loaded.pending_ops == proj.pending_ops


@pytest.mark.slow
def test_commit_into_brand_new_empty_set(tmp_path: Path) -> None:
    from korg_pa.editor import ImportStylesOp, estimate_session_ram

    g_donor1 = SetDependencyGraph(SET_34)
    g_donor2 = SetDependencyGraph(SET_NEWNAME)
    st1 = g_donor1.styles[0]
    st2 = next(s for s in g_donor2.styles if "Freilach" in s.name)
    ops = [
        ImportStylesOp(SET_34, ((st1.source_file, st1.slot_index),), (("USER01.STY", 0),)),
        ImportStylesOp(SET_NEWNAME, ((st2.source_file, st2.slot_index),), (("USER01.STY", 1),)),
    ]

    est = estimate_session_ram(
        None, ops, donor_graphs={SET_34: g_donor1, SET_NEWNAME: g_donor2}
    )
    assert est.current_bytes == 0
    assert est.projected_bytes > 0

    out_dir = tmp_path / "brand_new_multi.SET"
    rep = commit_edit_session(None, ops, out_dir)
    assert rep.styles_copied == 2
    g_out = SetDependencyGraph(out_dir)
    assert len(g_out.styles) == 2
    names_by_slot = {(s.source_file.upper(), s.slot_index): s.name for s in g_out.styles}
    assert names_by_slot[("USER01.STY", 0)] == st1.name
    assert names_by_slot[("USER01.STY", 1)] == st2.name



def _make_chunk(cid: int, payload: bytes) -> bytes:
    return struct.pack(">II", cid, len(payload)) + payload


def test_style_tempo_read_and_patch_v1_v02_v03() -> None:
    # Real .STY file from SET_34
    perfs = parse_sty_performances(SET_34 / "STYLE" / "FAVORITE01.STY")
    assert perfs
    assert all(p.tempo is not None and 30 <= p.tempo <= 250 for p in perfs)

    # Synthetic PerfV1.0 (0x04000108 payload+7)
    v1_payload = bytearray(12)
    v1_payload[7] = 120
    raw_v1 = _make_chunk(0x04000108, bytes(v1_payload))
    assert parse_performance_chunk(raw_v1, b"\x09\x01\x00", is_style_perf=True).tempo == 120
    patched_v1 = set_style_tempo(raw_v1, 145)
    assert parse_performance_chunk(patched_v1, b"\x09\x01\x00", is_style_perf=True).tempo == 145
    assert parse_performance_chunk(set_style_tempo(raw_v1, 5), b"\x09\x01\x00", is_style_perf=True).tempo == 30
    assert parse_performance_chunk(set_style_tempo(raw_v1, 999), b"\x09\x01\x00", is_style_perf=True).tempo == 250

    # Synthetic PerfV0.2 (0x00000008 payload+17)
    v02_payload = bytearray(412)
    v02_payload[17] = 98
    raw_v02 = _make_chunk(0x00000008, bytes(v02_payload))
    assert parse_performance_chunk(raw_v02, b"\x09\x00\x02", is_style_perf=True).tempo == 98
    assert parse_performance_chunk(set_style_tempo(raw_v02, 132), b"\x09\x00\x02", is_style_perf=True).tempo == 132
    assert parse_performance_chunk(set_style_tempo(raw_v02, 10), b"\x09\x00\x02", is_style_perf=True).tempo == 30
    assert parse_performance_chunk(set_style_tempo(raw_v02, 300), b"\x09\x00\x02", is_style_perf=True).tempo == 250

    # Synthetic PerfV0.3 (0x00010008 payload+17)
    v03_payload = bytearray(508)
    v03_payload[17] = 110
    raw_v03 = _make_chunk(0x00010008, bytes(v03_payload))
    assert parse_performance_chunk(raw_v03, b"\x09\x00\x03", is_style_perf=True).tempo == 110
    assert parse_performance_chunk(set_style_tempo(raw_v03, 180), b"\x09\x00\x03", is_style_perf=True).tempo == 180
    assert parse_performance_chunk(set_style_tempo(raw_v03, 29), b"\x09\x00\x03", is_style_perf=True).tempo == 30
    assert parse_performance_chunk(set_style_tempo(raw_v03, 251), b"\x09\x00\x03", is_style_perf=True).tempo == 250


def test_scale_pad_volumes_ratios_and_clamping() -> None:
    payload = bytearray(48)  # 8 tracks * 6 bytes
    payload[0 * 6] = 100
    payload[1 * 6] = 50
    payload[2 * 6] = 0
    payload[3 * 6] = 1
    payload[4 * 6] = 120
    raw = _make_chunk(0x02000308, bytes(payload))

    half = scale_pad_volumes(raw, 50)
    assert half[8 + 0 * 6] == 50
    assert half[8 + 1 * 6] == 25  # 2:1 ratio preserved
    assert half[8 + 2 * 6] == 0   # 0 stays 0
    assert half[8 + 3 * 6] == 1   # non-zero clamped >= 1
    assert half[8 + 4 * 6] == 60

    doubled = scale_pad_volumes(raw, 200)
    assert doubled[8 + 0 * 6] == 127  # clamped <= 127
    assert doubled[8 + 1 * 6] == 100
    assert doubled[8 + 2 * 6] == 0
    assert doubled[8 + 3 * 6] == 2
    assert doubled[8 + 4 * 6] == 127

    zeroed = scale_pad_volumes(raw, 0)
    assert zeroed[8 + 0 * 6] == 1
    assert zeroed[8 + 2 * 6] == 0


def test_commit_style_tempo_pad_scale_and_progress_cb(tmp_path: Path) -> None:
    src_stys = parse_sty_performances(SET_NEWNAME / "STYLE" / "FAVORITE01.STY")
    st = src_stys[0]

    kf_pad = parse_korf_file(SET_NEWNAME / "PAD" / "USER01.PAD")
    pad_entry, pad_chunk = next(
        (e, c) for e, c in zip(kf_pad.toc_entries, kf_pad.data_chunks) if e.resource_type == 0x09
    )
    src_pad_raw = decompress_oc3x(pad_chunk.payload) if pad_chunk.is_compressed else pad_chunk.payload
    expected_scaled_pad = scale_pad_volumes(src_pad_raw, 50)

    out_dir = tmp_path / "tempo_pad_prog.SET"
    progress_events = []
    rep = commit_edit_session(
        None,
        [
            ImportStylesOp(
                SET_NEWNAME,
                ((st.source_file, st.slot_index),),
                (("USER01.STY", 0),),
                style_tempos=(177,),
            ),
            ImportPadsOp(
                SET_NEWNAME,
                (("USER01.PAD", pad_entry.slot_index),),
                (("USER01.PAD", 0),),
                pad_volume_scales=(50,),
            ),
        ],
        out_dir,
        progress_cb=lambda cur, total, msg: progress_events.append((cur, total, msg)),
    )
    assert rep.styles_copied == 1
    assert rep.pads_copied == 1

    # Progress callback assertions
    assert len(progress_events) >= 3
    assert all(0 <= cur <= total and total > 0 for cur, total, _ in progress_events)
    assert progress_events[-1][0] == progress_events[-1][1]
    assert "complete" in progress_events[-1][2].lower()

    # Style tempo assertions
    out_stys = parse_sty_performances(out_dir / "STYLE" / "USER01.STY")
    assert len(out_stys) == 1
    assert out_stys[0].tempo == 177

    # Pad volume scaling assertions
    kf_out_pad = parse_korf_file(out_dir / "PAD" / "USER01.PAD")
    out_pad_chunk = next(
        c for e, c in zip(kf_out_pad.toc_entries, kf_out_pad.data_chunks) if e.resource_type == 0x09
    )
    out_pad_raw = decompress_oc3x(out_pad_chunk.payload) if out_pad_chunk.is_compressed else out_pad_chunk.payload
    assert out_pad_raw == expected_scaled_pad
