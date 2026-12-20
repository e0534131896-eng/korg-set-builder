"""Reusable STS editing card (single-item override + batch page/bank/multi mask & override)."""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import tr
from .models import STS_SECTIONS
from .perf_picker_dialog import PerfChoice, PerfPickerDialog
from .properties_widgets import PreviewSlotInfo
from .theme import rtl_text


class StsEditCard(QFrame):
    """Dark studio card for STS Performance override and batch STS1-4 enable/disable."""

    single_override_changed = pyqtSignal(str, int, str, object)
    batch_mask_requested = pyqtSignal(tuple)
    batch_override_requested = pyqtSignal(str, object)

    def __init__(self, mode: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = mode
        self._perf_tabs_data: List[Tuple[str, List[PerfChoice]]] = []
        self._single_entry: Optional[PreviewSlotInfo] = None
        self._batch_entries: List[PreviewSlotInfo] = []
        self._is_batch = False
        self._scope_label = ""

        self.setStyleSheet("QFrame { background: #23262B; border: 1px solid #3A3F47; border-radius: 6px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        # --- Batch STS1-4 enable/disable section ---
        self._batch_mask_widget = QWidget()
        bm_lay = QVBoxLayout(self._batch_mask_widget)
        bm_lay.setContentsMargins(0, 0, 0, 0)
        bm_lay.setSpacing(5)
        bm_hdr = QLabel(rtl_text(tr("sts.batch_header")))
        bm_hdr.setStyleSheet("font-weight: 700; font-size: 11px; color: #9CA3AF; border: none;")
        bm_lay.addWidget(bm_hdr)

        pills_row = QHBoxLayout()
        pills_row.setContentsMargins(0, 0, 0, 0)
        pills_row.setSpacing(4)
        self._pills_host = QWidget()
        self._pills_host.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        pills_inner = QHBoxLayout(self._pills_host)
        pills_inner.setContentsMargins(0, 0, 0, 0)
        pills_inner.setSpacing(4)
        self._batch_sts_pills: List[QPushButton] = []
        for idx, sec in enumerate(STS_SECTIONS):
            btn = QPushButton(f"STS{idx + 1}")
            btn.setObjectName("stsPill")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pills_inner.addWidget(btn, stretch=1)
            self._batch_sts_pills.append(btn)
        pills_row.addWidget(self._pills_host, stretch=1)
        bm_lay.addLayout(pills_row)

        self._btn_apply_batch_mask = QPushButton(rtl_text(tr("sts.apply_mask")))
        self._btn_apply_batch_mask.setObjectName("accentBtn")
        self._btn_apply_batch_mask.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_apply_batch_mask.clicked.connect(self._on_apply_batch_mask)
        bm_lay.addWidget(self._btn_apply_batch_mask)
        self._batch_mask_widget.setVisible(False)
        lay.addWidget(self._batch_mask_widget)

        self._divider = QFrame()
        self._divider.setFixedHeight(1)
        self._divider.setStyleSheet("background: #3A3F47; border: none;")
        self._divider.setVisible(False)
        lay.addWidget(self._divider)

        # --- STS Performance override section (single & batch) ---
        self._ov_widget = QWidget()
        ov_lay = QVBoxLayout(self._ov_widget)
        ov_lay.setContentsMargins(0, 0, 0, 0)
        ov_lay.setSpacing(4)
        self._ov_hdr = QLabel(rtl_text(tr("sts.override_header")))
        self._ov_hdr.setStyleSheet("font-weight: 700; font-size: 11px; color: #9CA3AF; border: none;")
        ov_lay.addWidget(self._ov_hdr)
        ov_row = QHBoxLayout()
        ov_row.setContentsMargins(0, 0, 0, 0)
        ov_row.setSpacing(5)
        self._cb_sts_slot = QComboBox()
        self._cb_sts_slot.addItems(list(STS_SECTIONS))
        self._cb_sts_slot.setFixedWidth(68)
        self._cb_sts_slot.currentIndexChanged.connect(self._refresh_override_status)
        self._btn_pick_perf = QPushButton(rtl_text(tr("sts.pick_perf")))
        self._btn_pick_perf.setObjectName("accentBtn")
        self._btn_pick_perf.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_pick_perf.clicked.connect(self._on_open_perf_picker)
        self._btn_sts_reset = QPushButton(tr("common.reset"))
        self._btn_sts_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sts_reset.setToolTip(tr("sts.reset_tooltip"))
        self._btn_sts_reset.clicked.connect(self._on_override_reset)
        ov_row.addWidget(self._cb_sts_slot)
        ov_row.addWidget(self._btn_pick_perf, stretch=1)
        ov_row.addWidget(self._btn_sts_reset)
        ov_lay.addLayout(ov_row)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
        ov_lay.addWidget(self._status_lbl)
        lay.addWidget(self._ov_widget)

    def set_perf_choices(self, tabs_data: Sequence[Tuple[str, Sequence[PerfChoice]]]) -> None:
        self._perf_tabs_data = [(t, list(items)) for t, items in tabs_data]
        self._refresh_override_status()

    def get_batch_mask(self) -> Tuple[str, ...]:
        return tuple(
            sec for sec, btn in zip(STS_SECTIONS, self._batch_sts_pills) if btn.isChecked()
        )

    def sync_single(self, info: Optional[PreviewSlotInfo], is_style: bool) -> bool:
        self._is_batch = False
        self._batch_entries = []
        self._single_entry = info if is_style else None
        self._batch_mask_widget.setVisible(False)
        self._divider.setVisible(False)
        if not is_style or info is None:
            self._ov_widget.setVisible(False)
            self.setVisible(False)
            return False
        can_edit = self._mode == "target" or info.is_selected
        self._ov_widget.setVisible(can_edit)
        self.setVisible(can_edit)
        if not can_edit:
            return False
        self._ov_hdr.setText(rtl_text(tr("sts.override_header")))
        self._btn_pick_perf.setText(rtl_text(tr("sts.pick_perf")))
        self._btn_sts_reset.setText(tr("common.reset"))
        self._refresh_override_status()
        return True

    def sync_batch(self, entries: Sequence[PreviewSlotInfo], scope_label: str) -> bool:
        self._is_batch = True
        self._single_entry = None
        self._batch_entries = list(entries)
        self._scope_label = scope_label
        if self._mode != "target" or not self._batch_entries:
            self._batch_mask_widget.setVisible(False)
            self._divider.setVisible(False)
            self._ov_widget.setVisible(False)
            self.setVisible(False)
            return False
        self._batch_mask_widget.setVisible(True)
        self._divider.setVisible(True)
        self._ov_widget.setVisible(True)
        self.setVisible(True)

        # Pre-check each STS pill if all entries in scope currently have it active.
        for sec, btn in zip(STS_SECTIONS, self._batch_sts_pills):
            all_on = all(sec in e.sts_mask for e in self._batch_entries)
            btn.setChecked(all_on)
        self._btn_apply_batch_mask.setText(
            rtl_text(tr("sts.apply_mask_scope", scope=scope_label, count=len(self._batch_entries)))
        )
        self._ov_hdr.setText(rtl_text(tr("sts.override_header_scope", scope=scope_label)))
        self._btn_pick_perf.setText(rtl_text(tr("sts.pick_apply_all")))
        self._btn_sts_reset.setText(tr("sts.reset_all"))
        self._refresh_override_status()
        return True

    def _refresh_override_status(self) -> None:
        sec = self._cb_sts_slot.currentText() or "STS1"
        if self._is_batch:
            v1_entries = [e for e in self._batch_entries if not e.format_name or e.format_name == "PerfV1.0"]
            has_v1 = len(v1_entries) > 0
            ov_cnt = sum(1 for e in v1_entries if sec in e.sts_overrides)
            self._cb_sts_slot.setEnabled(has_v1)
            self._btn_pick_perf.setEnabled(has_v1 and bool(self._perf_tabs_data))
            self._btn_sts_reset.setEnabled(ov_cnt > 0)
            if not has_v1:
                self._status_lbl.setText(tr("sts.no_v1_in_selection"))
                self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
            elif not self._perf_tabs_data:
                self._status_lbl.setText(tr("sts.no_perfs_available"))
                self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
            elif ov_cnt > 0:
                self._status_lbl.setText(
                    tr("sts.batch_overridden", sec=sec, ov=ov_cnt, total=len(v1_entries))
                )
                self._status_lbl.setStyleSheet("font-size: 11px; color: #F59E0B; border: none; font-weight: 600;")
            else:
                self._status_lbl.setText(
                    tr("sts.batch_eligible", v1=len(v1_entries), total=len(self._batch_entries))
                )
                self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
            return

        info = self._single_entry
        if info is None:
            return
        is_v1 = not info.format_name or info.format_name == "PerfV1.0"
        self._cb_sts_slot.setEnabled(is_v1)
        self._btn_pick_perf.setEnabled(is_v1 and bool(self._perf_tabs_data))
        if not is_v1:
            self._btn_pick_perf.setToolTip(tr("sts.only_v1_tooltip"))
            self._btn_sts_reset.setEnabled(False)
            self._status_lbl.setText(tr("sts.only_v1_status"))
            self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
            return
        self._btn_pick_perf.setToolTip("")
        ov = info.sts_overrides.get(sec)
        self._btn_sts_reset.setEnabled(ov is not None)
        if ov is not None:
            ov_set, ov_bank, ov_slot = ov
            self._status_lbl.setText(
                tr("sts.custom_status", sec=sec, set=ov_set, bank=ov_bank, slot=ov_slot + 1)
            )
            self._status_lbl.setStyleSheet("font-size: 11px; color: #F59E0B; border: none; font-weight: 600;")
        elif not self._perf_tabs_data:
            self._status_lbl.setText(tr("sts.no_perfs_available"))
            self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
        else:
            cur_name = info.sts_names.get(sec, "---") or "---"
            self._status_lbl.setText(tr("sts.default_status", sec=sec, name=cur_name))
            self._status_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")

    def _on_apply_batch_mask(self) -> None:
        if self._is_batch and self._batch_entries:
            self.batch_mask_requested.emit(self.get_batch_mask())

    def _on_open_perf_picker(self) -> None:
        sec = self._cb_sts_slot.currentText() or "STS1"
        if self._is_batch:
            if not self._batch_entries:
                return
            dlg = PerfPickerDialog(sec, self._perf_tabs_data, current_override=None, parent=self)
            if dlg.exec():
                if dlg.revert_to_default:
                    self.batch_override_requested.emit(sec, None)
                elif dlg.chosen_perf_ref is not None:
                    self.batch_override_requested.emit(sec, dlg.chosen_perf_ref)
            return
        info = self._single_entry
        if info is None or (self._mode == "source" and not info.is_selected):
            return
        cur_ov = info.sts_overrides.get(sec)
        dlg = PerfPickerDialog(sec, self._perf_tabs_data, current_override=cur_ov, parent=self)
        if dlg.exec():
            if dlg.revert_to_default:
                self.single_override_changed.emit("style", info.item_index, sec, None)
            elif dlg.chosen_perf_ref is not None:
                self.single_override_changed.emit("style", info.item_index, sec, dlg.chosen_perf_ref)

    def _on_override_reset(self) -> None:
        sec = self._cb_sts_slot.currentText() or "STS1"
        if self._is_batch:
            if self._batch_entries:
                self.batch_override_requested.emit(sec, None)
            return
        info = self._single_entry
        if info is None or (self._mode == "source" and not info.is_selected):
            return
        self.single_override_changed.emit("style", info.item_index, sec, None)
