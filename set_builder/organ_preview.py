"""Pixel-faithful Korg Pa600 SELECT screen preview paired with PropertiesPanel."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .models import PAD_BANKS, PERF_BANKS, STS_SECTIONS, STYLE_BANKS
from .properties_panel import KindSlotsMap, PreviewSlotInfo, PropertiesPanel

__all__ = ["KindSlotsMap", "OrganPreviewWidget", "PreviewSlotInfo"]


class OrganPreviewWidget(QWidget):
    """Retro Pa600 LCD screen preview with a side Properties/Copy Panel (target or source mode)."""

    item_renamed = pyqtSignal(str, int, str)
    item_removed = pyqtSignal(str, int)
    bank_removed = pyqtSignal(str, str)
    bank_name_changed = pyqtSignal(str, str)
    set_base_requested = pyqtSignal()
    target_item_sts_changed = pyqtSignal(str, int, tuple)
    target_item_sts_override_changed = pyqtSignal(str, int, str, object)

    source_bank_action = pyqtSignal(str, str, str, bool)
    source_page_action = pyqtSignal(str, str, int, str, int, bool)
    source_item_action = pyqtSignal(str, int, str, int, tuple, bool)
    source_item_sts_changed = pyqtSignal(str, int, tuple)
    source_item_sts_override_changed = pyqtSignal(str, int, str, object)

    _KIND_CONFIG: Dict[str, Tuple[str, str, Sequence[Tuple[str, str]], int]] = {
        "style": ("מקצבים", "STYLE SELECT", STYLE_BANKS, 5),
        "perf": ("Performances", "PERFORMANCE SELECT", PERF_BANKS, 5),
        "pad": ("פאדים", "PAD SELECT", PAD_BANKS, 4),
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
        self._active_focus: str = "bank"
        self._slots_by_kind: Dict[str, KindSlotsMap] = {"style": {}, "perf": {}, "pad": {}}
        self._bank_names: Dict[str, str] = {}
        self._target_pcm_ref_count: Dict[bytes, int] = {}

        self._kind_btns: Dict[str, QPushButton] = {}
        self._bank_btns: List[Tuple[str, str, QPushButton]] = []
        self._page_btns: List[QPushButton] = []
        self._slot_frames: List[Tuple[QFrame, QLabel]] = []
        self._slot_extras: List[Tuple[QLabel, List[QLabel]]] = []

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
        self._props_panel.source_bank_action.connect(self.source_bank_action)
        self._props_panel.source_page_action.connect(self.source_page_action)
        self._props_panel.source_item_action.connect(self.source_item_action)
        if self._mode == "source":
            self._props_panel.item_sts_changed.connect(self.source_item_sts_changed)
            self._props_panel.item_sts_override_changed.connect(self.source_item_sts_override_changed)
        else:
            self._props_panel.item_sts_changed.connect(self.target_item_sts_changed)
            self._props_panel.item_sts_override_changed.connect(self.target_item_sts_override_changed)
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
        for kind, (title, _, _, _) in self._KIND_CONFIG.items():
            btn = QPushButton(title)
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
            frame = QFrame()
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
            bot_row.addStretch()
            vbox.addLayout(bot_row)

            frame.mousePressEvent = lambda _ev, s_idx=idx: self._on_slot_clicked(s_idx)  # type: ignore[method-assign]
            slots_grid.addWidget(frame, idx % 4, idx // 4)
            self._slot_frames.append((frame, lbl_name))
            self._slot_extras.append((lbl_num, sts_dots))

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
        outer.addWidget(lcd_wrap, stretch=1)

    def _on_slot_clicked(self, slot_offset: int) -> None:
        self._selected_slot = slot_offset
        self._active_focus = "item"
        self._refresh_view()

    def select_kind(self, kind: str) -> None:
        if kind not in self._KIND_CONFIG:
            return
        self._current_kind = kind
        self._selected_slot = 0
        self._active_focus = "bank"
        for k, btn in self._kind_btns.items():
            btn.setChecked(k == kind)
        self._rebuild_bank_and_page_bars()
        self._refresh_view()

    def select_bank(self, bank_file: str) -> None:
        self._current_bank[self._current_kind] = bank_file.upper()
        self._selected_slot = 0
        self._active_focus = "bank"
        self._refresh_view()

    def select_page(self, page_idx: int) -> None:
        self._current_page[self._current_kind] = page_idx
        self._selected_slot = 0
        self._active_focus = "page"
        self._refresh_view()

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
            btn = QPushButton(lbl)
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
            btn = QPushButton(f"P{p_idx + 1}")
            btn.setCheckable(True)
            btn.setFixedHeight(38)
            btn.clicked.connect(lambda _c, pi=p_idx: self.select_page(pi))
            self._page_bar.addWidget(btn, stretch=1)
            self._page_btns.append(btn)

        self._props_panel.set_target_choices(banks, n_pages)

    def _state_button_qss(self, total_cnt: int, sel_cnt: int, font_px: int = 12) -> str:
        if self._mode == "source":
            if total_cnt > 0 and sel_cnt == total_cnt:
                bg, fg, chk_border = "#BBF7D0", "#065F46", "#10B981"
            elif sel_cnt > 0:
                bg, fg, chk_border = "#FDE68A", "#92400E", "#F59E0B"
            else:
                bg, fg, chk_border = "#CDCDCF", "#1E1E20", "#0580AA"
        else:
            bg, fg, chk_border = ("#D1FAE5", "#065F46", "#10B981") if total_cnt > 0 else ("#CDCDCF", "#1E1E20", "#0580AA")

        return (
            f"QPushButton {{ padding: 2px 4px; font-family: Tahoma, 'Segoe UI'; font-size: {font_px}px; font-weight: bold; "
            f"background: {bg}; color: {fg}; border-radius: 3px; "
            "border-top: 2px solid #EAEAEA; border-left: 2px solid #EAEAEA; "
            "border-right: 2px solid #78787B; border-bottom: 2px solid #78787B; }"
            f"QPushButton:checked {{ background: #006E96; color: #FFFFFF; "
            f"border-top: 2px solid {chk_border}; border-left: 2px solid {chk_border}; "
            f"border-right: 2px solid {chk_border}; border-bottom: 2px solid {chk_border}; }}"
        )

    def _refresh_view(self) -> None:
        kind = self._current_kind
        kind_title, header_prefix, banks, n_pages = self._KIND_CONFIG[kind]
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
                tip += f" | נבחרו: {sel_cnt}"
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
            lbl_num, sts_dots = self._slot_extras[i]
            lbl_num.setText(f"{base_slot + i + 1:02d}")
            entries = slots_map.get((cur_bank, base_slot + i), [])
            is_sel = self._selected_slot == i
            if not entries:
                lbl_name.setText("")
                lbl_name.setStyleSheet("border: none; background: transparent;")
                for dot in sts_dots:
                    dot.setVisible(False)
                lbl_num.setStyleSheet(
                    f"color: {'#BAE6FD' if is_sel else '#9CA3AF'}; font-family: Tahoma, 'Segoe UI'; "
                    "font-size: 9px; font-weight: bold; border: none; background: transparent;"
                )
                frame.setToolTip("")
                frame.setStyleSheet(
                    "QFrame { background: #006E96; border: 2px solid #0580AA; }"
                    if is_sel
                    else "QFrame { background: #E6E7EA; border: none; }"
                )
            elif len(entries) == 1:
                info = entries[0]
                lbl_name.setText(info.name)
                frame.setToolTip(
                    f"{info.name}\nמקור: {info.source_set} | {info.source_loc}"
                    if self._mode == "target"
                    else ""
                )
                show_sts = kind in ("style", "perf")
                for sec, dot in zip(STS_SECTIONS, sts_dots):
                    dot.setVisible(show_sts)
                    if show_sts:
                        active = sec in info.sts_mask
                        if is_sel:
                            dot_col = "#FFFFFF" if active else "rgba(255, 255, 255, 0.30)"
                        elif self._mode == "source" and info.is_selected:
                            dot_col = "#065F46" if active else "#A7F3D0"
                        else:
                            dot_col = "#006E96" if active else "#D1D5DB"
                        dot.setStyleSheet(f"background: {dot_col}; border-radius: 3px; border: none;")

                if is_sel:
                    selected_title = info.name
                    lbl_num.setStyleSheet(
                        "color: #BAE6FD; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    lbl_name.setStyleSheet(
                        "color: #FFFFFF; font-family: Tahoma, 'Segoe UI'; font-size: 15px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    border_col = "#10B981" if (self._mode == "source" and info.is_selected) else "#0580AA"
                    frame.setStyleSheet(f"QFrame {{ background: #006E96; border: 2px solid {border_col}; }}")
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
                        "color: #6B7280; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    lbl_name.setStyleSheet(
                        "color: #111111; font-family: Tahoma, 'Segoe UI'; font-size: 15px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    frame.setStyleSheet("QFrame { background: #E6E7EA; border: none; }")
            else:
                for dot in sts_dots:
                    dot.setVisible(False)
                lbl_num.setStyleSheet(
                    "color: #B91C1C; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                    "border: none; background: transparent;"
                )
                names = " / ".join(e.name for e in entries[:2])
                lbl_name.setText(f"התנגשות: {names}")
                if is_sel:
                    selected_title = lbl_name.text()
                lbl_name.setStyleSheet(
                    "color: #B91C1C; font-family: Tahoma, 'Segoe UI'; font-size: 13px; font-weight: bold; "
                    "border: none; background: transparent;"
                )
                frame.setStyleSheet("QFrame { background: #FEE2E2; border: 2px solid #EF4444; }")

        prefix = f"{self._set_name} • {header_prefix}" if self._mode == "source" else header_prefix
        self._header_lbl.setText(f"{prefix}: {selected_title}")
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
        )
