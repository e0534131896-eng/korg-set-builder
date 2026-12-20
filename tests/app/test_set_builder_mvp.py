"""Smoke and unit tests for the Set Builder MVP (models, async worker, per-SET & Final Pa600 screens)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from korg_pa.bank_names import read_favorite_bank_names, write_favorite_bank_names
from set_builder.main_window import SetBuilderMvpWindow
from set_builder.models import load_set_items
from set_builder.worker import LoadSetWorker

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"
_APP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _APP
    inst = QApplication.instance()
    if inst is None:
        _APP = QApplication([])
        return _APP
    return inst  # type: ignore[return-value]


def test_load_set_items_reports_progress() -> None:
    events = []
    styles, perfs, pads = load_set_items(
        SETS_ROOT / "34-1.SET",
        set_name="34-1",
        progress_cb=lambda cur, total, msg: events.append((cur, total, msg)),
    )
    assert len(styles) > 0
    assert len(perfs) > 0
    assert len(events) >= 5
    assert events[-1][0] == 100
    assert events[-1][1] == 100


def test_load_set_worker_emits_finished_set() -> None:
    app = _ensure_qapp()
    worker = LoadSetWorker(SETS_ROOT / "34-1.SET", "34-1")
    prog = []
    done = []
    errs = []
    worker.progress.connect(lambda c, t, m: prog.append((c, t, m)))
    worker.finished_set.connect(lambda sn, d, st, pf, pd, bn: done.append((sn, len(st), len(pf), len(pd), bn)))
    worker.failed.connect(lambda e: errs.append(e))
    worker.start()
    while worker.isRunning():
        app.processEvents()
        worker.wait(20)
    app.processEvents()

    assert not errs
    assert len(done) == 1
    assert done[0][0] == "34-1"
    assert done[0][1] > 0
    assert len(prog) > 0


def test_favorite_bank_names_read_write_roundtrip(tmp_path: Path) -> None:
    names = read_favorite_bank_names(SETS_ROOT / "NEWNAME.SET")
    assert names["FAVORITE01.STY"] == "Freilach"
    assert names["FAVORITE02.STY"] == "G.Dance"
    assert "FAVORITE07.STY" not in names

    gbl_dir = tmp_path / "TEST.SET" / "GLOBAL"
    gbl_dir.mkdir(parents=True)
    shutil.copy2(SETS_ROOT / "34-1.SET" / "GLOBAL" / "SETUP.GBL", gbl_dir / "SETUP.GBL")

    write_favorite_bank_names(tmp_path / "TEST.SET", {"FAVORITE01.STY": "MySimcha", "FAVORITE04.STY": "HoraNew"})
    re_read = read_favorite_bank_names(tmp_path / "TEST.SET")
    assert re_read == {"FAVORITE01.STY": "MySimcha", "FAVORITE04.STY": "HoraNew"}

    from korg_pa.korf import parse_korf_file

    kf = parse_korf_file(gbl_dir / "SETUP.GBL")
    ge_entries = [e for e in kf.toc_entries if e.name == "GlobalEdit"]
    assert len(ge_entries) == 1
    assert ge_entries[0].extra_meta == b"\x03\x00\x00"


def test_per_set_pa600_tabs_copy_exclude_rename_and_preview() -> None:
    app = _ensure_qapp()
    win = SetBuilderMvpWindow()
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")

    assert win._tabs.count() == 2
    src = win._source_previews["NEWNAME"]
    final = win._organ_preview

    # 1. Source Styles: copy whole Fav 1 bank -> Fav 4 (auto-inherits "Freilach")
    src.select_kind("style")
    src.select_bank("FAVORITE01.STY")
    assert "Freilach" in src._props_panel._title.text()
    idx_fav4 = src._props_panel._cb_dst_bank.findData("FAVORITE04.STY")
    src._props_panel._cb_dst_bank.setCurrentIndex(idx_fav4)
    src._props_panel._emit_source_action(True)
    assert win._target_bank_names.get("FAVORITE04.STY") == "Freilach"
    assert "Freilach" in src._props_panel._cb_dst_bank.itemText(idx_fav4)

    fav1_count = sum(1 for it in win._source_items["NEWNAME"]["style"] if it.bank_file == "FAVORITE01.STY")
    assert "#CCE8E3" in src._bank_btns[0][2].styleSheet()
    assert "תוספת נטו לסט הסופי" in src._props_panel._body_lbl.text()

    # Exclude slot 0 on P1 -> Fav 1 bank & P1 page become partial (#FDE68A)
    src.select_page(0)
    src._on_slot_clicked(0)
    src._props_panel._emit_source_action(False)
    assert "#F3E5C3" in src._bank_btns[0][2].styleSheet()
    assert "#F3E5C3" in src._page_btns[0].styleSheet()

    style_ops, _, _, _ = win.collect_build_ops()
    assert len(style_ops["NEWNAME"][0]) == fav1_count - 1
    assert all(bf == "FAVORITE04.STY" for bf, _sl in style_ops["NEWNAME"][1])

    # 2. Source Performances: copy a single Performance item
    src.select_kind("perf")
    first_perf = win._source_items["NEWNAME"]["perf"][0]
    src.select_bank(first_perf.bank_file)
    src.select_page(first_perf.slot_index // 8)
    src._on_slot_clicked(first_perf.slot_index % 8)
    src._props_panel._emit_source_action(True)

    # 3. Source Pads: copy a whole Page of Pads
    src.select_kind("pad")
    first_pad = win._source_items["NEWNAME"]["pad"][0]
    src.select_bank(first_pad.bank_file)
    src.select_page(first_pad.slot_index // 8)
    src._props_panel._emit_source_action(True)

    # 4. Final Set tab: verify & rename Style, Perf, Pad + toggle STS in Final Set
    final.select_kind("style")
    final.select_bank("FAVORITE04.STY")
    final.select_page(0)
    occ_slot = next(i for i in range(8) if final._slot_frames[i][1].text())
    final._on_slot_clicked(occ_slot)
    final._props_panel._name_edit.setText("FinalSty")
    final._props_panel._on_save_name()
    final._on_sts_bar_clicked(0)
    _, style_masks2, _, _ = win.collect_build_ops()
    assert any(m is not None and "STS1" not in m for m in style_masks2.get("NEWNAME", []))

    final.select_kind("perf")
    final.select_bank(first_perf.bank_file)
    final.select_page(first_perf.slot_index // 8)
    final._on_slot_clicked(first_perf.slot_index % 8)
    final._props_panel._name_edit.setText("FinalPrf")
    final._props_panel._on_save_name()

    final.select_kind("pad")
    final.select_bank(first_pad.bank_file)
    final.select_page(first_pad.slot_index // 8)
    final._on_slot_clicked(first_pad.slot_index % 8)
    final._props_panel._name_edit.setText("FinalPad")
    final._props_panel._on_save_name()

    s_ren, p_ren, d_ren = win.collect_renames()
    assert any(nm == "FinalSty" and bf == "FAVORITE04.STY" for bf, _sl, nm in s_ren)
    assert any(nm == "FinalPrf" for _bf, _sl, nm in p_ren)
    assert any(nm == "FinalPad" for _bf, _sl, nm in d_ren)

    final._props_panel._on_remove_item()
    assert ("NEWNAME", "pad", 0) not in win._selections

    win._dirty = False
    win.close()
    app.processEvents()


def test_save_load_project_and_dirty_close_prompt(tmp_path: Path, monkeypatch) -> None:
    from PyQt6.QtGui import QCloseEvent
    from PyQt6.QtWidgets import QMessageBox

    app = _ensure_qapp()
    win = SetBuilderMvpWindow()
    assert win._dirty is False
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")
    assert win._dirty is True

    src = win._source_previews["NEWNAME"]
    src.select_kind("style")
    src.select_bank("FAVORITE01.STY")
    idx_fav4 = src._props_panel._cb_dst_bank.findData("FAVORITE04.STY")
    src._props_panel._cb_dst_bank.setCurrentIndex(idx_fav4)
    src._props_panel._emit_source_action(True)

    proj_path = tmp_path / "my_set.korgproj"
    win.save_project_file(proj_path)
    assert win._dirty is False
    assert proj_path.is_file()

    # Load into a fresh window
    win2 = SetBuilderMvpWindow()
    win2.load_project_file(proj_path, async_load=False)
    assert win2._dirty is False
    assert win2._target_bank_names.get("FAVORITE04.STY") == "Freilach"
    assert len(win2._selections) == len(win._selections)

    # Make a change -> _dirty becomes True, closeEvent Cancel blocks close
    win2._on_target_bank_name_changed("FAVORITE04.STY", "EditedBank")
    assert win2._dirty is True

    class _FakeBox:
        Icon = QMessageBox.Icon
        ButtonRole = QMessageBox.ButtonRole

        def __init__(self, choice: str) -> None:
            self._choice = choice
            self._btns: dict = {}

        def setWindowTitle(self, _t: str) -> None: ...
        def setText(self, _t: str) -> None: ...
        def setIcon(self, _i: object) -> None: ...
        def addButton(self, text: str, _role: object) -> object:
            obj = object()
            self._btns[text] = obj
            return obj
        def setDefaultButton(self, _b: object) -> None: ...
        def exec(self) -> int:
            return 0
        def clickedButton(self) -> object:
            return self._btns[self._choice]

    def _make_fake(choice: str):
        class _Bound(_FakeBox):
            def __init__(self, _p=None) -> None:
                super().__init__(choice)
        return _Bound

    monkeypatch.setattr("set_builder.main_window.QMessageBox", _make_fake("ביטול"))
    ev_cancel = QCloseEvent()
    win2.closeEvent(ev_cancel)
    assert ev_cancel.isAccepted() is False

    monkeypatch.setattr("set_builder.main_window.QMessageBox", _make_fake("צא בלי לשמור"))
    ev_discard = QCloseEvent()
    win2.closeEvent(ev_discard)
    assert ev_discard.isAccepted() is True

    win._dirty = False
    win.close()
    app.processEvents()


def test_base_set_clear_bank_collision_resolve_and_perf_picker() -> None:
    from PyQt6.QtWidgets import QPushButton
    from set_builder.perf_picker_dialog import PerfPickerDialog

    app = _ensure_qapp()
    win = SetBuilderMvpWindow()
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")

    # 1. Base Set: selects all items & inherits bank names
    win._on_set_base_set("NEWNAME")
    total_items = sum(len(v) for v in win._source_items["NEWNAME"].values())
    assert len(win._selections) == total_items
    assert win._target_bank_names.get("FAVORITE01.STY") == "Freilach"

    # 2. Clear entire bank in Final Set
    final = win._organ_preview
    final.select_kind("style")
    final.select_bank("FAVORITE01.STY")
    assert final._props_panel._remove_btn.isHidden() is False
    assert "רוקן בנק" in final._props_panel._remove_btn.text()
    final._props_panel._on_remove_item()
    assert not any(
        k[1] == "style" and e.dst_bank == "FAVORITE01.STY" for k, e in win._selections.items()
    )

    # 3. Collision resolution: put two items on FAVORITE01.STY slot 0, remove one via _collision_box
    win._on_source_item_action("NEWNAME", "style", 0, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    win._on_source_item_action("NEWNAME", "style", 1, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    final.select_bank("FAVORITE01.STY")
    final.select_page(0)
    final._on_slot_clicked(0)
    assert final._props_panel._collision_box.isHidden() is False
    rm_btns = final._props_panel._collision_box.findChildren(QPushButton)
    assert len(rm_btns) == 2
    rm_btns[0].click()
    assert final._props_panel._collision_box.isHidden() is True

    # 4. PerfPickerDialog + STS override & revert
    dlg = PerfPickerDialog("STS2", final._props_panel._perf_tabs_data)
    assert dlg._tabs.count() == 2  # "הסט הסופי" + "NEWNAME"
    dlg._tabs.setCurrentIndex(1)
    dlg._tabs_widgets[1][1].select_bank("BANK01.PRF")
    dlg._accept_selected()
    assert dlg.chosen_perf_ref is not None
    assert dlg.revert_to_default is False

    dlg._revert_default()
    assert dlg.chosen_perf_ref is None
    assert dlg.revert_to_default is True

    win._dirty = False
    win.close()
    app.processEvents()


def test_followups_collision_guard_multi_copy_breakdown_and_autosave(tmp_path: Path) -> None:
    from PyQt6.QtCore import Qt

    app = _ensure_qapp()
    autosave_file = tmp_path / "recovery.korgproj"
    win = SetBuilderMvpWindow(autosave_path=autosave_file, enable_autosave=True)
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")

    src = win._source_previews["NEWNAME"]
    final = win._organ_preview

    # 1. Dragging/swapping a target item to an empty slot must not crash & empty slot renders cleanly
    win._on_source_item_action("NEWNAME", "style", 0, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    win._on_target_slots_swapped("style", "FAVORITE01.STY", 0, 3)
    assert win._selections[("NEWNAME", "style", 0)].dst_slot == 3
    final._on_slot_clicked(0)  # empty slot after move

    # 2. Collision guard: occupied bank/slot disables copy button with explanation
    src.select_kind("style")
    src.select_bank("FAVORITE01.STY")
    src.select_page(0)
    win._on_source_item_action("NEWNAME", "style", 1, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    src._on_slot_clicked(2)
    src._props_panel._cb_dst_bank.setCurrentIndex(0)  # FAVORITE01.STY
    src._props_panel._cb_dst_page.setCurrentIndex(0)
    src._props_panel._cb_dst_pos.setCurrentIndex(0)  # slot 0 occupied by item 1
    assert src._props_panel._src_add_btn.isEnabled() is False
    assert "התנגשות" in src._props_panel._src_add_btn.text()

    # Bank focus disables partially occupied bank in destination combo
    src.select_bank("FAVORITE01.STY")
    bank_model = src._props_panel._cb_dst_bank.model()
    assert not (bank_model.item(0).flags() & Qt.ItemFlag.ItemIsEnabled)

    # 3. Multi-select hides single copy button & supports keep_pos vs fill_free
    src._multi_select_mode = True
    src._on_slot_clicked(4)
    src._on_slot_clicked(5)
    assert src._props_panel._src_multi_box.isHidden() is False
    assert src._props_panel._src_add_btn.isHidden() is True
    src._multi_select_mode = False
    src.clear_multi_selection()

    # 4. Custom STS dot & Style raw accompaniment + STS breakdown
    win._on_source_item_sts_changed("NEWNAME", "style", 0, ("STS1",))
    final.select_kind("style")
    final.select_bank("FAVORITE01.STY")
    final.select_page(0)
    final._on_slot_clicked(3)
    assert final._slot_extras[3][2].isHidden() is False  # custom_sts_dot visible for partial STS
    body_html = final._props_panel._body_lbl.text()
    assert "ללא STS" in body_html
    assert "פירוט STS ומשקלים" not in body_html
    assert "סאונדים בשימוש" not in body_html

    # 5. Autosave writes recovery file when dirty, preserves on forced exit, clears on explicit save
    win._write_autosave()
    assert autosave_file.is_file()
    win2 = SetBuilderMvpWindow(autosave_path=autosave_file, enable_autosave=False)
    win2.load_project_file(autosave_file, async_load=False, is_recovery=True)
    assert ("NEWNAME", "style", 0) in win2._selections
    assert win2._project_path is None
    assert win2._dirty is True

    proj_path = tmp_path / "saved.korgproj"
    win.save_project_file(proj_path)
    assert not autosave_file.is_file()

    win._dirty = False
    win.close()
    win2._dirty = False
    win2.close()
    app.processEvents()


def test_set_browser_dialog_import_and_export_progress(tmp_path: Path) -> None:
    from set_builder.set_browser_dialog import SetBrowserDialog

    app = _ensure_qapp()
    s1 = tmp_path / "Alpha.SET"
    s2 = tmp_path / "Beta.SET"
    other = tmp_path / "Folder"
    s1.mkdir()
    s2.mkdir()
    other.mkdir()

    imp = SetBrowserDialog(mode="import", start_dir=tmp_path)
    assert imp.windowTitle() == "ייבוא סטים (.SET)"
    imp._on_select_all_sets()
    chosen = imp.selected_sets()
    assert set(chosen) == {s1.resolve(), s2.resolve()}
    imp.close()

    exp = SetBrowserDialog(mode="export", start_dir=tmp_path, default_export_name="MyOut.SET")
    assert exp.windowTitle() == "ייצוא ובניית סט (.SET)"
    assert exp.export_target_path() == tmp_path.resolve() / "MyOut.SET"
    exp.set_build_progress(50, 100, "מעבד מקצבים...")
    assert exp._progress_bar.value() == 50
    assert "מעבד מקצבים" in exp._progress_lbl.text()
    exp.close()
    app.processEvents()


def test_batch_sts_mask_and_override_page_and_bank(tmp_path: Path) -> None:
    app = _ensure_qapp()
    win = SetBuilderMvpWindow(autosave_path=tmp_path / "autosave.korgproj", enable_autosave=False)
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")
    win._on_set_base_set("NEWNAME")

    final = win._organ_preview
    pp = final._props_panel
    card = pp._sts_card
    final.select_kind("style")
    final.select_bank("FAVORITE01.STY")
    final.select_page(0)

    # Page scope: STS batch card is visible and both mask & override sections are shown
    assert card.isHidden() is False
    assert card._batch_mask_widget.isHidden() is False
    assert card._ov_widget.isHidden() is False

    page_keys = [
        k for k, e in win._selections.items()
        if k[1] == "style" and e.dst_bank == "FAVORITE01.STY" and 0 <= e.dst_slot < 8
    ]
    assert len(page_keys) > 0

    # Turn off STS3 & STS4 for the whole page
    card._batch_sts_pills[2].setChecked(False)
    card._batch_sts_pills[3].setChecked(False)
    card._on_apply_batch_mask()
    for k in page_keys:
        assert win._selections[k].sts_mask == ("STS1", "STS2")

    # Bank scope: apply STS1 override from first available Perf, then reset all
    final.select_bank("FAVORITE01.STY")
    assert card.isHidden() is False
    bank_keys = [
        k for k, e in win._selections.items()
        if k[1] == "style" and e.dst_bank == "FAVORITE01.STY"
    ]
    first_perf = win._source_items["NEWNAME"]["perf"][0]
    perf_ref = ("NEWNAME", first_perf.bank_file.upper(), first_perf.slot_index)
    final._on_props_batch_sts_override_requested("STS1", perf_ref)
    for k in bank_keys:
        e = win._selections[k]
        if not e.item.format_name or e.item.format_name == "PerfV1.0":
            assert e.sts_overrides.get("STS1") == perf_ref

    final._on_props_batch_sts_override_requested("STS1", None)
    for k in bank_keys:
        assert "STS1" not in win._selections[k].sts_overrides

    win._dirty = False
    win.close()
    app.processEvents()


def test_remove_set_keep_auto_cleanup_and_remove_all(tmp_path: Path) -> None:
    app = _ensure_qapp()
    win = SetBuilderMvpWindow(autosave_path=tmp_path / "autosave.korgproj", enable_autosave=False)
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")
    assert win._tabs.count() == 2

    # Copy one style and add an STS override referencing NEWNAME
    win._on_source_item_action("NEWNAME", "style", 0, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    sel_key = next(iter(win._selections))
    first_perf = win._source_items["NEWNAME"]["perf"][0]
    win._selections[sel_key].sts_overrides["STS1"] = ("NEWNAME", first_perf.bank_file.upper(), first_perf.slot_index)

    # 1. Remove with mode="keep": tab disappears, items & source_dir stay for export
    assert win.remove_set("NEWNAME", mode="keep") is True
    assert win._tabs.count() == 1
    assert "NEWNAME" not in win._source_previews
    assert "NEWNAME" in win._hidden_source_sets
    assert "NEWNAME" in win._source_dirs
    assert len(win._selections) == 1
    assert "מוסתרים לייצוא" in win._sources_lbl.text()

    # Removing the last copied item auto-cleans the hidden set reference
    win._on_target_item_removed("style", 0)
    assert "NEWNAME" not in win._hidden_source_sets
    assert "NEWNAME" not in win._source_dirs

    # 2. Re-add, copy item, then remove with mode="remove_all": everything cleared
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")
    win._on_source_item_action("NEWNAME", "style", 0, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    assert win.remove_set("NEWNAME", mode="remove_all") is True
    assert win._tabs.count() == 1
    assert len(win._selections) == 0
    assert "NEWNAME" not in win._source_dirs
    assert "NEWNAME" not in win._source_previews

    win._dirty = False
    win.close()
    app.processEvents()


def test_weighted_export_progress_monotonic_with_pcm_phase(tmp_path: Path) -> None:
    from korg_pa.editor import ImportStylesOp, commit_edit_session
    from korg_pa.performance import parse_sty_performances

    src_stys = parse_sty_performances(SETS_ROOT / "NEWNAME.SET" / "STYLE" / "FAVORITE01.STY")
    st = src_stys[0]
    events = []
    out_dir = tmp_path / "prog_out.SET"
    commit_edit_session(
        None,
        [ImportStylesOp(SETS_ROOT / "NEWNAME.SET", ((st.source_file, st.slot_index),), (("USER01.STY", 0),))],
        out_dir,
        progress_cb=lambda cur, tot, msg: events.append((cur / max(1, tot), msg)),
    )
    assert len(events) >= 4
    pcts = [p for p, _ in events]
    assert pcts == sorted(pcts), f"Progress must be monotonic: {events}"
    assert pcts[0] < 0.2
    assert pcts[-1] == 1.0
    msgs = " | ".join(m for _, m in events)
    assert "PCM" in msgs


def test_undo_redo_editing_and_reset_on_remove_set(tmp_path: Path) -> None:
    app = _ensure_qapp()
    win = SetBuilderMvpWindow(autosave_path=tmp_path / "autosave.korgproj", enable_autosave=False)
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")

    # Initial empty state has nothing to undo/redo
    assert win.undo() is False
    assert win.redo() is False

    # 1. Add style -> 2. Rename -> 3. Tempo override -> 4. STS mask change
    win._on_source_item_action("NEWNAME", "style", 0, "FAVORITE01.STY", 0, ("STS1", "STS2", "STS3", "STS4"), True)
    sel_key = next(iter(win._selections))
    win._on_target_item_renamed("style", 0, "MyRenamed")
    win._on_target_tempo_changed(0, 145)
    win._on_target_item_sts_changed("style", 0, ("STS1", "STS3"))

    # Undo STS mask
    assert win.undo() is True
    assert win._selections[sel_key].sts_mask == ("STS1", "STS2", "STS3", "STS4")
    # Undo tempo override
    assert win.undo() is True
    assert win._selections[sel_key].tempo_override is None
    # Undo rename
    assert win.undo() is True
    assert win._selections[sel_key].custom_name is None
    # Undo add
    assert win.undo() is True
    assert len(win._selections) == 0
    assert win.undo() is False

    # Redo add + rename
    assert win.redo() is True
    assert sel_key in win._selections
    assert win.redo() is True
    assert win._selections[sel_key].custom_name == "MyRenamed"

    # New edit after undo clears redo stack
    win._on_target_bank_name_changed("FAVORITE01.STY", "CustomFav1")
    assert win.redo() is False
    assert win.undo() is True
    assert "FAVORITE01.STY" not in win._target_bank_names

    # Removing source set with remove_all resets undo history (no dangling refs)
    assert win.remove_set("NEWNAME", mode="remove_all") is True
    assert win.undo() is False
    assert win.redo() is False

    win._dirty = False
    win.close()
    app.processEvents()
