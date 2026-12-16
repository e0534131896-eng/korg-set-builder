"""Tests for korg_pa.editor (Rename, Delete, Move+Remap, Dry-Run RAM, Atomic Commit)."""

from __future__ import annotations

from pathlib import Path
import pytest

from korg_pa.dependency_graph import SetDependencyGraph
from korg_pa.editor import (
    CleanUnusedPcmOp,
    DeletePerfOp,
    DeleteSoundOp,
    DeleteStyleOp,
    EditError,
    ImportPerformancesOp,
    ImportStylesOp,
    MovePerfOp,
    MoveSoundOp,
    MoveStyleOp,
    RenamePerfOp,
    RenameSoundOp,
    RenameStyleOp,
    commit_edit_session,
    estimate_session_ram,
    find_sound_referencers,
    validate_korg_name,
)

from korg_pa.merger import STYLE_BANK_IDS

ROOT = Path(__file__).resolve().parents[2]
SET_34 = ROOT / "sets/34-1.SET"
SET_NEWNAME = ROOT / "sets/NEWNAME.SET"


def test_validate_korg_name() -> None:
    assert validate_korg_name("  My Style  ") == "My Style"
    with pytest.raises(EditError):
        validate_korg_name("   ")
    with pytest.raises(EditError):
        validate_korg_name("A" * 18)
    with pytest.raises(EditError):
        validate_korg_name("שלום")


@pytest.mark.slow
def test_rename_and_move_style(tmp_path: Path) -> None:
    g = SetDependencyGraph(SET_34)
    first_style = g.styles[0]

    # Find a free slot in any Style bank
    dst_bank = None
    free_slot = None
    for bname in STYLE_BANK_IDS:
        used = {s.slot_index for s in g.styles if s.source_file.upper() == bname}
        avail = [i for i in range(40) if i not in used]
        if avail:
            dst_bank = bname
            free_slot = avail[0]
            break
    assert dst_bank is not None and free_slot is not None

    out_dir = tmp_path / "edited_style.SET"
    ops = [
        RenameStyleOp(first_style.source_file, first_style.slot_index, "TestStyleX"),
        MoveStyleOp(first_style.source_file, first_style.slot_index, dst_bank, free_slot),
    ]
    commit_edit_session(SET_34, ops, out_dir)

    g_out = SetDependencyGraph(out_dir)
    moved = [s for s in g_out.styles if s.source_file.upper() == dst_bank and s.slot_index == free_slot]
    assert len(moved) == 1
    assert moved[0].name == "TestStyleX"
    if (first_style.source_file.upper(), first_style.slot_index) != (dst_bank, free_slot):
        orig = [
            s
            for s in g_out.styles
            if s.source_file.upper() == first_style.source_file.upper()
            and s.slot_index == first_style.slot_index
        ]
        assert orig == []


@pytest.mark.slow
def test_rename_and_move_sound_remaps_styles(tmp_path: Path) -> None:
    g = SetDependencyGraph(SET_34)
    # Pick a User Sound in USER01.PCG that is referenced by at least one Style
    target_key = None
    refs = []
    for (bank, slot), snd in sorted(g.sounds_by_key.items()):
        if bank == "USER01.PCG" and not snd.is_drum_kit:
            r = find_sound_referencers(g, bank, slot)
            if r:
                target_key = (bank, slot)
                refs = r
                break
    assert target_key is not None and len(refs) > 0

    # Find a free slot in USER02.PCG
    used_u2 = {sl for (b, sl) in g.sounds_by_key if b == "USER02.PCG"}
    free_u2 = next(i for i in range(128) if i not in used_u2)

    out_dir = tmp_path / "moved_sound.SET"
    ops = [
        RenameSoundOp(target_key[0], target_key[1], "MovedSnd1"),
        MoveSoundOp(target_key[0], target_key[1], "USER02.PCG", free_u2),
    ]
    commit_edit_session(SET_34, ops, out_dir)

    g_out = SetDependencyGraph(out_dir)
    assert target_key not in g_out.sounds_by_key
    assert ("USER02.PCG", free_u2) in g_out.sounds_by_key
    assert g_out.sounds_by_key[("USER02.PCG", free_u2)].name == "MovedSnd1"

    # Every referencing Style/Performance must now point to USER02.PCG[free_u2] with no new broken refs
    orig_missing_by_key = {
        (st.source_file.upper(), st.slot_index): g.resolve_performance_dependencies(st).missing_refs
        for st in g.styles
    }
    assert find_sound_referencers(g_out, target_key[0], target_key[1]) == []
    new_refs = find_sound_referencers(g_out, "USER02.PCG", free_u2)
    assert len(new_refs) >= len(refs)
    for st in new_refs:
        if not st.is_style_perf:
            continue
        pdeps = g_out.resolve_performance_dependencies(st)
        orig_missing = orig_missing_by_key[(st.source_file.upper(), st.slot_index)]
        # Moving a sound into `free_u2` can only resolve pre-existing dangling refs to `free_u2`, never add new ones
        assert set(pdeps.missing_refs).issubset(set(orig_missing))


