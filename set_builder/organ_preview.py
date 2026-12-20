"""Pixel-faithful Korg Pa600 SELECT screen preview paired with PropertiesPanel."""

from __future__ import annotations

import json
from typing import Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import QMimeData, QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QDrag
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import tr
from .models import PAD_BANKS, PERF_BANKS, STS_SECTIONS, STYLE_BANKS
from .properties_panel import KindSlotsMap, PreviewSlotInfo, PropertiesPanel

__all__ = ["KindSlotsMap", "OrganPreviewWidget", "PreviewSlotInfo"]


from .organ_slot_widgets import _DRAG_MIME, _HOVER_SWITCH_MS, _DragDropButton, _SlotFrame

class OrganPreviewWidget(QWidget):
    """Retro Pa600 LCD screen preview with a side Properties/Copy Panel (target or source mode)."""

    item_renamed = pyqtSignal(str, int, str)
    item_removed = pyqtSignal(str, int)
    bank_removed = pyqtSignal(str, str)
    bank_name_changed = pyqtSignal(str, str)
    set_base_requested = pyqtSignal()
    target_item_sts_changed = pyqtSignal(str, int, tuple)
    target_item_sts_override_changed = pyqtSignal(str, int, str, object)
    target_slots_swapped = pyqtSignal(str, str, int, int)
    target_drag_dropped = pyqtSignal(str, str, int, int)
    target_page_removed = pyqtSignal(str, str, int)
    target_item_moved = pyqtSignal(str, int, str, int)
    target_pad_volume_changed = pyqtSignal(int, int)
    target_tempo_changed = pyqtSignal(int, int)
    target_tempo_reset = pyqtSignal(int)
    target_batch_tempo_applied = pyqtSignal(list, object)
    target_batch_sts_mask_applied = pyqtSignal(list, tuple)
    target_batch_sts_override_applied = pyqtSignal(list, str, object)

    source_bank_sts_action = pyqtSignal(str, str, str, tuple, bool)
    source_page_sts_action = pyqtSignal(str, str, int, str, int, tuple, bool)
    source_item_action = pyqtSignal(str, int, str, int, tuple, bool)
    source_item_sts_changed = pyqtSignal(str, int, tuple)
    source_item_sts_override_changed = pyqtSignal(str, int, str, object)
    source_multi_action = pyqtSignal(str, list, str, int, str)

    _KIND_CONFIG: Dict[str, Tuple[str, str, Sequence[Tuple[str, str]], int]] = {
        "style": ("common.kind.style", "STYLE SELECT", STYLE_BANKS, 5),
        "perf": ("common.kind.perf", "PERFORMANCE SELECT", PERF_BANKS, 5),
        "pad": ("common.kind.pad", "PAD SELECT", PAD_BANKS, 4),
    }

    def __init__(
        self,
        mode: str = "target",
        set_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mode = mode
        self._set_name = set_name
        self._current_kind = "style"
        self._current_bank: Dict[str, str] = {
            "style": STYLE_BANKS[0][0],
            "perf": PERF_BANKS[0][0],
            "pad": PAD_BANKS[0][0],
        }
        self._current_page: Dict[str, int] = {"style": 0, "perf": 0, "pad": 0}
        self._selected_slot: Optional[int] = 0
        self._multi_selected_slots: Set[int] = set()
        self._multi_select_mode: bool = False
        self._active_focus: str = "bank"
        self._slots_by_kind: Dict[str, KindSlotsMap] = {"style": {}, "perf": {}, "pad": {}}
        self._bank_names: Dict[str, str] = {}
        self._target_pcm_ref_count: Dict[bytes, int] = {}
        self._occupied_target_slots: Dict[str, Set[Tuple[str, int]]] = {}
        self._target_bank_names: Dict[str, str] = {}

        self._kind_btns: Dict[str, QPushButton] = {}
        self._bank_btns: List[Tuple[str, str, QPushButton]] = []
        self._page_btns: List[QPushButton] = []
        self._slot_frames: List[Tuple[QFrame, QLabel]] = []
        self._slot_extras: List[Tuple[QLabel, List[QLabel]]] = []
        self._sts_bar_btns: List[QPushButton] = []
        self._multi_toggle_btn: Optional[QPushButton] = None

        self._init_ui()
        self._rebuild_bank_and_page_bars()
        self._refresh_view()

    def _init_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(12)

        self._props_panel = PropertiesPanel(mode=self._mode, set_name=self._set_name)
        self._props_panel.item_renamed.connect(self.item_renamed)
        self._props_panel.item_removed.connect(self.item_removed)
        self._props_panel.bank_removed.connect(self.bank_removed)
        self._props_panel.bank_name_changed.connect(self.bank_name_changed)
        self._props_panel.set_base_requested.connect(self.set_base_requested)
        self._props_panel.source_bank_sts_action.connect(self.source_bank_sts_action)
        self._props_panel.source_page_sts_action.connect(self.source_page_sts_action)
        self._props_panel.source_item_action.connect(self.source_item_action)
        if self._mode == "source":
            self._props_panel.item_sts_changed.connect(self.source_item_sts_changed)
            self._props_panel.item_sts_override_changed.connect(self.source_item_sts_override_changed)
            if hasattr(self._props_panel, "source_multi_copy_requested"):
                self._props_panel.source_multi_copy_requested.connect(self._on_props_multi_copy_requested)
        else:
            self._props_panel.item_sts_changed.connect(self.target_item_sts_changed)
            self._props_panel.item_sts_override_changed.connect(self.target_item_sts_override_changed)
            self._props_panel.target_page_removed.connect(self.target_page_removed)
            self._props_panel.target_item_moved.connect(self.target_item_moved)
            self._props_panel.target_pad_volume_changed.connect(self.target_pad_volume_changed)
            self._props_panel.target_tempo_changed.connect(self.target_tempo_changed)
            self._props_panel.target_tempo_reset.connect(self.target_tempo_reset)
            self._props_panel.target_batch_tempo_requested.connect(self._on_props_batch_tempo_requested)
            self._props_panel.target_batch_sts_mask_requested.connect(self._on_props_batch_sts_mask_requested)
            self._props_panel.target_batch_sts_override_requested.connect(self._on_props_batch_sts_override_requested)
        outer.addWidget(self._props_panel)

        lcd_wrap = QWidget()
        lcd_wrap_lay = QVBoxLayout(lcd_wrap)
        lcd_wrap_lay.setContentsMargins(0, 0, 0, 0)
        lcd_wrap_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        bezel = QFrame()
        bezel.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        bezel.setObjectName("pa600Bezel")
        bezel.setFixedSize(850, 520)
        bezel.setStyleSheet(
            "QFrame#pa600Bezel { background: #1A1D21; border: 4px solid #3A3F47; border-radius: 8px; }"
        )
        bezel_layout = QVBoxLayout(bezel)
        bezel_layout.setContentsMargins(8, 8, 8, 8)
        bezel_layout.setSpacing(0)

        lcd = QFrame()
        lcd.setObjectName("pa600Lcd")
        lcd.setStyleSheet("QFrame#pa600Lcd { background: #C5C5C7; border: 1px solid #525254; }")
        lcd_layout = QVBoxLayout(lcd)
        lcd_layout.setContentsMargins(0, 0, 0, 0)
        lcd_layout.setSpacing(0)

        header_bar = QFrame()
        header_bar.setFixedHeight(32)
        header_bar.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0693C4, stop:1 #02729C); "
            "border-bottom: 1px solid #015D8E; }"
        )
        hdr_lay = QHBoxLayout(header_bar)
        hdr_lay.setContentsMargins(8, 2, 4, 2)
        hdr_lay.setSpacing(6)

        self._header_lbl = QLabel("STYLE SELECT")
        self._header_lbl.setStyleSheet(
            "color: #FFFFFF; font-family: Tahoma, 'Segoe UI'; font-size: 14px; font-weight: bold; "
            "border: none; background: transparent;"
        )
        hdr_lay.addWidget(self._header_lbl)
        hdr_lay.addStretch()

        arrow_box = QLabel("▼")
        arrow_box.setFixedSize(46, 22)
        arrow_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        arrow_box.setStyleSheet(
            "background: #CDCDCF; color: #3F3F41; font-size: 10px; "
            "border-top: 1px solid #EFEFEF; border-left: 1px solid #EFEFEF; "
            "border-right: 1px solid #68686A; border-bottom: 1px solid #68686A; border-radius: 2px;"
        )
        hdr_lay.addWidget(arrow_box)
        lcd_layout.addWidget(header_bar)

        tab_strip = QFrame()
        tab_strip.setFixedHeight(29)
        tab_strip.setStyleSheet("QFrame { background: #C5C5C7; border: none; }")
        kind_bar = QHBoxLayout(tab_strip)
        kind_bar.setContentsMargins(4, 3, 6, 0)
        kind_bar.setSpacing(2)
        for kind, (title_key, _, _, _) in self._KIND_CONFIG.items():
            btn = QPushButton(tr(title_key))
            btn.setCheckable(True)
            btn.setChecked(kind == self._current_kind)
            btn.setFixedHeight(26)
            btn.setStyleSheet(
                "QPushButton { padding: 2px 14px; border: 1px solid #68686A; border-bottom: none; "
                "border-top-left-radius: 4px; border-top-right-radius: 4px; "
                "background: #D2D2D4; color: #1E1E20; font-family: Tahoma, 'Segoe UI'; font-size: 12px; font-weight: bold; }"
                "QPushButton:checked { background: #006E96; color: #FFFFFF; border-color: #015D8E; }"
            )
            btn.clicked.connect(lambda _c, k=kind: self.select_kind(k))
            self._kind_btns[kind] = btn
            kind_bar.addWidget(btn)
        kind_bar.addStretch()
        if self._mode == "source":
            self._multi_toggle_btn = QPushButton(tr("organ.multi_select"))
            self._multi_toggle_btn.setCheckable(True)
            self._multi_toggle_btn.setFixedHeight(23)
            self._multi_toggle_btn.setToolTip(tr("organ.multi_select_tooltip"))
            self._multi_toggle_btn.setStyleSheet(
                "QPushButton { padding: 1px 10px; border: 1px solid #68686A; border-radius: 3px; "
                "background: #E2E2E4; color: #1E1E20; font-family: Tahoma, 'Segoe UI'; font-size: 11px; font-weight: bold; }"
                "QPushButton:checked { background: #7C3AED; color: #FFFFFF; border-color: #5B21B6; }"
            )
            self._multi_toggle_btn.toggled.connect(self._on_multi_toggle)
            kind_bar.addWidget(self._multi_toggle_btn)
        lcd_layout.addWidget(tab_strip)

        body = QWidget()
        body.setStyleSheet("background: #C5C5C7;")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(4, 2, 4, 4)
        body_layout.setSpacing(4)

        self._left_bank_host = QWidget()
        self._left_bank_col = QVBoxLayout(self._left_bank_host)
        self._left_bank_col.setContentsMargins(0, 0, 0, 0)
        self._left_bank_col.setSpacing(2)
        self._left_bank_host.setFixedWidth(114)
        body_layout.addWidget(self._left_bank_host)

        center_box = QWidget()
        center_layout = QVBoxLayout(center_box)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(4)

        grid_frame = QFrame()
        grid_frame.setStyleSheet("QFrame { background: #015D8E; border: 1px solid #015D8E; }")
        slots_grid = QGridLayout(grid_frame)
        slots_grid.setContentsMargins(0, 0, 0, 0)
        slots_grid.setSpacing(1)

        for idx in range(8):
            frame = _SlotFrame(idx, self)
            frame.setCursor(Qt.CursorShape.PointingHandCursor)
            vbox = QVBoxLayout(frame)
            vbox.setContentsMargins(6, 3, 6, 3)
            vbox.setSpacing(1)

            top_row = QHBoxLayout()
            top_row.setContentsMargins(0, 0, 0, 0)
            top_row.addStretch()
            lbl_num = QLabel(f"{idx + 1:02d}")
            lbl_num.setStyleSheet(
                "color: #9CA3AF; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                "border: none; background: transparent;"
            )
            top_row.addWidget(lbl_num)
            vbox.addLayout(top_row)

            lbl_name = QLabel("")
            lbl_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_name.setWordWrap(True)
            vbox.addStretch()
            vbox.addWidget(lbl_name)
            vbox.addStretch()

            bot_row = QHBoxLayout()
            bot_row.setContentsMargins(0, 0, 0, 0)
            bot_row.setSpacing(3)
            sts_dots: List[QLabel] = []
            for _s in range(4):
                dot = QLabel()
                dot.setFixedSize(6, 6)
                dot.setVisible(False)
                bot_row.addWidget(dot)
                sts_dots.append(dot)
            custom_sts_dot = QLabel()
            custom_sts_dot.setFixedSize(8, 8)
            custom_sts_dot.setVisible(False)
            bot_row.addWidget(custom_sts_dot)
            bot_row.addStretch()
            vbox.addLayout(bot_row)

            slots_grid.addWidget(frame, idx % 4, idx // 4)
            self._slot_frames.append((frame, lbl_name))
            self._slot_extras.append((lbl_num, sts_dots, custom_sts_dot))

        center_layout.addWidget(grid_frame, stretch=1)

        self._page_bar_host = QWidget()
        self._page_bar_host.setFixedHeight(40)
        self._page_bar = QHBoxLayout(self._page_bar_host)
        self._page_bar.setContentsMargins(0, 0, 0, 0)
        self._page_bar.setSpacing(3)
        center_layout.addWidget(self._page_bar_host)

        body_layout.addWidget(center_box, stretch=1)

        self._right_bank_host = QWidget()
        self._right_bank_col = QVBoxLayout(self._right_bank_host)
        self._right_bank_col.setContentsMargins(0, 0, 0, 0)
        self._right_bank_col.setSpacing(2)
        self._right_bank_host.setFixedWidth(114)
        body_layout.addWidget(self._right_bank_host)

        lcd_layout.addWidget(body, stretch=1)
        bezel_layout.addWidget(lcd, stretch=1)
        lcd_wrap_lay.addWidget(bezel)

        self._sts_bar_host = QFrame()
        self._sts_bar_host.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._sts_bar_host.setFixedWidth(850)
        self._sts_bar_host.setFixedHeight(56)
        self._sts_bar_host.setStyleSheet(
            "QFrame { background: #1A1D21; border: 2px solid #3A3F47; border-radius: 6px; }"
        )
        sts_lay = QHBoxLayout(self._sts_bar_host)
        sts_lay.setContentsMargins(10, 5, 10, 5)
        sts_lay.setSpacing(8)
        for idx, sec in enumerate(STS_SECTIONS):
            btn = QPushButton(f"{sec}\n---")
            btn.setCheckable(True)
            btn.setFixedHeight(42)
            btn.clicked.connect(lambda _c, s_idx=idx: self._on_sts_bar_clicked(s_idx))
            sts_lay.addWidget(btn, stretch=1)
            self._sts_bar_btns.append(btn)
        lcd_wrap_lay.addWidget(self._sts_bar_host)

        outer.addWidget(lcd_wrap, stretch=1)

    def _abs_slot(self, slot_offset: int) -> int:
        cur_page = self._current_page[self._current_kind]
        return cur_page * 8 + slot_offset

    def _is_slot_occupied(self, slot_offset: int) -> bool:
        kind = self._current_kind
        cur_bank = self._current_bank[kind]
        abs_slot = self._abs_slot(slot_offset)
        return len(self._slots_by_kind.get(kind, {}).get((cur_bank, abs_slot), [])) > 0

    def multi_selected_slots(self) -> Set[int]:
        return set(self._multi_selected_slots)

    def multi_selected_item_indices(self) -> List[int]:
        kind = self._current_kind
        cur_bank = self._current_bank[kind]
        slots_map = self._slots_by_kind.get(kind, {})
        indices: List[int] = []
        for sl in sorted(self._multi_selected_slots):
            entries = slots_map.get((cur_bank, sl), [])
            if len(entries) == 1:
                indices.append(entries[0].item_index)
        return indices

    def clear_multi_selection(self) -> None:
        self._multi_selected_slots.clear()
        self._refresh_view()

    def _on_multi_toggle(self, checked: bool) -> None:
        self._multi_select_mode = checked

    def _on_props_multi_copy_requested(
        self, dst_bank: str = "", dst_page: int = 0, placement_mode: str = "fill_free"
    ) -> None:
        indices = self.multi_selected_item_indices()
        if indices:
            self.source_multi_action.emit(self._current_kind, indices, dst_bank, dst_page, placement_mode)

    def _current_target_batch_style_indices(self) -> List[int]:
        if self._mode != "target" or self._current_kind != "style":
            return []
        slots_map = self._slots_by_kind.get("style", {})
        cur_bank = self._current_bank["style"]
        indices: List[int] = []
        if len(self._multi_selected_slots) > 1:
            indices = self.multi_selected_item_indices()
        elif self._active_focus == "page":
            base = self._current_page["style"] * 8
            for sl in range(base, base + 8):
                for info in slots_map.get((cur_bank, sl), []):
                    indices.append(info.item_index)
        elif self._active_focus == "bank":
            for (bf, _sl), lst in slots_map.items():
                if bf == cur_bank:
                    for info in lst:
                        indices.append(info.item_index)
        return indices

    def _on_props_batch_tempo_requested(self, bpm: object) -> None:
        indices = self._current_target_batch_style_indices()
        if indices:
            self.target_batch_tempo_applied.emit(indices, bpm)

    def _on_props_batch_sts_mask_requested(self, sts_mask: Tuple[str, ...]) -> None:
        indices = self._current_target_batch_style_indices()
        if indices:
            self.target_batch_sts_mask_applied.emit(indices, sts_mask)

    def _on_props_batch_sts_override_requested(self, sts_sec: str, perf_ref: object) -> None:
        indices = self._current_target_batch_style_indices()
        if indices:
            self.target_batch_sts_override_applied.emit(indices, sts_sec, perf_ref)

    def _on_slot_clicked(
        self,
        slot_offset: int,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> None:
        is_ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        if (self._mode == "source" and (is_ctrl or self._multi_select_mode)) or (
            self._mode == "target" and is_ctrl
        ):
            abs_slot = self._abs_slot(slot_offset)
            if (
                self._mode == "target"
                and is_ctrl
                and not self._multi_selected_slots
                and self._selected_slot is not None
                and self._selected_slot != slot_offset
                and self._is_slot_occupied(self._selected_slot)
            ):
                self._multi_selected_slots.add(self._abs_slot(self._selected_slot))
            if abs_slot in self._multi_selected_slots:
                self._multi_selected_slots.remove(abs_slot)
            elif self._is_slot_occupied(slot_offset):
                self._multi_selected_slots.add(abs_slot)
        elif self._mode == "target":
            self._multi_selected_slots.clear()
        self._selected_slot = slot_offset
        self._active_focus = "item"
        self._refresh_view()

    def _on_sts_bar_clicked(self, sts_idx: int) -> None:
        if self._current_kind != "style" or self._selected_slot is None:
            return
        cur_bank = self._current_bank["style"]
        abs_slot = self._abs_slot(self._selected_slot)
        entries = self._slots_by_kind.get("style", {}).get((cur_bank, abs_slot), [])
        if len(entries) != 1:
            self._refresh_sts_bar()
            return
        info = entries[0]
        sec = STS_SECTIONS[sts_idx]
        cur_set = set(info.sts_mask)
        if sec in cur_set:
            cur_set.remove(sec)
        else:
            cur_set.add(sec)
        new_mask = tuple(s for s in STS_SECTIONS if s in cur_set)
        info.sts_mask = new_mask
        self._refresh_view()
        if self._mode == "source":
            self.source_item_sts_changed.emit("style", info.item_index, new_mask)
        else:
            self.target_item_sts_changed.emit("style", info.item_index, new_mask)

    def select_kind(self, kind: str) -> None:
        if kind not in self._KIND_CONFIG:
            return
        self._current_kind = kind
        self._selected_slot = 0
        self._multi_selected_slots.clear()
        self._active_focus = "bank"
        for k, btn in self._kind_btns.items():
            btn.setChecked(k == kind)
        self._rebuild_bank_and_page_bars()
        self._refresh_view()

    def _bank_has_items(self, kind: str, bank_file: str) -> bool:
        bf = bank_file.upper()
        slots_map = self._slots_by_kind.get(kind, {})
        return any(b == bf and lst for (b, _sl), lst in slots_map.items())

    def _page_has_items(self, kind: str, bank_file: str, page_idx: int) -> bool:
        bf = bank_file.upper()
        lo, hi = page_idx * 8, page_idx * 8 + 8
        slots_map = self._slots_by_kind.get(kind, {})
        return any(b == bf and lo <= sl < hi and lst for (b, sl), lst in slots_map.items())

    def select_bank(self, bank_file: str, keep_drag_state: bool = False) -> None:
        self._current_bank[self._current_kind] = bank_file.upper()
        self._selected_slot = 0
        if not keep_drag_state:
            self._multi_selected_slots.clear()
        self._active_focus = "bank"
        self._refresh_view()

    def select_page(self, page_idx: int, keep_drag_state: bool = False) -> None:
        self._current_page[self._current_kind] = page_idx
        self._selected_slot = 0
        if not keep_drag_state:
            self._multi_selected_slots.clear()
        self._active_focus = "page"
        self._refresh_view()

    def select_slot(self, slot_offset: int) -> None:
        if 0 <= slot_offset < 8:
            self._selected_slot = slot_offset
            self._active_focus = "item"
            self._refresh_view()

    def _target_bank_choices(self, kind: str) -> List[Tuple[str, str]]:
        _, _, banks, _ = self._KIND_CONFIG[kind]
        if kind != "style":
            return list(banks)
        result: List[Tuple[str, str]] = []
        for bf, lbl in banks:
            custom = self._target_bank_names.get(bf.upper(), "").strip()
            result.append((bf, f"{custom} ({lbl})" if custom else lbl))
        return result

    def set_occupied_target_slots(
        self,
        occupied_by_kind: Dict[str, Set[Tuple[str, int]]],
        target_bank_names: Optional[Dict[str, str]] = None,
    ) -> None:
        self._occupied_target_slots = {k: set(v) for k, v in occupied_by_kind.items()}
        if target_bank_names is not None:
            self._target_bank_names = {k.upper(): v for k, v in target_bank_names.items() if v}
        _, _, _, n_pages = self._KIND_CONFIG[self._current_kind]
        self._props_panel.set_target_choices(
            self._target_bank_choices(self._current_kind),
            n_pages,
            occupied_slots=self._occupied_target_slots.get(self._current_kind),
        )

    def set_perf_choices(self, tabs_data: Sequence[Tuple[str, Sequence[object]]]) -> None:
        self._props_panel.set_perf_choices(tabs_data)  # type: ignore[arg-type]

    def update_preview(
        self,
        slots_by_kind: Dict[str, KindSlotsMap],
        bank_names: Dict[str, str],
        target_pcm_ref_count: Optional[Dict[bytes, int]] = None,
    ) -> None:
        self._slots_by_kind = slots_by_kind
        self._bank_names = bank_names
        if target_pcm_ref_count is not None:
            self._target_pcm_ref_count = target_pcm_ref_count
        self._refresh_view()

    @staticmethod
    def _clear_layout(lay: QVBoxLayout | QHBoxLayout) -> None:
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()

    def _rebuild_bank_and_page_bars(self) -> None:
        self._clear_layout(self._left_bank_col)
        self._clear_layout(self._right_bank_col)
        self._clear_layout(self._page_bar)
        self._bank_btns.clear()
        self._page_btns.clear()

        _, _, banks, n_pages = self._KIND_CONFIG[self._current_kind]
        left_count = 8 if len(banks) >= 12 else (len(banks) + 1) // 2

        for idx, (bf, lbl) in enumerate(banks):
            btn = _DragDropButton(lbl, self, scope="bank", bank_file=bf)
            btn.setCheckable(True)
            btn.setMinimumHeight(46)
            btn.clicked.connect(lambda _c, b=bf.upper(): self.select_bank(b))
            (self._left_bank_col if idx < left_count else self._right_bank_col).addWidget(btn)
            self._bank_btns.append((bf.upper(), lbl, btn))

        if len(banks) >= 12:
            self._right_bank_col.addSpacing(44)
        else:
            self._left_bank_col.addStretch()
            self._right_bank_col.addStretch()

        for p_idx in range(n_pages):
            btn = _DragDropButton(f"P{p_idx + 1}", self, scope="page", page_index=p_idx)
            btn.setCheckable(True)
            btn.setFixedHeight(38)
            btn.clicked.connect(lambda _c, pi=p_idx: self.select_page(pi))
            self._page_bar.addWidget(btn, stretch=1)
            self._page_btns.append(btn)

        self._props_panel.set_target_choices(
            self._target_bank_choices(self._current_kind),
            n_pages,
            occupied_slots=self._occupied_target_slots.get(self._current_kind),
        )

    def _state_button_qss(self, total_cnt: int, sel_cnt: int, font_px: int = 12) -> str:
        if self._mode == "source":
            if total_cnt > 0 and sel_cnt == total_cnt:
                bg, fg, chk_border = "#CCE8E3", "#0F4C46", "#14B8A6"
            elif sel_cnt > 0:
                bg, fg, chk_border = "#F3E5C3", "#78350F", "#F59E0B"
            else:
                bg, fg, chk_border = "#D2D4D8", "#1F2937", "#38BDF8"
        else:
            bg, fg, chk_border = (
                ("#DCEAF0", "#0C4A6E", "#0EA5E9") if total_cnt > 0 else ("#D2D4D8", "#1F2937", "#38BDF8")
            )

        return (
            f"QPushButton {{ padding: 2px 4px; font-family: Tahoma, 'Segoe UI'; font-size: {font_px}px; font-weight: bold; "
            f"background: {bg}; color: {fg}; border-radius: 3px; "
            "border-top: 1px solid #F3F4F6; border-left: 1px solid #E5E7EB; "
            "border-right: 1px solid #6B7280; border-bottom: 1px solid #6B7280; }"
            f"QPushButton:hover {{ border-color: #0284C7; }}"
            f"QPushButton:checked {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0480AE, stop:1 #006187); "
            f"color: #FFFFFF; border: 1px solid {chk_border}; }}"
        )

    def _refresh_view(self) -> None:
        kind = self._current_kind
        kind_title_key, header_prefix, banks, n_pages = self._KIND_CONFIG[kind]
        kind_title = tr(kind_title_key)
        slots_map = self._slots_by_kind.get(kind, {})
        cur_bank = self._current_bank[kind]
        cur_page = min(self._current_page[kind], n_pages - 1)
        self._current_page[kind] = cur_page
        max_slots = n_pages * 8

        for bf, lbl, btn in self._bank_btns:
            cnt = sum(1 for (b, _sl) in slots_map if b == bf)
            sel_cnt = sum(1 for (b, _sl), lst in slots_map.items() if b == bf and any(e.is_selected for e in lst))
            custom = self._bank_names.get(bf, "") if kind == "style" else ""
            btn.setText(custom if custom else lbl)
            tip = f"{lbl}" + (f" — {custom}" if custom else "") + f" ({cnt}/{max_slots})"
            if self._mode == "source" and sel_cnt:
                tip += tr("organ.selected_suffix", count=sel_cnt)
            btn.setToolTip(tip)
            btn.setChecked(bf == cur_bank)
            btn.setStyleSheet(self._state_button_qss(cnt, sel_cnt))

        for p_idx, btn in enumerate(self._page_btns):
            start_sl = p_idx * 8
            p_cnt = sum(1 for sl in range(start_sl, start_sl + 8) if (cur_bank, sl) in slots_map)
            p_sel = sum(
                1
                for sl in range(start_sl, start_sl + 8)
                if any(e.is_selected for e in slots_map.get((cur_bank, sl), []))
            )
            btn.setText(f"P{p_idx + 1}")
            btn.setChecked(p_idx == cur_page)
            btn.setStyleSheet(self._state_button_qss(p_cnt, p_sel, font_px=14))

        base_slot = cur_page * 8
        selected_title = "---"
        for i, (frame, lbl_name) in enumerate(self._slot_frames):
            lbl_num, sts_dots, custom_sts_dot = self._slot_extras[i]
            abs_slot = base_slot + i
            is_multi = abs_slot in self._multi_selected_slots
            lbl_num.setText(f"✓ {abs_slot + 1:02d}" if is_multi else f"{abs_slot + 1:02d}")
            entries = slots_map.get((cur_bank, abs_slot), [])
            is_sel = self._selected_slot == i
            if not entries:
                lbl_name.setText("")
                lbl_name.setStyleSheet("border: none; background: transparent;")
                for dot in sts_dots:
                    dot.setVisible(False)
                custom_sts_dot.setVisible(False)
                lbl_num.setStyleSheet(
                    f"color: {'#E0F2FE' if is_sel else '#64748B'}; font-family: Tahoma, 'Segoe UI'; "
                    "font-size: 9px; font-weight: bold; border: none; background: transparent;"
                )
                frame.setToolTip("")
                frame.setStyleSheet(
                    "QFrame { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0480AE, stop:1 #006187); "
                    "border: 2px solid #38BDF8; }"
                    if is_sel
                    else "QFrame { background: #E9EAED; border: 1px solid #CFD2D8; }"
                )
            elif len(entries) == 1:
                info = entries[0]
                lbl_name.setText(info.name)
                frame.setToolTip(
                    tr("organ.tooltip_source", name=info.name, set=info.source_set, loc=info.source_loc)
                    if self._mode == "target"
                    else ""
                )
                show_sts = kind == "style"
                for sec, dot in zip(STS_SECTIONS, sts_dots):
                    dot.setVisible(show_sts)
                    if show_sts:
                        active = sec in info.sts_mask
                        overridden = sec in info.sts_overrides
                        if overridden:
                            dot_col = "#F59E0B"
                        elif is_sel:
                            dot_col = "#FFFFFF" if active else "rgba(255, 255, 255, 0.30)"
                        elif self._mode == "source" and info.is_selected:
                            dot_col = "#065F46" if active else "#A7F3D0"
                        else:
                            dot_col = "#006E96" if active else "#D1D5DB"
                        dot.setStyleSheet(f"background: {dot_col}; border-radius: 3px; border: none;")
                if show_sts and len(info.sts_mask) < 4:
                    custom_sts_dot.setVisible(True)
                    if len(info.sts_mask) == 0:
                        custom_sts_dot.setStyleSheet("background: #F43F5E; border-radius: 4px; border: 1px solid #FFFFFF;")
                        custom_sts_dot.setToolTip(tr("organ.sts_none"))
                    else:
                        custom_sts_dot.setStyleSheet("background: #A855F7; border-radius: 4px; border: 1px solid #FFFFFF;")
                        custom_sts_dot.setToolTip(tr("organ.sts_custom", mask=", ".join(info.sts_mask)))
                else:
                    custom_sts_dot.setVisible(False)

                if is_sel:
                    selected_title = info.name
                    lbl_num.setStyleSheet(
                        f"color: {'#DDD6FE' if is_multi else '#E0F2FE'}; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    lbl_name.setStyleSheet(
                        "color: #FFFFFF; font-family: Tahoma, 'Segoe UI'; font-size: 15px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    if is_multi:
                        border_col = "#8B5CF6"
                    elif self._mode == "source" and info.is_selected:
                        border_col = "#14B8A6"
                    else:
                        border_col = "#38BDF8"
                    frame.setStyleSheet(
                        "QFrame { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0480AE, stop:1 #006187); "
                        f"border: 2px solid {border_col}; }}"
                    )
                elif is_multi:
                    lbl_num.setStyleSheet(
                        "color: #6D28D9; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    lbl_name.setStyleSheet(
                        "color: #4C1D95; font-family: Tahoma, 'Segoe UI'; font-size: 15px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    bg_col = "#D1FAE5" if info.is_selected else "#EDE9FE"
                    frame.setStyleSheet(f"QFrame {{ background: {bg_col}; border: 2px solid #7C3AED; }}")
                elif self._mode == "source" and info.is_selected:
                    lbl_num.setStyleSheet(
                        "color: #047857; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    lbl_name.setStyleSheet(
                        "color: #065F46; font-family: Tahoma, 'Segoe UI'; font-size: 15px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    frame.setStyleSheet("QFrame { background: #D1FAE5; border: 1px solid #10B981; }")
                else:
                    lbl_num.setStyleSheet(
                        "color: #64748B; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    lbl_name.setStyleSheet(
                        "color: #111827; font-family: Tahoma, 'Segoe UI'; font-size: 15px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    frame.setStyleSheet("QFrame { background: #E9EAED; border: 1px solid #CFD2D8; }")
            else:
                for dot in sts_dots:
                    dot.setVisible(False)
                custom_sts_dot.setVisible(False)
                lbl_num.setStyleSheet(
                    "color: #B91C1C; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                    "border: none; background: transparent;"
                )
                names = " / ".join(e.name for e in entries[:2])
                lbl_name.setText(tr("organ.collision_label", names=names))
                if is_sel:
                    selected_title = lbl_name.text()
                lbl_name.setStyleSheet(
                    "color: #B91C1C; font-family: Tahoma, 'Segoe UI'; font-size: 13px; font-weight: bold; "
                    "border: none; background: transparent;"
                )
                frame.setStyleSheet("QFrame { background: #FEE2E2; border: 2px solid #EF4444; }")

        self._refresh_sts_bar()
        if hasattr(self._props_panel, "set_multi_selected_count"):
            self._props_panel.set_multi_selected_count(len(self._multi_selected_slots))

        prefix = f"{self._set_name} • {header_prefix}" if self._mode == "source" else header_prefix
        if selected_title == "---":
            cur_bank_lbl = next((lbl for bf, lbl, _b in self._bank_btns if bf == cur_bank), cur_bank)
            custom_bn = self._bank_names.get(cur_bank, "") if kind == "style" else ""
            shown_bank = custom_bn or cur_bank_lbl
            self._header_lbl.setText(f"{prefix}: {shown_bank} • P{cur_page + 1}")
        else:
            self._header_lbl.setText(f"{prefix}: {selected_title}")
        multi_entries = (
            [
                ents[0]
                for sl in sorted(self._multi_selected_slots)
                for ents in [slots_map.get((cur_bank, sl), [])]
                if len(ents) == 1
            ]
            if len(self._multi_selected_slots) > 1
            else []
        )
        self._props_panel.update_state(
            kind=kind,
            kind_title=kind_title,
            banks=banks,
            n_pages=n_pages,
            cur_bank=cur_bank,
            cur_page=cur_page,
            selected_slot=self._selected_slot,
            active_focus=self._active_focus,
            slots_map=slots_map,
            bank_names=self._bank_names,
            target_pcm_ref_count=self._target_pcm_ref_count,
            multi_entries=multi_entries,
        )

    def _refresh_sts_bar(self) -> None:
        is_style = self._current_kind == "style"
        self._sts_bar_host.setVisible(is_style)
        if not is_style:
            return

        info: Optional[PreviewSlotInfo] = None
        if self._selected_slot is not None:
            cur_bank = self._current_bank["style"]
            abs_slot = self._abs_slot(self._selected_slot)
            entries = self._slots_by_kind.get("style", {}).get((cur_bank, abs_slot), [])
            if len(entries) == 1:
                info = entries[0]

        for idx, (sec, btn) in enumerate(zip(STS_SECTIONS, self._sts_bar_btns)):
            if info is None:
                btn.setEnabled(False)
                btn.setChecked(False)
                btn.setText(f"STS{idx + 1}\n---")
                btn.setToolTip("")
                btn.setStyleSheet(
                    "QPushButton { background: #23272E; color: #6B7280; border: 1px solid #3A3F47; "
                    "border-radius: 4px; font-family: Tahoma, 'Segoe UI'; font-size: 11px; font-weight: bold; }"
                )
                continue

            btn.setEnabled(True)
            active = sec in info.sts_mask
            overridden = sec in info.sts_overrides
            btn.setChecked(active)
            if overridden:
                ov_set, ov_bank, ov_slot = info.sts_overrides[sec]
                raw_name = tr("organ.sts_override_name", set=ov_set)
                tip = tr("organ.sts_override_tip", sec=sec, set=ov_set, bank=ov_bank, slot=ov_slot + 1)
            else:
                raw_name = info.sts_names.get(sec, "---") or "---"
                tip = f"{sec}: {raw_name}"
            short_name = raw_name if len(raw_name) <= 18 else raw_name[:16] + "…"
            title = f"STS{idx + 1} ★" if overridden else f"STS{idx + 1}"
            btn.setText(f"{title}\n{short_name}")
            btn.setToolTip(tip)

            border_col = "#F59E0B" if overridden else ("#38BDF8" if active else "#3F4550")
            top_led = "#FBBF24" if overridden else ("#38BDF8" if active else "#30353E")
            bg_col = "#00678D" if active else "#262A31"
            fg_col = "#FFFFFF" if active else "#9CA3AF"
            btn.setStyleSheet(
                f"QPushButton {{ background: {bg_col}; color: {fg_col}; "
                f"border: 1px solid {border_col}; border-top: 3px solid {top_led}; "
                "border-radius: 4px; font-family: Tahoma, 'Segoe UI'; font-size: 11px; font-weight: bold; padding: 2px 6px; }"
                "QPushButton:hover { border-color: #BAE6FD; }"
            )
