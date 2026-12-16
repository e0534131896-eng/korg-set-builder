"""Tests for PA SET Studio features: PAD & Sound merge, validator, project save/load, ZIP export."""

from __future__ import annotations

from pathlib import Path
import zipfile
import pytest

from korg_pa.dependency_graph import SetDependencyGraph
from korg_pa.editor import ImportPadsOp, ImportSoundsOp, RenameStyleOp, commit_edit_session
from korg_pa.project import StudioProject, load_project, save_project
from korg_pa.validator import export_set_as_zip, validate_set_session, write_merge_report_file

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[2]
SET_34 = ROOT / "sets/34-1.SET"
SET_NEWNAME = ROOT / "sets/NEWNAME.SET"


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