@pytest.mark.slow
def test_delete_style_and_sound(tmp_path: Path) -> None:
    g = SetDependencyGraph(SET_34)
    st = g.styles[0]
    snd_key = next(iter(g.sounds_by_key))

    out_dir = tmp_path / "deleted.SET"
    ops = [
        DeleteStyleOp(st.source_file, st.slot_index),
        DeleteSoundOp(snd_key[0], snd_key[1]),
    ]
    commit_edit_session(SET_34, ops, out_dir)

    g_out = SetDependencyGraph(out_dir)
    assert len(g_out.styles) == len(g.styles) - 1
    assert snd_key not in g_out.sounds_by_key


@pytest.mark.slow
def test_estimate_ram_and_combined_commit(tmp_path: Path) -> None:
    g34 = SetDependencyGraph(SET_34)
    g_donor = SetDependencyGraph(SET_NEWNAME)

    freilach = next(s for s in g_donor.styles if "Freilach" in s.name)
    unused_34 = g34.find_unused_pcm_samples()
    assert len(unused_34) == 0

    ops = [
        ImportStylesOp(SET_NEWNAME, ((freilach.source_file, freilach.slot_index),)),
    ]
    est = estimate_session_ram(g34, ops, donor_graphs={SET_NEWNAME: g_donor})
    assert est.delta_bytes > 0
    assert not est.exceeds_limit

    out_dir = tmp_path / "merged_session.SET"
    rep = commit_edit_session(SET_34, ops, out_dir)
    assert rep.styles_copied == 1
    # Dry-run estimate should be close to actual final PCM size
    assert abs(est.projected_bytes - rep.final_pcm_bytes) < 512 * 1024

    # Also test CleanUnusedPcmOp estimate on NEWNAME.SET
    est_clean = estimate_session_ram(g_donor, [CleanUnusedPcmOp()])
    assert est_clean.unused_bytes > 5 * 1024 * 1024
    assert est_clean.delta_bytes == -est_clean.unused_bytes


@pytest.mark.slow
def test_in_place_commit_creates_backup(tmp_path: Path) -> None:
    # Copy a minimal set to tmp_path and do an in-place commit
    target = tmp_path / "MY.SET"
    g = SetDependencyGraph(SET_34)
    st = g.styles[0]
    commit_edit_session(SET_34, [], target)

    commit_edit_session(target, [RenameStyleOp(st.source_file, st.slot_index, "InPlace1")], target)
    backups = list(tmp_path.glob("MY.SET.backup_*"))
    assert len(backups) == 1
    g_after = SetDependencyGraph(target)
    renamed = [
        s for s in g_after.styles
        if s.source_file.upper() == st.source_file.upper() and s.slot_index == st.slot_index
    ]
    assert renamed[0].name == "InPlace1"


@pytest.mark.slow
def test_performance_rename_move_delete_and_import(tmp_path: Path) -> None:
    g34 = SetDependencyGraph(SET_34)
    g_donor = SetDependencyGraph(SET_NEWNAME)

    p0 = g34.performances[0]
    p1 = g34.performances[1]
    # Find a free slot in BANK05.PRF of 34-1.SET
    used_b5 = {p.slot_index for p in g34.performances if p.source_file.upper() == "BANK05.PRF"}
    free_slot = next(i for i in range(40) if i not in used_b5)

    donor_perf = next(
        p
        for p in g_donor.performances
        if g_donor.resolve_performance_dependencies(p).pcm_samples
    )

    ops = [
        RenamePerfOp(p0.source_file, p0.slot_index, "RenamedPerf"),
        MovePerfOp(p0.source_file, p0.slot_index, "BANK05.PRF", free_slot),
        DeletePerfOp(p1.source_file, p1.slot_index),
        ImportPerformancesOp(SET_NEWNAME, ((donor_perf.source_file, donor_perf.slot_index),)),
    ]
    est = estimate_session_ram(g34, ops, donor_graphs={SET_NEWNAME: g_donor})
    assert not est.exceeds_limit

    out_dir = tmp_path / "PERF_EDITS.SET"
    rep = commit_edit_session(SET_34, ops, out_dir)
    assert rep.performances_copied == 1

    g_out = SetDependencyGraph(out_dir)
    # 1 deleted + 1 imported => same total count
    assert len(g_out.performances) == len(g34.performances)
    moved = [
        p
        for p in g_out.performances
        if p.source_file.upper() == "BANK05.PRF" and p.slot_index == free_slot
    ]
    assert len(moved) == 1 and moved[0].name == "RenamedPerf"
