"""Korg Pa600 Performance browser dialog for assigning an STS1..STS4 slot."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple, Union

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .i18n import qt_direction, tr
from .models import PERF_BANKS
from .theme import STUDIO_QSS, rtl_text

PerfChoice = Union[
    Tuple[str, str, int, str],
    Tuple[str, str, int, str, str, int],
]  # (source_set, bank_file, slot_index, display_name[, display_bank_file, display_slot_index])


def _display_pos(ch: PerfChoice) -> Tuple[str, int]:
    if len(ch) == 6:
        return (ch[4].upper(), ch[5])
    return (ch[1].upper(), ch[2])


class _PerfLcdTab(QWidget):
    """Single-tab Korg Pa600 PERFORMANCE SELECT screen (Bank 1..8, P1..P5, 2x4 grid)."""

    def __init__(
        self,
        items: Sequence[PerfChoice],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._by_slot: Dict[Tuple[str, int], PerfChoice] = {}
        for ch in items:
            if len(ch) == 6:
                sn, bf, sl, nm, d_bf, d_sl = ch
                d_bf_u = d_bf.upper()
                self._by_slot[(d_bf_u, d_sl)] = (sn, bf.upper(), sl, nm, d_bf_u, d_sl)
            else:
                sn, bf, sl, nm = ch
                bf_u = bf.upper()
                self._by_slot[(bf_u, sl)] = (sn, bf_u, sl, nm)
        self._cur_bank = PERF_BANKS[0][0]
        self._cur_page = 0
        self._selected_slot: Optional[int] = 0
        self._bank_btns: List[Tuple[str, QPushButton]] = []
        self._page_btns: List[QPushButton] = []
        self._slot_frames: List[Tuple[QFrame, QLabel, QLabel]] = []
        self.on_picked_double_click = None

        self._init_ui()
        self._refresh()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setAlignment(Qt.AlignmentFlag.AlignCenter)

        bezel = QFrame()
        bezel.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        bezel.setFixedSize(760, 440)
        bezel.setStyleSheet(
            "QFrame { background: #1A1D21; border: 3px solid #3A3F47; border-radius: 8px; }"
        )
        b_lay = QVBoxLayout(bezel)
        b_lay.setContentsMargins(7, 7, 7, 7)
        b_lay.setSpacing(0)

        lcd = QFrame()
        lcd.setStyleSheet("QFrame { background: #C5C5C7; border: 1px solid #525254; }")
        lcd_lay = QVBoxLayout(lcd)
        lcd_lay.setContentsMargins(0, 0, 0, 0)
        lcd_lay.setSpacing(0)

        hdr = QFrame()
        hdr.setFixedHeight(28)
        hdr.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0693C4, stop:1 #02729C); "
            "border-bottom: 1px solid #015D8E; }"
        )
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(8, 2, 8, 2)
        self._hdr_lbl = QLabel("PERFORMANCE SELECT")
        self._hdr_lbl.setStyleSheet(
            "color: #FFFFFF; font-family: Tahoma, 'Segoe UI'; font-size: 13px; font-weight: bold; "
            "border: none; background: transparent;"
        )
        hdr_lay.addWidget(self._hdr_lbl)
        hdr_lay.addStretch()
        lcd_lay.addWidget(hdr)

        body = QWidget()
        body.setStyleSheet("background: #C5C5C7; border: none;")
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(4, 4, 4, 4)
        body_lay.setSpacing(4)

        left_col = QVBoxLayout()
        left_col.setSpacing(2)
        right_col = QVBoxLayout()
        right_col.setSpacing(2)
        for idx, (bf, lbl) in enumerate(PERF_BANKS):
            btn = QPushButton(lbl)
            btn.setCheckable(True)
            btn.setMinimumHeight(44)
            btn.setFixedWidth(104)
            btn.clicked.connect(lambda _c, b=bf.upper(): self.select_bank(b))
            (left_col if idx < 4 else right_col).addWidget(btn)
            self._bank_btns.append((bf.upper(), btn))
        left_col.addStretch()
        right_col.addStretch()

        center = QWidget()
        c_lay = QVBoxLayout(center)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(4)

        grid_frame = QFrame()
        grid_frame.setStyleSheet("QFrame { background: #015D8E; border: 1px solid #015D8E; }")
        grid = QGridLayout(grid_frame)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        for i in range(8):
            fr = QFrame()
            fr.setCursor(Qt.CursorShape.PointingHandCursor)
            vb = QVBoxLayout(fr)
            vb.setContentsMargins(6, 3, 6, 3)
            vb.setSpacing(1)
            top = QHBoxLayout()
            top.addStretch()
            num_lbl = QLabel(f"{i + 1:02d}")
            num_lbl.setStyleSheet(
                "color: #9CA3AF; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                "border: none; background: transparent;"
            )
            top.addWidget(num_lbl)
            vb.addLayout(top)
            nm_lbl = QLabel("")
            nm_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            nm_lbl.setWordWrap(True)
            vb.addStretch()
            vb.addWidget(nm_lbl)
            vb.addStretch()
            fr.mousePressEvent = lambda _ev, s=i: self._on_slot_clicked(s)  # type: ignore[method-assign]
            fr.mouseDoubleClickEvent = lambda _ev, s=i: self._on_slot_dbl(s)  # type: ignore[method-assign]
            grid.addWidget(fr, i % 4, i // 4)
            self._slot_frames.append((fr, nm_lbl, num_lbl))

        c_lay.addWidget(grid_frame, stretch=1)

        page_bar = QHBoxLayout()
        page_bar.setSpacing(3)
        for p in range(5):
            pb = QPushButton(f"P{p + 1}")
            pb.setCheckable(True)
            pb.setFixedHeight(34)
            pb.clicked.connect(lambda _c, pi=p: self.select_page(pi))
            page_bar.addWidget(pb, stretch=1)
            self._page_btns.append(pb)
        c_lay.addLayout(page_bar)

        body_lay.addLayout(left_col)
        body_lay.addWidget(center, stretch=1)
        body_lay.addLayout(right_col)

        lcd_lay.addWidget(body, stretch=1)
        b_lay.addWidget(lcd, stretch=1)
        root.addWidget(bezel)

    def select_bank(self, bank_file: str) -> None:
        self._cur_bank = bank_file.upper()
        self._selected_slot = 0
        self._refresh()

    def select_page(self, page_idx: int) -> None:
        self._cur_page = page_idx
        self._selected_slot = 0
        self._refresh()

    def jump_to(self, bank_file: str, slot_index: int) -> None:
        self._cur_bank = bank_file.upper()
        self._cur_page = slot_index // 8
        self._selected_slot = slot_index % 8
        self._refresh()

    def _on_slot_clicked(self, idx: int) -> None:
        self._selected_slot = idx
        self._refresh()

    def _on_slot_dbl(self, idx: int) -> None:
        self._selected_slot = idx
        self._refresh()
        if self.selected_choice() is not None and self.on_picked_double_click is not None:
            self.on_picked_double_click()

    def selected_choice(self) -> Optional[PerfChoice]:
        if self._selected_slot is None:
            return None
        return self._by_slot.get((self._cur_bank, self._cur_page * 8 + self._selected_slot))

    def _btn_qss(self, populated: bool, font_px: int = 12) -> str:
        bg, fg = ("#CDCDCF", "#1E1E20") if populated else ("#B8B8BA", "#6B7280")
        return (
            f"QPushButton {{ padding: 2px 4px; font-family: Tahoma, 'Segoe UI'; font-size: {font_px}px; font-weight: bold; "
            f"background: {bg}; color: {fg}; border-radius: 3px; "
            "border-top: 2px solid #EAEAEA; border-left: 2px solid #EAEAEA; "
            "border-right: 2px solid #78787B; border-bottom: 2px solid #78787B; }"
            "QPushButton:checked { background: #006E96; color: #FFFFFF; border: 2px solid #0580AA; }"
        )

    def _refresh(self) -> None:
        for bf, btn in self._bank_btns:
            cnt = sum(1 for (b, _s) in self._by_slot if b == bf)
            btn.setChecked(bf == self._cur_bank)
            btn.setStyleSheet(self._btn_qss(cnt > 0, font_px=12))

        for p_idx, btn in enumerate(self._page_btns):
            base = p_idx * 8
            has_any = any((self._cur_bank, base + s) in self._by_slot for s in range(8))
            btn.setChecked(p_idx == self._cur_page)
            btn.setStyleSheet(self._btn_qss(has_any, font_px=13))

        base_slot = self._cur_page * 8
        sel_title = "---"
        for i, (fr, nm_lbl, num_lbl) in enumerate(self._slot_frames):
            ch = self._by_slot.get((self._cur_bank, base_slot + i))
            is_sel = self._selected_slot == i
            num_lbl.setText(f"{base_slot + i + 1:02d}")
            if ch is None:
                nm_lbl.setText("")
                nm_lbl.setStyleSheet("border: none; background: transparent;")
                num_lbl.setStyleSheet(
                    f"color: {'#BAE6FD' if is_sel else '#9CA3AF'}; font-family: Tahoma, 'Segoe UI'; "
                    "font-size: 9px; font-weight: bold; border: none; background: transparent;"
                )
                fr.setStyleSheet(
                    "QFrame { background: #006E96; border: 2px solid #0580AA; }"
                    if is_sel
                    else "QFrame { background: #E6E7EA; border: none; }"
                )
            else:
                nm_lbl.setText(ch[3])
                if is_sel:
                    sel_title = ch[3]
                    num_lbl.setStyleSheet(
                        "color: #BAE6FD; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    nm_lbl.setStyleSheet(
                        "color: #FFFFFF; font-family: Tahoma, 'Segoe UI'; font-size: 14px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    fr.setStyleSheet("QFrame { background: #006E96; border: 2px solid #0580AA; }")
                else:
                    num_lbl.setStyleSheet(
                        "color: #6B7280; font-family: Tahoma, 'Segoe UI'; font-size: 9px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    nm_lbl.setStyleSheet(
                        "color: #111111; font-family: Tahoma, 'Segoe UI'; font-size: 14px; font-weight: bold; "
                        "border: none; background: transparent;"
                    )
                    fr.setStyleSheet("QFrame { background: #E6E7EA; border: none; }")
        self._hdr_lbl.setText(f"PERFORMANCE SELECT: {sel_title}")


class PerfPickerDialog(QDialog):
    """Modal Korg-screen Performance browser for picking an STS replacement or reverting."""

    def __init__(
        self,
        sts_section: str,
        tabs_data: Sequence[Tuple[str, Sequence[PerfChoice]]],
        current_override: Optional[Tuple[str, str, int]] = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("perf_picker.title", sec=sts_section))
        self.setLayoutDirection(qt_direction())
        self.setStyleSheet(STUDIO_QSS)
        self.resize(840, 610)

        self.chosen_perf_ref: Optional[Tuple[str, str, int]] = current_override
        self.revert_to_default = False
        self._tabs_widgets: List[Tuple[str, _PerfLcdTab]] = []
        self._all_items: List[Tuple[int, PerfChoice]] = []

        help_sc = QShortcut(QKeySequence("F1"), self)
        help_sc.activated.connect(self._open_context_help)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        search_row.addWidget(QLabel(tr("perf_picker.search_label")))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(rtl_text(tr("perf_picker.search_placeholder")))
        self._search_edit.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self._search_edit, stretch=1)
        lay.addLayout(search_row)

        self._search_list = QListWidget()
        self._search_list.setMaximumHeight(110)
        self._search_list.setVisible(False)
        self._search_list.setStyleSheet(
            "QListWidget { background: #1E2126; border: 1px solid #3A3F47; border-radius: 4px; }"
            "QListWidget::item { padding: 4px 8px; }"
            "QListWidget::item:selected { background: #006E96; color: #FFFFFF; }"
        )
        self._search_list.itemClicked.connect(self._on_search_item_clicked)
        self._search_list.itemDoubleClicked.connect(self._on_search_item_dbl)
        lay.addWidget(self._search_list)

        self._tabs = QTabWidget()
        for tab_idx, (title, choices) in enumerate(tabs_data):
            w = _PerfLcdTab(choices)
            w.on_picked_double_click = self._accept_selected
            self._tabs.addTab(w, title)
            self._tabs_widgets.append((title, w))
            for ch in choices:
                self._all_items.append((tab_idx, ch))
        lay.addWidget(self._tabs, stretch=1)

        if current_override is not None:
            ov_sn, ov_bf, ov_sl = (
                current_override[0],
                current_override[1].upper(),
                current_override[2],
            )
            for tab_idx, (_title, w) in enumerate(self._tabs_widgets):
                matched = False
                for (disp_bf, disp_sl), ch in w._by_slot.items():
                    if ch[0] == ov_sn and ch[1].upper() == ov_bf and ch[2] == ov_sl:
                        self._tabs.setCurrentIndex(tab_idx)
                        w.jump_to(disp_bf, disp_sl)
                        matched = True
                        break
                if matched:
                    break

        btn_row = QHBoxLayout()
        btn_pick = QPushButton(tr("perf_picker.btn_pick", sec=sts_section))
        btn_pick.setObjectName("primaryBuildBtn")
        btn_pick.clicked.connect(self._accept_selected)

        btn_default = QPushButton(tr("perf_picker.btn_default"))
        btn_default.setObjectName("dangerBtn")
        btn_default.clicked.connect(self._revert_default)

        btn_cancel = QPushButton(tr("common.cancel"))
        btn_cancel.clicked.connect(self.reject)

        btn_row.addWidget(btn_pick)
        btn_row.addWidget(btn_default)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        lay.addLayout(btn_row)

    def _open_context_help(self) -> None:
        from .help import HelpDialog

        HelpDialog(self, initial_topic="sts_editing").exec()

    def _on_search_changed(self, text: str) -> None:
        q = text.strip().lower()
        self._search_list.clear()
        if not q:
            self._search_list.setVisible(False)
            return
        for tab_idx, ch in self._all_items:
            nm = ch[3]
            disp_bf, disp_sl = _display_pos(ch)
            if q in nm.lower():
                tab_title = self._tabs_widgets[tab_idx][0]
                it = QListWidgetItem(f"{nm}  —  [{tab_title} | {disp_bf} #{disp_sl + 1}]")
                it.setData(Qt.ItemDataRole.UserRole, (tab_idx, ch))
                self._search_list.addItem(it)
                if self._search_list.count() >= 40:
                    break
        self._search_list.setVisible(self._search_list.count() > 0)

    def _on_search_item_clicked(self, item: QListWidgetItem) -> None:
        tab_idx, ch = item.data(Qt.ItemDataRole.UserRole)
        disp_bf, disp_sl = _display_pos(ch)
        self._tabs.setCurrentIndex(tab_idx)
        self._tabs_widgets[tab_idx][1].jump_to(disp_bf, disp_sl)

    def _on_search_item_dbl(self, item: QListWidgetItem) -> None:
        self._on_search_item_clicked(item)
        self._accept_selected()

    def _accept_selected(self) -> None:
        idx = self._tabs.currentIndex()
        if idx < 0 or idx >= len(self._tabs_widgets):
            return
        ch = self._tabs_widgets[idx][1].selected_choice()
        if ch is None:
            return
        self.chosen_perf_ref = (ch[0], ch[1], ch[2])
        self.revert_to_default = False
        self.accept()

    def _revert_default(self) -> None:
        self.chosen_perf_ref = None
        self.revert_to_default = True
        self.accept()
