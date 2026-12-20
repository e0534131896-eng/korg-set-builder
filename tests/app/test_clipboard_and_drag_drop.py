"""Tests for multi-slot/page/bank drag-drop, hover-switch, clipboard, and duplicates."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

import set_builder.main_window as mw_mod
import set_builder.window_editing as editing_mod
from set_builder.main_window import SetBuilderMvpWindow

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"
_APP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _APP
    inst = QApplication.instance()
    if inst is None:
        _APP = QApplication([])
        return _APP
    return inst  # type: ignore[return-value]


def _setup_window_with_newname(tmp_path: Path) -> SetBuilderMvpWindow:
    _ensure_qapp()
    win = SetBuilderMvpWindow(autosave_path=tmp_path / "autosave.korgproj", enable_autosave=False)
    win.add_set_folder(SETS_ROOT / "NEWNAME.SET", set_name_hint="NEWNAME")
    return win


def test_target_drag_drop_multi_page_and_bank_with_names(tmp_path: Path, monkeypatch) -> None:
    win = _setup_window_with_newname(tmp_path)
    src = win._source_previews["NEWNAME"]
    final = win._organ_preview

    # Copy Fav 1 (named "Freilach") to Fav 1 in Final Set, and Fav 2 (named "G.Dance") to Fav 2.
    src.select_kind("style")
    src.select_bank("FAVORITE01.STY")
    src._props_panel._cb_dst_bank.setCurrentIndex(src._props_panel._cb_dst_bank.findData("FAVORITE01.STY"))
    src._props_panel._emit_source_action(True)
    src.select_bank("FAVORITE02.STY")
    src._props_panel._cb_dst_bank.setCurrentIndex(src._props_panel._cb_dst_bank.findData("FAVORITE02.STY"))
    src._props_panel._emit_source_action(True)

    assert win._target_bank_names["FAVORITE01.STY"] == "Freilach"
    assert win._target_bank_names["FAVORITE02.STY"] == "G.Dance"

    # 1. Hover-switch on bank button keeps multi-select intact.
    win._tabs.setCurrentWidget(final)
    final.select_kind("style")
    final.select_bank("FAVORITE01.STY")
    final.select_page(0)
    final._on_slot_clicked(0, Qt.KeyboardModifier.NoModifier)
    final._on_slot_clicked(2, Qt.KeyboardModifier.ControlModifier)
    assert final.multi_selected_slots() == {0, 2}

    # Find Fav 5 button and trigger hover switch.
    fav5_btn = next(btn for bf, _lbl, btn in final._bank_btns if bf == "FAVORITE05.STY")
    fav5_btn._on_hover_switch()
    assert final._current_bank["style"] == "FAVORITE05.STY"
    assert final.multi_selected_slots() == {0, 2}

    # 2. Drop multi-selected slots [0, 2] from Fav 1 onto Fav 5 P2 slot offset 1 -> slots 9 & 11.
    drag_slots = json.dumps(
        {"scope": "slots", "kind": "style", "src_bank": "FAVORITE01.STY", "src_page": 0, "slots": [0, 2]}
    )
    win._on_target_drag_dropped(drag_slots, "FAVORITE05.STY", 1, 1)
    resolved, _ = win._resolve_final_slots()
    assert ("FAVORITE05.STY", 9) in resolved.values()
    assert ("FAVORITE05.STY", 11) in resolved.values()

    # 3. Swap whole bank Fav 1 ("Freilach") <-> Fav 2 ("G.Dance") via collision dialog returning 'swap'.
    monkeypatch.setattr(editing_mod, "ask_collision_action", lambda *_a, **_kw: "swap")
    drag_bank = json.dumps({"scope": "bank", "kind": "style", "src_bank": "FAVORITE01.STY"})
    win._on_target_drag_dropped(drag_bank, "FAVORITE02.STY", 0, -1)
    assert win._target_bank_names["FAVORITE01.STY"] == "G.Dance"
    assert win._target_bank_names["FAVORITE02.STY"] == "Freilach"

    # 4. Move whole page (Fav 2 P1) to empty Fav 6 P3.
    drag_page = json.dumps({"scope": "page", "kind": "style", "src_bank": "FAVORITE02.STY", "src_page": 0})
    win._on_target_drag_dropped(drag_page, "FAVORITE06.STY", 2, -1)
    resolved, _ = win._resolve_final_slots()
    assert any(bf == "FAVORITE06.STY" and 16 <= sl < 24 for bf, sl in resolved.values())


def test_clipboard_copy_cut_paste_duplicates_and_project_roundtrip(tmp_path: Path, monkeypatch) -> None:
    win = _setup_window_with_newname(tmp_path)
    src = win._source_previews["NEWNAME"]
    final = win._organ_preview

    # Source Ctrl+C -> Final Ctrl+V on a Style slot.
    win._tabs.setCurrentWidget(src)
    src.select_kind("style")
    src.select_bank("FAVORITE01.STY")
    src.select_page(0)
    src._on_slot_clicked(0, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_copy()

    win._tabs.setCurrentWidget(final)
    final.select_kind("style")
    final.select_bank("FAVORITE03.STY")
    final.select_page(0)
    final._on_slot_clicked(1, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_paste()
    assert len(win._selections) == 1
    first_key = next(iter(win._selections))
    assert (win._selections[first_key].dst_bank, win._selections[first_key].dst_slot) == ("FAVORITE03.STY", 1)

    # Final Ctrl+C -> Ctrl+V creates a duplicate of the SAME source style at Fav 3 slot 4.
    final._on_slot_clicked(1, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_copy()
    final._on_slot_clicked(4, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_paste()
    assert len(win._selections) == 2
    dup_positions = {(e.dst_bank, e.dst_slot) for e in win._selections.values()}
    assert dup_positions == {("FAVORITE03.STY", 1), ("FAVORITE03.STY", 4)}

    # Final Ctrl+X -> Ctrl+V moves the duplicate without creating a third copy.
    final._on_slot_clicked(4, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_cut()
    final.select_bank("FAVORITE04.STY")
    final.select_page(1)
    final._on_slot_clicked(2, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_paste()
    assert len(win._selections) == 2
    positions_after_move = {(e.dst_bank, e.dst_slot) for e in win._selections.values()}
    assert positions_after_move == {("FAVORITE03.STY", 1), ("FAVORITE04.STY", 10)}

    # Collision cancel leaves selections unchanged.
    monkeypatch.setattr(editing_mod, "ask_collision_action", lambda *_a, **_kw: "cancel")
    final.select_bank("FAVORITE03.STY")
    final.select_page(0)
    final._on_slot_clicked(1, Qt.KeyboardModifier.NoModifier)
    win._on_shortcut_copy()
    win._on_shortcut_paste()
    assert len(win._selections) == 2

    # Save & reload preserves BOTH duplicate instances.
    proj_path = tmp_path / "dups.korgproj"
    from set_builder.project_io import save_builder_project

    save_builder_project(
        proj_path,
        win._source_dirs,
        win._selections,
        win._target_bank_names,
        True,
        True,
    )
    win2 = SetBuilderMvpWindow(autosave_path=tmp_path / "autosave2.korgproj", enable_autosave=False)
    win2.load_project_file(proj_path, async_load=False)
    assert len(win2._selections) == 2
    assert {(e.dst_bank, e.dst_slot) for e in win2._selections.values()} == {
        ("FAVORITE03.STY", 1),
        ("FAVORITE04.STY", 10),
    }

    # Verify build op collector handles 4-tuple duplicate keys cleanly.
    style_ops, style_masks, _perf_ops, _pad_ops = win2.collect_build_ops()
    assert len(style_ops["NEWNAME"][0]) == 2
    assert len(style_masks["NEWNAME"]) == 2
