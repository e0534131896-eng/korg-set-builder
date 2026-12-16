"""Side Properties / Copy Panel for the Pa600 OrganPreviewWidget."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .models import STS_SECTIONS, page_pos_to_slot, slot_to_page_pos
from .perf_picker_dialog import PerfChoice, PerfPickerDialog


@dataclass
class PreviewSlotInfo:
    item_index: int
    name: str
    orig_name: str
    source_set: str
    source_loc: str
    pcm_hashes: Dict[bytes, int] = field(default_factory=dict)
    raw_mb: float = 0.0
    net_mb: float = 0.0
    sounds_summary: str = ""
    is_selected: bool = False
    dst_bank: Optional[str] = None
    dst_slot: Optional[int] = None
    sts_mask: Tuple[str, ...] = STS_SECTIONS
    format_name: str = ""
    sts_names: Dict[str, str] = field(default_factory=dict)
    sts_overrides: Dict[str, Tuple[str, str, int]] = field(default_factory=dict)


KindSlotsMap = Dict[Tuple[str, int], List[PreviewSlotInfo]]


class PropertiesPanel(QFrame):
    """Context-sensitive Properties & Copy/Edit panel for Bank, Page, or Item."""

    item_renamed = pyqtSignal(str, int, str)
    item_removed = pyqtSignal(str, int)
    bank_removed = pyqtSignal(str, str)
    bank_name_changed = pyqtSignal(str, str)
    source_bank_action = pyqtSignal(str, str, str, bool)
    source_page_action = pyqtSignal(str, str, int, str, int, bool)
    source_item_action = pyqtSignal(str, int, str, int, tuple, bool)
    item_sts_changed = pyqtSignal(str, int, tuple)
    item_sts_override_changed = pyqtSignal(str, int, str, object)
    set_base_requested = pyqtSignal()

    def __init__(self, mode: str, set_name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = mode
        self._set_name = set_name
        self._current_kind = "style"
        self._cur_bank = ""
        self._cur_page = 0
        self._selected_slot: Optional[int] = 0
        self._active_focus = "bank"
        self._cur_entries: List[PreviewSlotInfo] = []
        self._target_pcm_ref_count: Dict[bytes, int] = {}
        self._sts_boxes: List[QPushButton] = []
        self._perf_labels: Dict[Tuple[str, str, int], str] = {}
        self._perf_tabs_data: List[Tuple[str, Sequence[PerfChoice]]] = []

        self._init_ui()

    def _init_ui(self) -> None:
        self.setFixedWidth(340)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setObjectName("propsPanel")
        self.setStyleSheet(
            "QFrame#propsPanel { background: #2B2F36; border: 1px solid #3A3F47; border-radius: 8px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        badge_bg = "#0F766E" if self._mode == "target" else "#0369A1"
        top_hdr = QHBoxLayout()
        top_hdr.setSpacing(6)
        self._badge = QLabel("מאפיינים")
        self._badge.setStyleSheet(
            f"background: {badge_bg}; color: #FFFFFF; font-weight: 700; font-size: 11px; "
            "padding: 4px 10px; border-radius: 4px;"
        )
        top_hdr.addWidget(self._badge, stretch=1)
        if self._mode == "source":
            self._btn_base_set = QPushButton("הגדר כסט בסיס")
            self._btn_base_set.setObjectName("accentBtn")
            self._btn_base_set.setToolTip("הוסף את כל המקצבים, ה-Performances והפאדים של סט זה לסט הסופי")
            self._btn_base_set.clicked.connect(self.set_base_requested)
            top_hdr.addWidget(self._btn_base_set)
        self._title = QLabel("")
        self._title.setStyleSheet("font-size: 16px; font-weight: 700; color: #F3F4F6; padding: 2px 0;")
        self._title.setWordWrap(True)
        lay.addLayout(top_hdr)
        lay.addWidget(self._title)

        card_qss = "QFrame { background: #23262B; border: 1px solid #3A3F47; border-radius: 6px; }"

        # Target-mode inline rename box
        self._edit_box = QFrame()
        self._edit_box.setStyleSheet(card_qss)
        edit_lay = QHBoxLayout(self._edit_box)
        edit_lay.setContentsMargins(8, 6, 8, 6)
        edit_lay.setSpacing(6)
        self._name_edit = QLineEdit()
        self._name_edit.setMaxLength(17)
        self._save_btn = QPushButton("עדכן שם")
        self._save_btn.setObjectName("accentBtn")
        self._save_btn.clicked.connect(self._on_save_name)
        edit_lay.addWidget(self._name_edit, stretch=1)
        edit_lay.addWidget(self._save_btn)
        lay.addWidget(self._edit_box)

        # Shared STS1-4 card
        self._sts_card = QFrame()
        self._sts_card.setStyleSheet(card_qss)
        sts_lay = QVBoxLayout(self._sts_card)
        sts_lay.setContentsMargins(10, 8, 10, 8)
        sts_lay.setSpacing(6)
        sts_lbl = QLabel("צלילי STS פעילים:")
        sts_lbl.setStyleSheet("font-weight: 700; font-size: 11px; color: #9CA3AF; border: none;")
        sts_lay.addWidget(sts_lbl)
        sts_row = QHBoxLayout()
        sts_row.setSpacing(6)
        for i, _sec in enumerate(STS_SECTIONS, start=1):
            btn = QPushButton(f"STS{i}")
            btn.setObjectName("stsPill")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.toggled.connect(self._on_sts_toggled)
            sts_row.addWidget(btn, stretch=1)
            self._sts_boxes.append(btn)
        sts_lay.addLayout(sts_row)

        self._sts_ov_widget = QWidget()
        ov_lay = QVBoxLayout(self._sts_ov_widget)
        ov_lay.setContentsMargins(0, 4, 0, 0)
        ov_lay.setSpacing(4)
        ov_lbl = QLabel("החלף STS מתוך Performance:")
        ov_lbl.setStyleSheet("font-weight: 700; font-size: 11px; color: #9CA3AF; border: none;")
        ov_lay.addWidget(ov_lbl)
        ov_row = QHBoxLayout()
        ov_row.setContentsMargins(0, 0, 0, 0)
        ov_row.setSpacing(5)
        self._cb_sts_slot = QComboBox()
        self._cb_sts_slot.addItems(list(STS_SECTIONS))
        self._cb_sts_slot.setFixedWidth(68)
        self._cb_sts_slot.currentIndexChanged.connect(self._sync_sts_override_ui)
        self._btn_pick_perf = QPushButton("בחר ממסך Performances...")
        self._btn_pick_perf.setObjectName("accentBtn")
        self._btn_pick_perf.clicked.connect(self._on_open_perf_picker)
        self._btn_sts_reset = QPushButton("איפוס")
        self._btn_sts_reset.setToolTip("החזר STS לברירת המחדל של המקצב")
        self._btn_sts_reset.clicked.connect(self._on_sts_override_reset)
        ov_row.addWidget(self._cb_sts_slot)
        ov_row.addWidget(self._btn_pick_perf, stretch=1)
        ov_row.addWidget(self._btn_sts_reset)
        ov_lay.addLayout(ov_row)
        sts_lay.addWidget(self._sts_ov_widget)

        lay.addWidget(self._sts_card)

        # Source-mode target selector card
        self._src_box = QFrame()
        self._src_box.setStyleSheet(card_qss)
        src_lay = QVBoxLayout(self._src_box)
        src_lay.setContentsMargins(10, 8, 10, 8)
        src_lay.setSpacing(8)

        dst_grid = QGridLayout()
        dst_grid.setSpacing(6)
        self._lbl_dst_bank = QLabel("בנק יעד:")
        self._cb_dst_bank = QComboBox()
        self._lbl_dst_page = QLabel("עמוד יעד:")
        self._cb_dst_page = QComboBox()
        self._lbl_dst_pos = QLabel("מיקום:")
        self._cb_dst_pos = QComboBox()
        self._cb_dst_pos.addItems([str(i) for i in range(1, 9)])
        for lbl in (self._lbl_dst_bank, self._lbl_dst_page, self._lbl_dst_pos):
            lbl.setStyleSheet("color: #9CA3AF; font-weight: 700; font-size: 12px; border: none;")

        dst_grid.addWidget(self._lbl_dst_bank, 0, 0)
        dst_grid.addWidget(self._cb_dst_bank, 0, 1)
        dst_grid.addWidget(self._lbl_dst_page, 1, 0)
        dst_grid.addWidget(self._cb_dst_page, 1, 1)
        dst_grid.addWidget(self._lbl_dst_pos, 2, 0)
        dst_grid.addWidget(self._cb_dst_pos, 2, 1)
        dst_grid.setColumnStretch(1, 1)
        src_lay.addLayout(dst_grid)

        src_btns = QHBoxLayout()
        src_btns.setSpacing(6)
        self._src_add_btn = QPushButton("+ הוסף לסט הסופי")
        self._src_add_btn.setObjectName("primaryBuildBtn")
        self._src_add_btn.clicked.connect(lambda: self._emit_source_action(True))
        self._src_del_btn = QPushButton("הסר")
        self._src_del_btn.setObjectName("dangerBtn")
        self._src_del_btn.clicked.connect(lambda: self._emit_source_action(False))
        src_btns.addWidget(self._src_add_btn, stretch=1)
        src_btns.addWidget(self._src_del_btn)
        src_lay.addLayout(src_btns)
        lay.addWidget(self._src_box)

        self._collision_box = QFrame()
        self._collision_box.setStyleSheet(card_qss)
        self._collision_lay = QVBoxLayout(self._collision_box)
        self._collision_lay.setContentsMargins(10, 8, 10, 8)
        self._collision_lay.setSpacing(6)
        self._collision_box.setVisible(False)
        lay.addWidget(self._collision_box)

        details_card = QFrame()
        details_card.setStyleSheet(card_qss)
        details_lay = QVBoxLayout(details_card)
        details_lay.setContentsMargins(10, 8, 10, 8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent; border: none;")
        self._body_lbl = QLabel("")
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setTextFormat(Qt.TextFormat.RichText)
        self._body_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        self._body_lbl.setStyleSheet("color: #D1D5DB; font-size: 12px; border: none; background: transparent;")
        scroll.setWidget(self._body_lbl)
        details_lay.addWidget(scroll)
        lay.addWidget(details_card, stretch=1)

        self._remove_btn = QPushButton("הסר פריט מהסט הסופי")
        self._remove_btn.setObjectName("dangerBtn")
        self._remove_btn.clicked.connect(self._on_remove_item)
        lay.addWidget(self._remove_btn)

    def set_perf_choices(self, tabs_data: Sequence[Tuple[str, Sequence[PerfChoice]]]) -> None:
        self._perf_tabs_data = list(tabs_data)
        self._perf_labels.clear()
        for _title, items in tabs_data:
            for sn, bf, sl, nm in items:
                self._perf_labels[(sn, bf.upper(), sl)] = nm
        self._sync_sts_override_ui()

    def set_target_choices(self, banks: Sequence[Tuple[str, str]], n_pages: int) -> None:
        self._cb_dst_bank.clear()
        for bf, lbl in banks:
            self._cb_dst_bank.addItem(lbl, bf.upper())
        self._cb_dst_page.clear()
        self._cb_dst_page.addItems([f"P{i + 1}" for i in range(n_pages)])

    def update_state(
        self,
        kind: str,
        kind_title: str,
        banks: Sequence[Tuple[str, str]],
        n_pages: int,
        cur_bank: str,
        cur_page: int,
        selected_slot: Optional[int],
        active_focus: str,
        slots_map: KindSlotsMap,
        bank_names: Dict[str, str],
        target_pcm_ref_count: Dict[bytes, int],
    ) -> None:
        self._current_kind = kind
        self._cur_bank = cur_bank
        self._cur_page = cur_page
        self._selected_slot = selected_slot
        self._active_focus = active_focus
        self._target_pcm_ref_count = target_pcm_ref_count
        self._cur_entries = (
            slots_map.get((cur_bank, cur_page * 8 + selected_slot), [])
            if selected_slot is not None
            else []
        )
        bank_lbl = next((lbl for bf, lbl in banks if bf.upper() == cur_bank), cur_bank)

        if self._mode == "source":
            self._render_source(kind, kind_title, bank_lbl, n_pages, slots_map, bank_names)
        else:
            self._render_target(kind, kind_title, bank_lbl, n_pages, slots_map, bank_names)

    @staticmethod
    def _ltr(val: object) -> str:
        return f"\u2066{val}\u2069"

    @staticmethod
    def _rtl_doc(body_html: str) -> str:
        return f"<div style='text-align: right; line-height: 1.6;'>{body_html}</div>"

    @staticmethod
    def _kv_rows(rows: Sequence[Tuple[str, str]]) -> str:
        return "".join(
            f"<div style='margin-bottom: 4px;'><span style='color:#9CA3AF;'><b>{k}:</b></span> &nbsp;{v}</div>"
            for k, v in rows
        )

    def _sync_sts_boxes(
        self,
        mask: Tuple[str, ...],
        sts_names: Optional[Dict[str, str]] = None,
        sts_overrides: Optional[Dict[str, Tuple[str, str, int]]] = None,
    ) -> None:
        for i, (sec, cb) in enumerate(zip(STS_SECTIONS, self._sts_boxes), start=1):
            cb.blockSignals(True)
            cb.setChecked(sec in mask)
            cb.blockSignals(False)
            ov = sts_overrides.get(sec) if sts_overrides else None
            if ov is not None:
                ov_lbl = self._perf_labels.get(ov, f"{ov[0]}:{ov[1]}")
                cb.setToolTip(f"STS{i}: {ov_lbl} (מ-Performance)")
            elif sts_names and sts_names.get(sec):
                cb.setToolTip(f"STS{i}: {sts_names[sec]}")
            else:
                cb.setToolTip(f"STS{i}")

    def _sync_sts_override_ui(self) -> None:
        if (
            self._current_kind != "style"
            or self._active_focus != "item"
            or len(self._cur_entries) != 1
        ):
            self._sts_ov_widget.setVisible(False)
            return
        info = self._cur_entries[0]
        can_edit = self._mode == "target" or info.is_selected
        self._sts_ov_widget.setVisible(can_edit)
        if not can_edit:
            return
        is_v1 = not info.format_name or info.format_name == "PerfV1.0"
        self._cb_sts_slot.setEnabled(is_v1)
        self._btn_pick_perf.setEnabled(is_v1 and bool(self._perf_tabs_data))
        if not is_v1:
            self._btn_pick_perf.setToolTip("החלפת STS זמינה רק במקצבי PerfV1.0 (Pa600)")
            self._btn_sts_reset.setEnabled(False)
            return
        self._btn_pick_perf.setToolTip("")
        sec = self._cb_sts_slot.currentText() or "STS1"
        ov = info.sts_overrides.get(sec)
        self._btn_sts_reset.setEnabled(ov is not None)

    def _format_sts_names_html(self, info: PreviewSlotInfo) -> str:
        lines: List[str] = []
        for sec in STS_SECTIONS:
            ov = info.sts_overrides.get(sec)
            if ov is not None:
                lbl = self._perf_labels.get(ov, f"{ov[0]} / {ov[1]}[{ov[2] + 1}]")
                lines.append(
                    f"<b>{sec}:</b> <span style='color:#38BDF8;'>{self._ltr(lbl)}</span> "
                    "<span style='color:#9CA3AF;'>(Performance)</span>"
                )
            elif info.sts_names.get(sec):
                lines.append(f"<b>{sec}:</b> {self._ltr(info.sts_names[sec])}")
        if not lines:
            return ""
        return "<hr style='border:none; border-top:1px solid #3A3F47; margin:8px 0;'><b>שמות STS:</b><br>" + "<br>".join(lines)

    def _compute_group_ram_stats(self, entries: Sequence[PreviewSlotInfo]) -> Tuple[float, float, float]:
        mib_div = 1024 * 1024
        all_pcm: Dict[bytes, int] = {}
        unsel_pcm: Dict[bytes, int] = {}
        sel_pcm: Dict[bytes, int] = {}
        sel_counts: Dict[bytes, int] = {}
        for e in entries:
            all_pcm.update(e.pcm_hashes)
            if e.is_selected:
                for h, sz in e.pcm_hashes.items():
                    sel_pcm[h] = sz
                    sel_counts[h] = sel_counts.get(h, 0) + 1
            else:
                unsel_pcm.update(e.pcm_hashes)
        unique_mb = sum(all_pcm.values()) / mib_div
        add_mb = sum(sz for h, sz in unsel_pcm.items() if h not in self._target_pcm_ref_count) / mib_div
        rem_mb = (
            sum(sz for h, sz in sel_pcm.items() if self._target_pcm_ref_count.get(h, 0) == sel_counts.get(h, 0))
            / mib_div
        )
        return unique_mb, add_mb, rem_mb

    def _render_source(
        self,
        kind: str,
        kind_title: str,
        bank_lbl: str,
        _n_pages: int,
        slots_map: KindSlotsMap,
        bank_names: Dict[str, str],
    ) -> None:
        self._edit_box.setVisible(False)
        self._remove_btn.setVisible(False)
        self._collision_box.setVisible(False)
        self._sts_card.setVisible(False)
        self._src_box.setVisible(True)

        idx_bank = self._cb_dst_bank.findData(self._cur_bank)
        if idx_bank >= 0 and self._active_focus in ("bank", "page"):
            self._cb_dst_bank.setCurrentIndex(idx_bank)

        if self._active_focus == "bank":
            custom = bank_names.get(self._cur_bank, "") if kind == "style" else ""
            self._badge.setText(f"סט מקור ({self._set_name}) • בנק")
            self._title.setText(f"{bank_lbl} — {custom}" if custom else bank_lbl)
            self._lbl_dst_page.setVisible(False)
            self._cb_dst_page.setVisible(False)
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
            self._src_add_btn.setText("+ העתק בנק שלם ליעד")
            self._src_del_btn.setText("הסר בנק")

            entries = [e for (bf, _sl), lst in slots_map.items() if bf == self._cur_bank for e in lst]
            sel_cnt = sum(1 for e in entries if e.is_selected)
            pcm_mb, add_mb, rem_mb = self._compute_group_ram_stats(entries)
            self._src_del_btn.setVisible(sel_cnt > 0)
            self._src_add_btn.setEnabled(len(entries) > 0)
            rows = [
                ("פריטים בבנק", self._ltr(len(entries))),
                ("כבר נבחרו לסט הסופי", self._ltr(sel_cnt)),
                ("נפח PCM של הבנק", self._ltr(f"{pcm_mb:.2f} MB")),
                ("תוספת נטו לסט הסופי", self._ltr(f"+{add_mb:.2f} MB")),
            ]
            if sel_cnt > 0:
                rows.append(("חיסכון בהסרת הבנק", self._ltr(f"-{rem_mb:.2f} MB")))
            self._body_lbl.setText(self._rtl_doc(self._kv_rows(rows)))
            return

        if self._active_focus == "page":
            self._badge.setText(f"סט מקור ({self._set_name}) • עמוד")
            self._title.setText(f"{bank_lbl} | עמוד {self._ltr(f'P{self._cur_page + 1}')}")
            self._lbl_dst_page.setVisible(True)
            self._cb_dst_page.setVisible(True)
            self._cb_dst_page.setCurrentIndex(self._cur_page)
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
            self._src_add_btn.setText("+ העתק עמוד שלם ליעד")
            self._src_del_btn.setText("הסר עמוד")

            base_slot = self._cur_page * 8
            entries = [e for i in range(8) for e in slots_map.get((self._cur_bank, base_slot + i), [])]
            sel_cnt = sum(1 for e in entries if e.is_selected)
            pcm_mb, add_mb, rem_mb = self._compute_group_ram_stats(entries)
            self._src_del_btn.setVisible(sel_cnt > 0)
            self._src_add_btn.setEnabled(len(entries) > 0)
            rows = [
                ("פריטים בעמוד", self._ltr(f"{len(entries)} / 8")),
                ("כבר נבחרו לסט הסופי", self._ltr(sel_cnt)),
                ("נפח PCM של העמוד", self._ltr(f"{pcm_mb:.2f} MB")),
                ("תוספת נטו לסט הסופי", self._ltr(f"+{add_mb:.2f} MB")),
            ]
            if sel_cnt > 0:
                rows.append(("חיסכון בהסרת העמוד", self._ltr(f"-{rem_mb:.2f} MB")))
            self._body_lbl.setText(self._rtl_doc(self._kv_rows(rows)))
            return

        slot_num = (self._selected_slot or 0) + 1
        self._badge.setText(f"סט מקור ({self._set_name}) • {kind_title}")
        if not self._cur_entries:
            self._title.setText(f"{bank_lbl} | {self._ltr(f'P{self._cur_page + 1}')} | מיקום {slot_num}")
            self._src_box.setVisible(False)
            self._body_lbl.setText(self._rtl_doc("משבצת ריקה בסט המקור."))
            return

        info = self._cur_entries[0]
        self._title.setText(info.name)
        self._sts_card.setVisible(kind == "style")
        if kind == "style":
            self._sync_sts_boxes(info.sts_mask, info.sts_names, info.sts_overrides)
            self._sync_sts_override_ui()

        self._lbl_dst_page.setVisible(True)
        self._cb_dst_page.setVisible(True)
        self._lbl_dst_pos.setVisible(True)
        self._cb_dst_pos.setVisible(True)

        tgt_bank = info.dst_bank or self._cur_bank
        tgt_slot = info.dst_slot if info.dst_slot is not None else (self._cur_page * 8 + (self._selected_slot or 0))
        tgt_page_lbl, tgt_pos = slot_to_page_pos(tgt_slot)
        bi = self._cb_dst_bank.findData(tgt_bank.upper())
        if bi >= 0:
            self._cb_dst_bank.setCurrentIndex(bi)
        self._cb_dst_page.setCurrentText(tgt_page_lbl)
        self._cb_dst_pos.setCurrentText(str(tgt_pos))

        self._src_add_btn.setEnabled(True)
        self._src_add_btn.setText("עדכן מיקום יעד" if info.is_selected else "+ הוסף לסט הסופי")
        self._src_del_btn.setVisible(info.is_selected)
        self._src_del_btn.setText("הסר מהסט")

        delta_key = "חיסכון בהסרה" if info.is_selected else "תוספת נטו ל-RAM"
        delta_val = self._ltr(f"-{info.net_mb:.2f} MB" if info.is_selected else f"+{info.net_mb:.2f} MB")
        status_lbl = "<span style='color:#34D399; font-weight:bold;'>כלול בסט הסופי</span>" if info.is_selected else "טרם נבחר"
        html = self._kv_rows([
            ("סטטוס", status_lbl),
            ("מיקום מקור", self._ltr(info.source_loc)),
            ("משקל גולמי", self._ltr(f"{info.raw_mb:.2f} MB")),
            (delta_key, delta_val),
        ])
        if kind == "style":
            html += self._format_sts_names_html(info)
        if info.sounds_summary:
            html += f"<hr style='border:none; border-top:1px solid #3A3F47; margin:8px 0;'><b>סאונדים בשימוש:</b><br><div dir='ltr' style='text-align:left;'>{info.sounds_summary}</div>"
        self._body_lbl.setText(self._rtl_doc(html))

    def _render_target(
        self,
        kind: str,
        kind_title: str,
        bank_lbl: str,
        n_pages: int,
        slots_map: KindSlotsMap,
        bank_names: Dict[str, str],
    ) -> None:
        self._src_box.setVisible(False)
        self._sts_card.setVisible(False)
        self._edit_box.setVisible(False)
        self._collision_box.setVisible(False)
        self._remove_btn.setVisible(False)
        max_slots = n_pages * 8

        if self._active_focus == "bank":
            self._badge.setText(f"הסט הסופי • מאפייני בנק ({kind_title})")
            custom = bank_names.get(self._cur_bank, "") if kind == "style" else ""
            self._title.setText(f"{bank_lbl} — {custom}" if custom else bank_lbl)

            bank_entries = [e for (bf, _sl), lst in slots_map.items() if bf == self._cur_bank for e in lst]
            occupied = sum(1 for (bf, _sl) in slots_map if bf == self._cur_bank)
            pcm_mb, _, _ = self._compute_group_ram_stats(bank_entries)
            src_sets = list(dict.fromkeys(e.source_set for e in bank_entries))

            if kind == "style" and self._cur_bank.startswith("FAVORITE"):
                self._edit_box.setVisible(True)
                self._name_edit.setPlaceholderText("שם בנק מותאם (עד 17 תווים)...")
                self._name_edit.setText(custom)
                self._save_btn.setText("עדכן שם בנק")

            if occupied > 0:
                self._remove_btn.setText("רוקן בנק מהסט הסופי")
                self._remove_btn.setVisible(True)

            self._body_lbl.setText(
                self._rtl_doc(
                    self._kv_rows([
                        ("קובץ יעד", self._ltr(self._cur_bank)),
                        ("משבצות תפוסות", self._ltr(f"{occupied} / {max_slots}")),
                        ("נפח PCM ייחודי", self._ltr(f"{pcm_mb:.2f} MB")),
                        ("סטי מקור", self._ltr(", ".join(src_sets)) if src_sets else "אין פריטים"),
                    ])
                )
            )
            return

        if self._active_focus == "page":
            self._badge.setText(f"הסט הסופי • מאפייני עמוד ({kind_title})")
            self._title.setText(f"{bank_lbl} | עמוד {self._ltr(f'P{self._cur_page + 1}')}")
            base_slot = self._cur_page * 8
            page_entries: List[PreviewSlotInfo] = []
            occupied = 0
            slot_lines: List[str] = []
            for i in range(8):
                entries = slots_map.get((self._cur_bank, base_slot + i), [])
                if entries:
                    occupied += 1
                    page_entries.extend(entries)
                    if len(entries) == 1:
                        slot_lines.append(
                            f"• <b>{i + 1}:</b> {self._ltr(entries[0].name)} <span style='color:#9CA3AF;'>({self._ltr(entries[0].source_set)})</span>"
                        )
                    else:
                        slot_lines.append(f"• <b>{i + 1}:</b> <span style='color:#F87171;'>התנגשות ({len(entries)})</span>")
                else:
                    slot_lines.append(f"• <b>{i + 1}:</b> <span style='color:#6B7280'>ריק</span>")

            pcm_mb, _, _ = self._compute_group_ram_stats(page_entries)
            html = self._kv_rows([
                ("משבצות תפוסות", self._ltr(f"{occupied} / 8")),
                ("נפח PCM ייחודי", self._ltr(f"{pcm_mb:.2f} MB")),
            ])
            html += "<hr style='border:none; border-top:1px solid #3A3F47; margin:8px 0;'>" + "<br>".join(slot_lines)
            self._body_lbl.setText(self._rtl_doc(html))
            return

        slot_num = (self._selected_slot or 0) + 1
        self._badge.setText(f"הסט הסופי • מאפייני פריט ({kind_title})")
        if not self._cur_entries:
            self._title.setText(f"{bank_lbl} | {self._ltr(f'P{self._cur_page + 1}')} | מיקום {slot_num}")
            self._body_lbl.setText(self._rtl_doc("משבצת ריקה בסט הסופי."))
            return

        if len(self._cur_entries) > 1:
            self._title.setText(f"התנגשות במיקום {slot_num} ({len(self._cur_entries)} פריטים)")
            self._rebuild_collision_box()
            lines = [
                f"• <b>{self._ltr(e.name)}</b> — {self._ltr(f'{e.source_set} ({e.source_loc})')}"
                for e in self._cur_entries
            ]
            self._body_lbl.setText(self._rtl_doc("<br>".join(lines)))
            return

        info = self._cur_entries[0]
        self._title.setText(info.name)
        self._edit_box.setVisible(True)
        self._name_edit.setPlaceholderText("שם הפריט (עד 17 תווים)...")
        self._name_edit.setText(info.name)
        self._save_btn.setText("עדכן שם")
        self._sts_card.setVisible(kind == "style")
        if kind == "style":
            self._sync_sts_boxes(info.sts_mask, info.sts_names, info.sts_overrides)
            self._sync_sts_override_ui()
        self._remove_btn.setText("הסר פריט מהסט הסופי")
        self._remove_btn.setVisible(True)

        html = self._kv_rows([
            ("מיקום יעד", self._ltr(f"{bank_lbl} | P{self._cur_page + 1} | {slot_num}")),
            ("סט מקור", self._ltr(info.source_set)),
            ("מיקום מקור", self._ltr(info.source_loc)),
            ("שם מקורי", self._ltr(info.orig_name)),
            ("נפח גולמי", self._ltr(f"{info.raw_mb:.2f} MB")),
            ("חיסכון RAM בהסרה", self._ltr(f"-{info.net_mb:.2f} MB")),
        ])
        if kind == "style":
            html += self._format_sts_names_html(info)
        if info.sounds_summary:
            html += f"<hr style='border:none; border-top:1px solid #3A3F47; margin:8px 0;'><b>סאונדים בשימוש:</b><br><div dir='ltr' style='text-align:left;'>{info.sounds_summary}</div>"
        self._body_lbl.setText(self._rtl_doc(html))

    def _on_save_name(self) -> None:
        new_name = self._name_edit.text().strip().encode("ascii", errors="replace").decode("ascii")[:17]
        if self._active_focus == "bank" and self._current_kind == "style":
            if self._cur_bank.startswith("FAVORITE"):
                self.bank_name_changed.emit(self._cur_bank, new_name)
        elif self._active_focus == "item" and new_name and len(self._cur_entries) == 1:
            self.item_renamed.emit(self._current_kind, self._cur_entries[0].item_index, new_name)

    def _rebuild_collision_box(self) -> None:
        while self._collision_lay.count():
            item = self._collision_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                while sub.count():
                    sw = sub.takeAt(0).widget()
                    if sw is not None:
                        sw.deleteLater()
        hdr = QLabel("פתרון התנגשות — הסר פריטים מיותרים:")
        hdr.setStyleSheet("font-weight: 700; font-size: 11px; color: #F87171; border: none;")
        self._collision_lay.addWidget(hdr)
        for entry in self._cur_entries:
            row = QHBoxLayout()
            row.setSpacing(6)
            lbl = QLabel(f"{entry.name} ({entry.source_set})")
            lbl.setStyleSheet("color: #E5E7EB; font-size: 12px; border: none;")
            lbl.setWordWrap(True)
            btn = QPushButton("הסר")
            btn.setObjectName("dangerBtn")
            btn.setFixedWidth(56)
            btn.clicked.connect(lambda _c, idx=entry.item_index: self.item_removed.emit(self._current_kind, idx))
            row.addWidget(lbl, stretch=1)
            row.addWidget(btn)
            self._collision_lay.addLayout(row)
        self._collision_box.setVisible(True)

    def _on_remove_item(self) -> None:
        if self._active_focus == "bank":
            self.bank_removed.emit(self._current_kind, self._cur_bank)
        elif self._active_focus == "item" and len(self._cur_entries) == 1:
            self.item_removed.emit(self._current_kind, self._cur_entries[0].item_index)

    def _on_sts_toggled(self) -> None:
        if self._current_kind != "style" or self._active_focus != "item" or len(self._cur_entries) != 1:
            return
        if self._mode == "source" and not self._cur_entries[0].is_selected:
            return
        mask = tuple(sec for sec, cb in zip(STS_SECTIONS, self._sts_boxes) if cb.isChecked())
        self.item_sts_changed.emit("style", self._cur_entries[0].item_index, mask)

    def _on_open_perf_picker(self) -> None:
        if self._current_kind != "style" or self._active_focus != "item" or len(self._cur_entries) != 1:
            return
        if self._mode == "source" and not self._cur_entries[0].is_selected:
            return
        sec = self._cb_sts_slot.currentText() or "STS1"
        cur_ov = self._cur_entries[0].sts_overrides.get(sec)
        dlg = PerfPickerDialog(sec, self._perf_tabs_data, current_override=cur_ov, parent=self)
        if dlg.exec():
            if dlg.revert_to_default:
                self.item_sts_override_changed.emit("style", self._cur_entries[0].item_index, sec, None)
            elif dlg.chosen_perf_ref is not None:
                self.item_sts_override_changed.emit(
                    "style", self._cur_entries[0].item_index, sec, dlg.chosen_perf_ref
                )

    def _on_sts_override_reset(self) -> None:
        if self._current_kind != "style" or self._active_focus != "item" or len(self._cur_entries) != 1:
            return
        if self._mode == "source" and not self._cur_entries[0].is_selected:
            return
        sec = self._cb_sts_slot.currentText() or "STS1"
        self.item_sts_override_changed.emit("style", self._cur_entries[0].item_index, sec, None)

    def _emit_source_action(self, add: bool) -> None:
        if self._mode != "source":
            return
        kind = self._current_kind
        dst_bank = str(self._cb_dst_bank.currentData() or self._cur_bank)
        if self._active_focus == "bank":
            self.source_bank_action.emit(kind, self._cur_bank, dst_bank, add)
        elif self._active_focus == "page":
            self.source_page_action.emit(
                kind, self._cur_bank, self._cur_page, dst_bank, max(0, self._cb_dst_page.currentIndex()), add
            )
        elif self._active_focus == "item" and len(self._cur_entries) == 1:
            dst_slot = page_pos_to_slot(self._cb_dst_page.currentText(), int(self._cb_dst_pos.currentText()))
            mask = (
                tuple(sec for sec, cb in zip(STS_SECTIONS, self._sts_boxes) if cb.isChecked())
                if kind == "style"
                else STS_SECTIONS
            )
            self.source_item_action.emit(kind, self._cur_entries[0].item_index, dst_bank, dst_slot, mask, add)
