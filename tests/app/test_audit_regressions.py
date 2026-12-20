"""Headless PyQt6 regression tests for Wave 2/3 app audit fixes (#1, #6, #7, #9, #10, #12, #13, #14, #20)."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QApplication, QMessageBox
import pytest

import set_builder.main_window as mw_mod
import set_builder.models as models_mod
import set_builder.set_browser_dialog as sbd_mod
import set_builder.window_build as wb_mod
import set_builder.worker as worker_mod
from set_builder.main_window import SetBuilderMvpWindow
from set_builder.models import BuilderItem, SelectedEntry
from set_builder.organ_preview import OrganPreviewWidget, PreviewSlotInfo
from set_builder.perf_picker_dialog import PerfPickerDialog
from set_builder.set_browser_dialog import SetBrowserDialog
from set_builder.worker import BuildWorker

_APP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _APP
    inst = QApplication.instance()
    if inst is None:
        _APP = QApplication([])
        return _APP
    return inst  # type: ignore[return-value]


def _make_window(tmp_path: Path, autosave_path: Path | None = None) -> SetBuilderMvpWindow:
    _ensure_qapp()
    return SetBuilderMvpWindow(
        autosave_path=autosave_path or (tmp_path / "autosave.korgproj"),
        enable_autosave=False,
    )


def _close_window(win: SetBuilderMvpWindow) -> None:
    app = _ensure_qapp()
    win._dirty = False
    win.close()
    app.processEvents()


def _make_builder_item(
    kind: str,
    set_name: str,
    bank_file: str,
    slot_index: int,
    name: str,
    *,
    format_name: str = "PerfV1.0",
) -> BuilderItem:
    return BuilderItem(
        kind=kind,
        set_name=set_name,
        set_dir=Path(f"/fake/{set_name}.SET"),
        bank_file=bank_file,
        bank_label=bank_file,
        slot_index=slot_index,
        page_label=f"P{(slot_index // 8) + 1}",
        pos_num=(slot_index % 8) + 1,
        name=name,
        raw_bytes=0,
        pcm_hashes={},
        sound_keys=set(),
        dk_keys=set(),
        format_name=format_name,
    )


# ---------------------------------------------------------------------------
# #1: DEFAULT_OUT_SET single source of truth in set_builder.models
# ---------------------------------------------------------------------------


def test_default_out_set_imported_from_models() -> None:
    assert models_mod.DEFAULT_OUT_SET == models_mod.DEFAULT_SETS_ROOT / "סופי.SET"
    assert wb_mod.DEFAULT_OUT_SET is models_mod.DEFAULT_OUT_SET
    assert mw_mod.DEFAULT_OUT_SET is models_mod.DEFAULT_OUT_SET


# ---------------------------------------------------------------------------
# #6: BuildWorker forwards rename/override verification args & redirects stdout
# ---------------------------------------------------------------------------


def test_build_worker_passes_verify_args_and_restores_stdout(tmp_path: Path, monkeypatch) -> None:
    _ensure_qapp()
    out_dir = tmp_path / "OUT.SET"
    src_a = tmp_path / "A.SET"
    src_b = tmp_path / "B.SET"
    src_a.mkdir()
    src_b.mkdir()

    captured_kwargs: dict = {}

    def _fake_commit(base_dir, pending_ops, out_dir, progress_cb=None):
        return SimpleNamespace(output_dir=out_dir)

    def _fake_verify(out_set, source_map, sets_root, style_ops, pad_ops, **kwargs):
        captured_kwargs.update(kwargs)
        print("VERIFY_LINE_CHECK")
        return False

    monkeypatch.setattr(worker_mod, "commit_edit_session", _fake_commit)
    monkeypatch.setattr(worker_mod, "apply_style_sts_overrides", lambda *_a, **_kw: None)
    monkeypatch.setattr(worker_mod, "write_favorite_bank_names", lambda *_a, **_kw: True)
    monkeypatch.setattr(worker_mod, "verify_built_set", _fake_verify)

    worker = BuildWorker(
        out_dir=out_dir,
        source_map={"A": src_a, "B": src_b},
        style_ops={"A": ([("FAVORITE01.STY", 0)], [("FAVORITE01.STY", 0)])},
        style_sts_masks={"A": [None]},
        perf_ops={"B": ([("BANK01.PRF", 1)], [("BANK02.PRF", 3)])},
        pad_ops={},
        style_renames=[("favorite01.sty", 0, "RenamedSty")],
        perf_renames=[("bank02.prf", 3, "RenamedPrf")],
        target_bank_names={"FAVORITE01.STY": "Simcha"},
        sts_overrides_by_perf_set={
            "B": [
                ("favorite01.sty", 0, "STS1", "BANK01.PRF", 1),
                ("FAVORITE01.STY", 0, "STS3", "BANK01.PRF", 2),
            ]
        },
    )
    reports: list[tuple[bool, str]] = []
    worker.finished_report.connect(lambda ok, msg: reports.append((ok, msg)))

    orig_stdout = sys.stdout
    worker.run()
    assert sys.stdout is orig_stdout
    assert captured_kwargs["expected_style_names"] == {("FAVORITE01.STY", 0): "RenamedSty"}
    assert captured_kwargs["expected_perf_names"] == {("BANK02.PRF", 3): "RenamedPrf"}
    assert captured_kwargs["sts_override_sections"] == {("FAVORITE01.STY", 0): {"STS1", "STS3"}}
    assert len(reports) == 1
    assert reports[0][0] is False
    assert "VERIFY_LINE_CHECK" in reports[0][1]

    # Error inside verify_built_set must still restore sys.stdout cleanly
    def _exploding_verify(*_a, **_kw):
        raise RuntimeError("verify exploded")

    monkeypatch.setattr(worker_mod, "verify_built_set", _exploding_verify)
    reports.clear()
    worker.run()
    assert sys.stdout is orig_stdout
    assert len(reports) == 1
    assert reports[0][0] is False
    assert "verify exploded" in reports[0][1]


# ---------------------------------------------------------------------------
# #7: _start_export_build blocks export overlapping any source directory
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("overlap_kind", ["equal", "inside", "contains"])
@pytest.mark.parametrize("with_dialog", [False, True])
def test_start_export_build_blocks_overlapping_source_dir(
    tmp_path: Path, monkeypatch, overlap_kind: str, with_dialog: bool
) -> None:
    win = _make_window(tmp_path)
    container = tmp_path / "Container.SET"
    src_dir = container / "Donor.SET"
    src_dir.mkdir(parents=True)
    win._source_dirs["Donor"] = src_dir

    if overlap_kind == "equal":
        out_dir = src_dir
    elif overlap_kind == "inside":
        out_dir = src_dir / "Nested.SET"
    else:
        out_dir = container

    worker_started = []

    class _FailIfCalledWorker:
        def __init__(self, *_a, **_kw) -> None:
            worker_started.append(True)

    monkeypatch.setattr(wb_mod, "BuildWorker", _FailIfCalledWorker)

    critical_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        wb_mod.QMessageBox,
        "critical",
        staticmethod(lambda _p, title, text: critical_calls.append((title, text))),
    )
    monkeypatch.setattr(
        sbd_mod.QMessageBox,
        "critical",
        staticmethod(lambda _p, title, text: critical_calls.append((title, text))),
    )

    dlg: SetBrowserDialog | None = None
    if with_dialog:
        dlg = SetBrowserDialog(mode="export", start_dir=tmp_path)
        dlg._building = True
        dlg._btn_primary.setEnabled(False)
        win._export_dialog = dlg

    win._start_export_build(out_dir)

    assert not worker_started
    assert win._worker is None
    assert len(critical_calls) == 1
    assert "Donor" in critical_calls[0][1]
    if dlg is not None:
        assert dlg._building is False
        assert dlg._btn_primary.isEnabled() is True
        dlg.close()

    _close_window(win)


# ---------------------------------------------------------------------------
# #9: _check_autosave_recovery handles corrupt autosave cleanly
# ---------------------------------------------------------------------------


def test_check_autosave_recovery_corrupt_file_shows_critical_and_clears(
    tmp_path: Path, monkeypatch
) -> None:
    autosave_file = tmp_path / "corrupt.korgproj"
    autosave_file.write_text("{not valid json!!!", encoding="utf-8")
    win = _make_window(tmp_path, autosave_path=autosave_file)

    critical_calls: list[tuple[str, str]] = []

    class _FakeRecoveryBox:
        Icon = QMessageBox.Icon
        ButtonRole = QMessageBox.ButtonRole
        critical = staticmethod(lambda _p, title, text: critical_calls.append((title, text)))

        def __init__(self, _parent=None) -> None:
            self._btns: dict[str, object] = {}

        def setWindowTitle(self, _t: str) -> None: ...
        def setText(self, _t: str) -> None: ...
        def setIcon(self, _i: object) -> None: ...

        def addButton(self, text: str, _role: object) -> object:
            btn = object()
            self._btns[text] = btn
            return btn

        def setDefaultButton(self, _b: object) -> None: ...
        def exec(self) -> int:
            return 0

        def clickedButton(self) -> object:
            return self._btns["שחזר עבודה"]

    monkeypatch.setattr(mw_mod, "QMessageBox", _FakeRecoveryBox)

    win._check_autosave_recovery()

    assert len(critical_calls) == 1
    assert not autosave_file.exists()
    _close_window(win)


# ---------------------------------------------------------------------------
# #10: closeEvent blocks mid-build & _on_build_finished waits before clearing
# ---------------------------------------------------------------------------


def test_close_event_blocks_running_build_and_finish_waits_worker(
    tmp_path: Path, monkeypatch
) -> None:
    win = _make_window(tmp_path)

    events: list[str] = []
    running_state = {"running": True}

    class _FakeWorker:
        def isRunning(self) -> bool:
            return running_state["running"]

        def wait(self, _ms: int = 0) -> bool:
            # _worker must still reference this instance when wait() is called
            assert win._worker is self
            events.append("wait")
            running_state["running"] = False
            return True

    fake_worker = _FakeWorker()
    win._worker = fake_worker  # type: ignore[assignment]

    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        mw_mod.QMessageBox,
        "warning",
        staticmethod(lambda _p, title, text: warnings.append((title, text))),
    )
    infos: list[tuple[str, str]] = []
    monkeypatch.setattr(
        wb_mod.QMessageBox,
        "information",
        staticmethod(lambda _p, title, text: infos.append((title, text))),
    )

    ev = QCloseEvent()
    win.closeEvent(ev)
    assert ev.isAccepted() is False
    assert len(warnings) == 1

    win._on_build_finished(True, "Build OK")
    assert events == ["wait"]
    assert win._worker is None
    assert len(infos) == 1

    _close_window(win)


# ---------------------------------------------------------------------------
# #12: _resolve_final_slots flags >320 overflow as blocking conflicts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "bank_file", "reloc_attr"),
    [
        ("perf", "BANK01.PRF", "_auto_relocate_perfs"),
        ("pad", "USER01.PAD", "_auto_relocate_pads"),
    ],
)
def test_resolve_final_slots_flags_overflow_above_320_even_with_auto_relocate(
    tmp_path: Path, kind: str, bank_file: str, reloc_attr: str
) -> None:
    win = _make_window(tmp_path)
    setattr(win, reloc_attr, True)

    for idx in range(321):
        it = _make_builder_item(kind, "BIG", bank_file, idx % 32, f"Item{idx}")
        win._selections[("BIG", kind, idx)] = SelectedEntry(
            item=it,
            dst_bank=bank_file,
            dst_slot=0,
        )

    resolved, conflicts = win._resolve_final_slots()
    assert len(resolved) == 321
    # First 320 fill every slot; 321st stays on (bank_file, 0) and collides with item 0
    assert conflicts == {("BIG", kind, 0), ("BIG", kind, 320)}

    win._recalculate_stats()
    assert win._btn_build.isEnabled() is False
    assert "התנגשויות יעד" in win._collision_btn.text()

    _close_window(win)


# ---------------------------------------------------------------------------
# #13: Multi-selecting 2+ target styles passes all PreviewSlotInfo to StsEditCard.sync_batch
# ---------------------------------------------------------------------------


def test_target_multi_select_passes_all_entries_to_sts_sync_batch() -> None:
    _ensure_qapp()
    preview = OrganPreviewWidget(mode="target")

    slots_map = {}
    for sl in range(3):
        slots_map[("FAVORITE01.STY", sl)] = [
            PreviewSlotInfo(
                item_index=sl,
                name=f"Sty{sl}",
                orig_name=f"Sty{sl}",
                source_set="SRC",
                source_loc=f"Fav 1 | P1 | {sl + 1}",
                pcm_hashes={},
                raw_mb=0.0,
                net_mb=0.0,
                sounds_summary="Factory",
                is_selected=True,
                dst_bank="FAVORITE01.STY",
                dst_slot=sl,
                sts_mask=("STS1", "STS2", "STS3", "STS4"),
                format_name="PerfV1.0",
            )
        ]

    preview.update_preview({"style": slots_map, "perf": {}, "pad": {}}, {})
    preview.select_kind("style")
    preview.select_bank("FAVORITE01.STY")
    preview.select_page(0)

    preview._on_slot_clicked(0, Qt.KeyboardModifier.NoModifier)
    preview._on_slot_clicked(2, Qt.KeyboardModifier.ControlModifier)
    preview._on_slot_clicked(1, Qt.KeyboardModifier.ControlModifier)

    assert preview.multi_selected_slots() == {0, 1, 2}
    pp = preview._props_panel
    assert [e.item_index for e in pp._multi_entries] == [0, 1, 2]
    assert pp._sts_card._is_batch is True
    assert [e.item_index for e in pp._sts_card._batch_entries] == [0, 1, 2]
    assert "3 נבחרים" in pp._sts_card._btn_apply_batch_mask.text()


# ---------------------------------------------------------------------------
# #14: _sync_perf_choices places final-tab Performances at target slot via 6-tuples
# ---------------------------------------------------------------------------


def test_sync_perf_choices_uses_target_slot_in_final_tab_and_returns_source_ref(
    tmp_path: Path,
) -> None:
    win = _make_window(tmp_path)
    perf_item = _make_builder_item("perf", "SET_A", "BANK01.PRF", 2, "LeadSynth", format_name="PerfV1.0")
    win._source_items["SET_A"] = {"style": [], "perf": [perf_item], "pad": []}
    win._selections[("SET_A", "perf", 0)] = SelectedEntry(
        item=perf_item,
        dst_bank="BANK04.PRF",
        dst_slot=19,
        custom_name="MyLead",
    )

    win._sync_perf_choices()
    tabs_data = win._organ_preview._props_panel._perf_tabs_data
    assert tabs_data[0][0] == "הסט הסופי"
    assert list(tabs_data[0][1]) == [
        ("SET_A", "BANK01.PRF", 2, "MyLead", "BANK04.PRF", 19)
    ]
    assert list(tabs_data[1][1]) == [
        ("SET_A", "BANK01.PRF", 2, "LeadSynth")
    ]

    dlg = PerfPickerDialog("STS1", tabs_data, current_override=("SET_A", "BANK01.PRF", 2))
    final_tab = dlg._tabs_widgets[0][1]
    assert ("BANK04.PRF", 19) in final_tab._by_slot
    assert ("BANK01.PRF", 2) not in final_tab._by_slot
    assert dlg._tabs.currentIndex() == 0
    assert final_tab._cur_bank == "BANK04.PRF"
    assert final_tab._cur_page == 2
    assert final_tab._selected_slot == 3

    dlg._accept_selected()
    assert dlg.chosen_perf_ref == ("SET_A", "BANK01.PRF", 2)
    dlg.close()

    _close_window(win)


# ---------------------------------------------------------------------------
# #20: SetBrowserDialog.selected_sets filters out non-.SET directories
# ---------------------------------------------------------------------------


def test_set_browser_dialog_selected_sets_filters_non_set_dirs(tmp_path: Path) -> None:
    _ensure_qapp()
    alpha = tmp_path / "Alpha.SET"
    beta = tmp_path / "Beta.set"
    plain_dir = tmp_path / "NotASet"
    alpha.mkdir()
    beta.mkdir()
    plain_dir.mkdir()
    (tmp_path / "readme.txt").write_text("hi", encoding="utf-8")

    dlg = SetBrowserDialog(mode="import", start_dir=tmp_path)
    for idx in range(dlg._dir_list.count()):
        item = dlg._dir_list.item(idx)
        assert item is not None
        item.setSelected(True)

    chosen = {p.resolve() for p in dlg.selected_sets()}
    assert chosen == {alpha.resolve(), beta.resolve()}
    assert plain_dir.resolve() not in chosen

    # Selecting only a non-.SET directory returns empty list
    dlg._dir_list.clearSelection()
    for idx in range(dlg._dir_list.count()):
        item = dlg._dir_list.item(idx)
        if item is not None and Path(str(item.data(Qt.ItemDataRole.UserRole))) == plain_dir:
            item.setSelected(True)
    assert dlg.selected_sets() == []

    dlg.close()
