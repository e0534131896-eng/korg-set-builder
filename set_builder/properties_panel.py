"""Side Properties / Copy Panel for the Pa600 OrganPreviewWidget."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QStandardItemModel
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .models import STS_SECTIONS, slot_to_page_pos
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
    tempo: Optional[int] = None
    default_tempo: Optional[int] = None
    pad_volume_pct: int = 100
    accompaniment_raw_mb: Optional[float] = None
    sts_breakdown: Dict[str, Tuple[float, List[Tuple[str, float]]]] = field(default_factory=dict)


KindSlotsMap = Dict[Tuple[str, int], List[PreviewSlotInfo]]


def _set_combo_item_state(combo: QComboBox, index: int, text: str, enabled: bool) -> None:
    """Update a QComboBox item's display text and enabled state."""
    combo.setItemText(index, text)
    model = combo.model()
    if isinstance(model, QStandardItemModel):
        item = model.item(index)
        if item is not None:
            flags = item.flags()
            item.setFlags(flags | Qt.ItemFlag.ItemIsEnabled if enabled else flags & ~Qt.ItemFlag.ItemIsEnabled)


def _populate_target_combos(
    cb_bank: QComboBox,
    cb_page: QComboBox,
    cb_pos: QComboBox,
    banks: Sequence[Tuple[str, str]],
    n_pages: int,
    occupied_slots: Set[Tuple[str, int]],
    has_occupancy: bool,
) -> None:
    """Populate bank, page, and slot combos, disabling fully occupied banks."""
    cb_bank.blockSignals(True)
    cb_bank.clear()
    for i, (bf, lbl) in enumerate(banks):
        bf_u = bf.upper()
        bank_full = has_occupancy and n_pages > 0 and all(
            (bf_u, s) in occupied_slots for s in range(n_pages * 8)
        )
        cb_bank.addItem(f"{lbl} (מלא)" if bank_full else lbl, bf_u)
        _set_combo_item_state(cb_bank, i, f"{lbl} (מלא)" if bank_full else lbl, not bank_full)
    cb_bank.blockSignals(False)

    cb_page.blockSignals(True)
    cb_page.clear()
    cb_page.addItems([f"P{i + 1}" for i in range(n_pages)])
    cb_page.blockSignals(False)

    if cb_pos.count() != 8:
        cb_pos.blockSignals(True)
        cb_pos.clear()
        cb_pos.addItems([str(i) for i in range(1, 9)])
        cb_pos.blockSignals(False)


def _refresh_target_page_and_pos_combos(
    cb_bank: QComboBox,
    cb_page: QComboBox,
    cb_pos: QComboBox,
    n_pages: int,
    occupied_slots: Set[Tuple[str, int]],
    has_occupancy: bool,
) -> None:
    """Update page and slot enabled states for the currently selected target bank/page."""
    bank_file = str(cb_bank.currentData() or "").upper()
    for p_idx in range(n_pages):
        page_full = has_occupancy and all(
            (bank_file, p_idx * 8 + pos) in occupied_slots for pos in range(8)
        )
        _set_combo_item_state(cb_page, p_idx, f"P{p_idx + 1} (מלא)" if page_full else f"P{p_idx + 1}", not page_full)

    p_idx = max(0, cb_page.currentIndex())
    for pos in range(8):
        occ = has_occupancy and (bank_file, p_idx * 8 + pos) in occupied_slots
        _set_combo_item_state(cb_pos, pos, f"{pos + 1} (תפוס)" if occ else str(pos + 1), not occ)


class _MoveTargetDialog(QDialog):
    """Dialog for moving a target item to a different bank, page, and slot."""

    def __init__(
        self,
        banks: Sequence[Tuple[str, str]],
        n_pages: int,
        cur_bank: str,
        cur_slot: int,
        occupied_slots: Set[Tuple[str, int]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("העבר פריט למיקום יעד")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setMinimumWidth(300)
        self._n_pages = n_pages
        self._occupied = occupied_slots

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        grid = QGridLayout()
        grid.setSpacing(8)
        self._cb_bank = QComboBox()
        self._cb_page = QComboBox()
        self._cb_pos = QComboBox()
        _populate_target_combos(self._cb_bank, self._cb_page, self._cb_pos, banks, n_pages, occupied_slots, True)

        bi = self._cb_bank.findData(cur_bank.upper())
        if bi >= 0:
            self._cb_bank.setCurrentIndex(bi)
        self._cb_page.setCurrentIndex(max(0, min(n_pages - 1, cur_slot // 8)))
        self._cb_pos.setCurrentIndex(cur_slot % 8)
        _refresh_target_page_and_pos_combos(
            self._cb_bank, self._cb_page, self._cb_pos, n_pages, occupied_slots, True
        )

        self._cb_bank.currentIndexChanged.connect(self._on_bank_or_page_changed)
        self._cb_page.currentIndexChanged.connect(self._on_bank_or_page_changed)

        grid.addWidget(QLabel("בנק יעד:"), 0, 0)
        grid.addWidget(self._cb_bank, 0, 1)
        grid.addWidget(QLabel("עמוד יעד:"), 1, 0)
        grid.addWidget(self._cb_page, 1, 1)
        grid.addWidget(QLabel("מיקום:"), 2, 0)
        grid.addWidget(self._cb_pos, 2, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_bank_or_page_changed(self) -> None:
        _refresh_target_page_and_pos_combos(
            self._cb_bank, self._cb_page, self._cb_pos, self._n_pages, self._occupied, True
        )

    def chosen_location(self) -> Tuple[str, int]:
        bank = str(self._cb_bank.currentData() or "")
        slot = max(0, self._cb_page.currentIndex()) * 8 + max(0, self._cb_pos.currentIndex())
        return bank, slot


class PropertiesPanel(QFrame):
    """Context-sensitive Properties & Copy/Edit panel for Bank, Page, or Item."""

    item_renamed = pyqtSignal(str, int, str)
    item_removed = pyqtSignal(str, int)
    bank_removed = pyqtSignal(str, str)
    target_page_removed = pyqtSignal(str, str, int)
    target_item_moved = pyqtSignal(str, int, str, int)
    target_pad_volume_changed = pyqtSignal(int, int)
    target_tempo_changed = pyqtSignal(int, int)
    target_tempo_reset = pyqtSignal(int)
    target_batch_tempo_requested = pyqtSignal(object)
    bank_name_changed = pyqtSignal(str, str)
    source_bank_action = pyqtSignal(str, str, str, bool)
    source_page_action = pyqtSignal(str, str, int, str, int, bool)
    source_bank_sts_action = pyqtSignal(str, str, str, tuple, bool)
    source_page_sts_action = pyqtSignal(str, str, int, str, int, tuple, bool)
    source_multi_copy_requested = pyqtSignal(str, int, str)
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
        self._batch_sts_boxes: List[QCheckBox] = []
        self._perf_labels: Dict[Tuple[str, str, int], str] = {}
        self._perf_tabs_data: List[Tuple[str, Sequence[PerfChoice]]] = []
        self._target_banks: List[Tuple[str, str]] = []
        self._target_n_pages = 0
        self._occupied_slots: Set[Tuple[str, int]] = set()
        self._has_occupancy = False
        self._cur_banks: List[Tuple[str, str]] = []
        self._cur_n_pages = 0
        self._cur_slots_map: KindSlotsMap = {}
        self._multi_count = 0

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
        self._title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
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

        # Target-mode move + tempo + pad volume controls
        self._move_btn = QPushButton("העבר למיקום...")
        self._move_btn.setObjectName("accentBtn")
        self._move_btn.clicked.connect(self._on_move_item)
        self._move_btn.setVisible(False)
        lay.addWidget(self._move_btn)

        self._tempo_card = QFrame()
        self._tempo_card.setStyleSheet(card_qss)
        tempo_outer = QVBoxLayout(self._tempo_card)
        tempo_outer.setContentsMargins(10, 8, 10, 8)
        tempo_outer.setSpacing(6)
        tempo_row = QHBoxLayout()
        tempo_row.setSpacing(6)
        tempo_lbl = QLabel("טמפו:")
        tempo_lbl.setStyleSheet("font-weight: 700; font-size: 12px; color: #9CA3AF; border: none;")
        self._tempo_spin = QSpinBox()
        self._tempo_spin.setRange(30, 250)
        self._tempo_spin.setSuffix(" BPM")
        self._tempo_spin.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._tempo_spin.valueChanged.connect(self._on_tempo_changed)
        self._tempo_apply_btn = QPushButton("החל")
        self._tempo_apply_btn.setObjectName("accentBtn")
        self._tempo_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tempo_apply_btn.clicked.connect(lambda: self.target_batch_tempo_requested.emit(self._tempo_spin.value()))
        self._tempo_apply_btn.setVisible(False)
        self._tempo_reset_btn = QPushButton("איפוס")
        self._tempo_reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tempo_reset_btn.clicked.connect(self._on_tempo_reset_clicked)
        tempo_row.addWidget(tempo_lbl)
        tempo_row.addWidget(self._tempo_spin, stretch=1)
        tempo_row.addWidget(self._tempo_apply_btn)
        tempo_row.addWidget(self._tempo_reset_btn)
        tempo_outer.addLayout(tempo_row)
        self._tempo_default_lbl = QLabel("")
        self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
        tempo_outer.addWidget(self._tempo_default_lbl)
        self._tempo_card.setVisible(False)
        lay.addWidget(self._tempo_card)

        self._pad_vol_card = QFrame()
        self._pad_vol_card.setStyleSheet(card_qss)
        pad_vol_lay = QVBoxLayout(self._pad_vol_card)
        pad_vol_lay.setContentsMargins(10, 6, 10, 6)
        pad_vol_lay.setSpacing(4)
        pad_vol_hdr = QLabel("עוצמת פאד יחסית:")
        pad_vol_hdr.setStyleSheet("font-weight: 700; font-size: 11px; color: #9CA3AF; border: none;")
        pad_vol_lay.addWidget(pad_vol_hdr)
        pad_vol_row = QHBoxLayout()
        pad_vol_row.setSpacing(6)
        self._pad_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._pad_vol_slider.setRange(0, 200)
        self._pad_vol_slider.setValue(100)
        self._pad_vol_slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._pad_vol_slider.valueChanged.connect(self._on_pad_volume_changed)
        self._pad_vol_lbl = QLabel("100%")
        self._pad_vol_lbl.setFixedWidth(42)
        self._pad_vol_lbl.setStyleSheet("color: #E5E7EB; font-weight: 700; font-size: 12px; border: none;")
        self._pad_vol_reset_btn = QPushButton("איפוס")
        self._pad_vol_reset_btn.clicked.connect(self._on_pad_volume_reset)
        pad_vol_row.addWidget(self._pad_vol_slider, stretch=1)
        pad_vol_row.addWidget(self._pad_vol_lbl)
        pad_vol_row.addWidget(self._pad_vol_reset_btn)
        pad_vol_lay.addLayout(pad_vol_row)
        self._pad_vol_card.setVisible(False)
        lay.addWidget(self._pad_vol_card)

        # Shared STS Performance override card
        self._sts_card = QFrame()
        self._sts_card.setStyleSheet(card_qss)
        sts_lay = QVBoxLayout(self._sts_card)
        sts_lay.setContentsMargins(10, 8, 10, 8)
        sts_lay.setSpacing(6)

        self._sts_ov_widget = QWidget()
        ov_lay = QVBoxLayout(self._sts_ov_widget)
        ov_lay.setContentsMargins(0, 0, 0, 0)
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
        self._cb_dst_bank.currentIndexChanged.connect(self._on_dst_bank_or_page_changed)
        self._cb_dst_page.currentIndexChanged.connect(self._on_dst_bank_or_page_changed)
        self._cb_dst_pos.currentIndexChanged.connect(self._update_source_copy_availability)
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

        self._batch_sts_widget = QWidget()
        self._batch_sts_widget.setVisible(False)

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

        self._src_multi_box = QWidget()
        multi_lay = QVBoxLayout(self._src_multi_box)
        multi_lay.setContentsMargins(0, 0, 0, 0)
        multi_lay.setSpacing(6)
        self._cb_multi_mode = QComboBox()
        self._cb_multi_mode.addItem("מלא משבצות פנויות (מהעמוד והלאה)", "fill_free")
        self._cb_multi_mode.addItem("שמור על מיקום יחסי בעמוד (חסום התנגשות)", "keep_pos")
        self._cb_multi_mode.setToolTip("איך לשבץ את המקצבים המסומנים בעמוד היעד")
        self._src_multi_btn = QPushButton("העתק מסומנים ליעד")
        self._src_multi_btn.setObjectName("primaryBuildBtn")
        self._src_multi_btn.clicked.connect(self._on_multi_copy)
        multi_lay.addWidget(self._cb_multi_mode)
        multi_lay.addWidget(self._src_multi_btn)
        self._src_multi_box.setVisible(False)
        lay.addWidget(self._src_multi_box)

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
        self._body_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._body_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        self._body_lbl.setStyleSheet("color: #D1D5DB; font-size: 12px; border: none; background: transparent;")
        scroll.setWidget(self._body_lbl)
        details_lay.addWidget(scroll)
        lay.addWidget(details_card, stretch=1)

        remove_row = QHBoxLayout()
        remove_row.setSpacing(6)
        self._remove_btn = QPushButton("הסר פריט מהסט הסופי")
        self._remove_btn.setObjectName("dangerBtn")
        self._remove_btn.clicked.connect(self._on_remove_item)
        self._remove_page_btn = QPushButton("רוקן עמוד")
        self._remove_page_btn.setObjectName("dangerBtn")
        self._remove_page_btn.clicked.connect(self._on_remove_page)
        self._remove_page_btn.setVisible(False)
        remove_row.addWidget(self._remove_btn, stretch=1)
        remove_row.addWidget(self._remove_page_btn, stretch=1)
        lay.addLayout(remove_row)

    def set_perf_choices(self, tabs_data: Sequence[Tuple[str, Sequence[PerfChoice]]]) -> None:
        self._perf_tabs_data = list(tabs_data)
        self._perf_labels.clear()
        for _title, items in tabs_data:
            for sn, bf, sl, nm in items:
                self._perf_labels[(sn, bf.upper(), sl)] = nm
        self._sync_sts_override_ui()

    def set_target_choices(
        self,
        banks: Sequence[Tuple[str, str]],
        n_pages: int,
        occupied_slots: Optional[Set[Tuple[str, int]]] = None,
    ) -> None:
        self._target_banks = list(banks)
        self._target_n_pages = n_pages
        self._has_occupancy = occupied_slots is not None
        self._occupied_slots = {(bf.upper(), sl) for bf, sl in occupied_slots} if occupied_slots is not None else set()
        _populate_target_combos(
            self._cb_dst_bank,
            self._cb_dst_page,
            self._cb_dst_pos,
            self._target_banks,
            n_pages,
            self._occupied_slots,
            self._has_occupancy,
        )
        self._refresh_target_combo_states()

    def _on_dst_bank_or_page_changed(self) -> None:
        self._refresh_target_combo_states()
        self._update_source_copy_availability()

    def _refresh_target_combo_states(self) -> None:
        if self._has_occupancy and self._target_n_pages > 0:
            total_slots = self._target_n_pages * 8
            for i, (bf, lbl) in enumerate(self._target_banks):
                bf_u = bf.upper()
                occ_cnt = sum(1 for s in range(total_slots) if (bf_u, s) in self._occupied_slots)
                bank_full = occ_cnt >= total_slots
                bank_busy = occ_cnt > 0
                if self._active_focus == "bank":
                    txt = f"{lbl} (מלא)" if bank_full else (f"{lbl} (תפוס)" if bank_busy else lbl)
                    _set_combo_item_state(self._cb_dst_bank, i, txt, not bank_busy)
                else:
                    _set_combo_item_state(self._cb_dst_bank, i, f"{lbl} (מלא)" if bank_full else lbl, not bank_full)

        _refresh_target_page_and_pos_combos(
            self._cb_dst_bank,
            self._cb_dst_page,
            self._cb_dst_pos,
            self._target_n_pages,
            self._occupied_slots,
            self._has_occupancy,
        )

    def _update_source_copy_availability(self) -> None:
        """Disable source copy button with explanation if the chosen target slot(s) already collide."""
        if self._mode != "source":
            return
        dst_bank = str(self._cb_dst_bank.currentData() or self._cur_bank).upper()
        dst_page = max(0, self._cb_dst_page.currentIndex())
        dst_pos = max(0, self._cb_dst_pos.currentIndex())

        has_items = True
        has_collision = False
        normal_text = "+ הוסף לסט הסופי"

        if self._active_focus == "bank":
            normal_text = "+ העתק בנק שלם ליעד"
            bank_items = [
                (sl, e)
                for (bf, sl), lst in self._cur_slots_map.items()
                if bf == self._cur_bank
                for e in lst
            ]
            has_items = len(bank_items) > 0
            if self._has_occupancy:
                has_collision = any(
                    (dst_bank, sl) in self._occupied_slots
                    and not (
                        e.is_selected
                        and e.dst_bank is not None
                        and e.dst_bank.upper() == dst_bank
                        and e.dst_slot == sl
                    )
                    for sl, e in bank_items
                )
        elif self._active_focus == "page":
            normal_text = "+ העתק עמוד שלם ליעד"
            base_slot = self._cur_page * 8
            page_items = [
                (i, e)
                for i in range(8)
                for e in self._cur_slots_map.get((self._cur_bank, base_slot + i), [])
            ]
            has_items = len(page_items) > 0
            if self._has_occupancy:
                has_collision = any(
                    (dst_bank, dst_page * 8 + i) in self._occupied_slots
                    and not (
                        e.is_selected
                        and e.dst_bank is not None
                        and e.dst_bank.upper() == dst_bank
                        and e.dst_slot == dst_page * 8 + i
                    )
                    for i, e in page_items
                )
        elif self._active_focus == "item" and len(self._cur_entries) == 1:
            info = self._cur_entries[0]
            normal_text = "עדכן מיקום יעד" if info.is_selected else "+ הוסף לסט הסופי"
            dst_slot = dst_page * 8 + dst_pos
            if self._has_occupancy:
                same_slot = (
                    info.is_selected
                    and info.dst_bank is not None
                    and info.dst_bank.upper() == dst_bank
                    and info.dst_slot == dst_slot
                )
                has_collision = not same_slot and (dst_bank, dst_slot) in self._occupied_slots

        if has_collision:
            self._src_add_btn.setEnabled(False)
            self._src_add_btn.setText("חסום — קיימת התנגשות ביעד")
            self._src_add_btn.setToolTip("המיקום שנבחר ביעד כבר תפוס. בחר יעד פנוי כדי להעתיק.")
        else:
            self._src_add_btn.setEnabled(has_items)
            self._src_add_btn.setText(normal_text)
            self._src_add_btn.setToolTip("")

    def set_multi_selected_count(self, count: int) -> None:
        """Update the multi-selection count and show/hide the batch copy button in source mode."""
        self._multi_count = max(0, count)
        if self._multi_count > 0:
            self._src_multi_btn.setText(f"העתק מסומנים ליעד ({self._multi_count})")
        else:
            self._src_multi_btn.setText("העתק מסומנים ליעד")
        show = self._mode == "source" and self._multi_count > 1
        self._src_multi_box.setVisible(show)
        self._src_multi_btn.setVisible(show)
        self._src_multi_btn.setEnabled(show)
        if show:
            self._src_add_btn.setVisible(False)
            self._src_del_btn.setVisible(False)
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
        elif self._mode == "source":
            self._src_add_btn.setVisible(True)
            if self._active_focus == "item" and len(self._cur_entries) == 1:
                self._src_del_btn.setVisible(self._cur_entries[0].is_selected)
                self._lbl_dst_pos.setVisible(True)
                self._cb_dst_pos.setVisible(True)

    def get_batch_sts_mask(self) -> Tuple[str, ...]:
        """Return the currently checked STS sections for batch Page/Bank copy."""
        if self._current_kind != "style":
            return STS_SECTIONS
        if not self._batch_sts_boxes:
            return STS_SECTIONS
        return tuple(sec for sec, cb in zip(STS_SECTIONS, self._batch_sts_boxes) if cb.isChecked())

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
        self._cur_banks = list(banks)
        self._cur_n_pages = n_pages
        self._cur_slots_map = slots_map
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
        self._move_btn.setVisible(False)
        self._tempo_card.setVisible(False)
        self._pad_vol_card.setVisible(False)
        self._remove_btn.setVisible(False)
        self._remove_page_btn.setVisible(False)
        self._collision_box.setVisible(False)
        self._sts_card.setVisible(False)
        self._src_box.setVisible(True)
        is_multi_source = self._multi_count > 1
        self._src_multi_box.setVisible(is_multi_source)
        self._src_multi_btn.setVisible(is_multi_source)
        self._src_add_btn.setVisible(not is_multi_source)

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
            self._batch_sts_widget.setVisible(False)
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
            self._refresh_target_combo_states()
            self._update_source_copy_availability()
            return

        if self._active_focus == "page":
            self._badge.setText(f"סט מקור ({self._set_name}) • עמוד")
            self._title.setText(f"{bank_lbl} | עמוד {self._ltr(f'P{self._cur_page + 1}')}")
            self._lbl_dst_page.setVisible(True)
            self._cb_dst_page.setVisible(True)
            self._cb_dst_page.setCurrentIndex(self._cur_page)
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
            self._batch_sts_widget.setVisible(False)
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
            self._refresh_target_combo_states()
            self._update_source_copy_availability()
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
        if kind == "style":
            self._sync_sts_override_ui()
            self._sts_card.setVisible(self._sts_ov_widget.isVisible())
        else:
            self._sts_card.setVisible(False)

        self._batch_sts_widget.setVisible(False)
        self._lbl_dst_page.setVisible(True)
        self._cb_dst_page.setVisible(True)
        self._lbl_dst_pos.setVisible(True)
        self._cb_dst_pos.setVisible(True)

        tgt_bank = info.dst_bank or self._cur_bank
        tgt_slot = info.dst_slot if info.dst_slot is not None else (self._cur_page * 8 + (self._selected_slot or 0))
        _tgt_page_lbl, tgt_pos = slot_to_page_pos(tgt_slot)
        bi = self._cb_dst_bank.findData(tgt_bank.upper())
        if bi >= 0:
            self._cb_dst_bank.setCurrentIndex(bi)
        self._cb_dst_page.setCurrentIndex(max(0, tgt_slot // 8))
        self._cb_dst_pos.setCurrentIndex(max(0, tgt_pos - 1))

        self._src_add_btn.setEnabled(True)
        self._src_add_btn.setText("עדכן מיקום יעד" if info.is_selected else "+ הוסף לסט הסופי")
        self._src_del_btn.setVisible(not is_multi_source and info.is_selected)
        self._src_del_btn.setText("הסר מהסט")
        if is_multi_source:
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
        self._refresh_target_combo_states()
        self._update_source_copy_availability()

        delta_key = "חיסכון בהסרה" if info.is_selected else "תוספת נטו ל-RAM"
        delta_val = self._ltr(f"-{info.net_mb:.2f} MB" if info.is_selected else f"+{info.net_mb:.2f} MB")
        status_lbl = "<span style='color:#34D399; font-weight:bold;'>כלול בסט הסופי</span>" if info.is_selected else "טרם נבחר"
        rows = [
            ("סטטוס", status_lbl),
            ("מיקום מקור", self._ltr(info.source_loc)),
        ]
        if kind == "style" and info.accompaniment_raw_mb is not None:
            rows.append(("משקל מקצב גולמי (ללא STS)", self._ltr(f"{info.accompaniment_raw_mb:.2f} MB")))
            rows.append(("משקל כולל (מקצב + STS)", self._ltr(f"{info.raw_mb:.2f} MB")))
        else:
            rows.append(("משקל גולמי", self._ltr(f"{info.raw_mb:.2f} MB")))
        rows.append((delta_key, delta_val))
        if kind == "style" and info.tempo is not None:
            rows.append(("טמפו", self._ltr(f"{info.tempo} BPM")))
        html = self._kv_rows(rows)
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
        self._src_multi_box.setVisible(False)
        self._src_multi_btn.setVisible(False)
        self._sts_card.setVisible(False)
        self._edit_box.setVisible(False)
        self._move_btn.setVisible(False)
        self._tempo_card.setVisible(False)
        self._pad_vol_card.setVisible(False)
        self._collision_box.setVisible(False)
        self._remove_btn.setVisible(False)
        self._remove_page_btn.setVisible(False)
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

            if kind == "style" and occupied > 0:
                self._tempo_card.setVisible(True)
                self._tempo_apply_btn.setText(f"החל על הבנק ({occupied})")
                self._tempo_apply_btn.setVisible(True)
                self._tempo_reset_btn.setEnabled(True)
                self._tempo_default_lbl.setText(f"החל טמפו אחיד על {occupied} מקצבים בבנק")
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")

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
            self._remove_page_btn.setVisible(occupied > 0)
            if kind == "style" and occupied > 0:
                self._tempo_card.setVisible(True)
                self._tempo_apply_btn.setText(f"החל על העמוד ({occupied})")
                self._tempo_apply_btn.setVisible(True)
                self._tempo_reset_btn.setEnabled(True)
                self._tempo_default_lbl.setText(f"החל טמפו אחיד על {occupied} מקצבים בעמוד")
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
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
        self._move_btn.setVisible(True)
        if kind == "style" and self._multi_count > 1:
            self._tempo_card.setVisible(True)
            self._tempo_apply_btn.setText(f"החל על {self._multi_count} נבחרים")
            self._tempo_apply_btn.setVisible(True)
            self._tempo_reset_btn.setEnabled(True)
            self._tempo_default_lbl.setText(f"נבחרו {self._multi_count} מקצבים (Ctrl+לחיצה) לעדכון טמפו")
            self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #A78BFA; border: none;")
        elif kind == "style":
            self._sync_sts_override_ui()
            self._sts_card.setVisible(self._sts_ov_widget.isVisible())
            self._tempo_card.setVisible(True)
            self._tempo_apply_btn.setVisible(False)
            cur_bpm = info.tempo if info.tempo is not None else 120
            def_bpm = info.default_tempo if info.default_tempo is not None else info.tempo
            self._tempo_spin.blockSignals(True)
            self._tempo_spin.setValue(cur_bpm)
            self._tempo_spin.blockSignals(False)
            is_modified = def_bpm is not None and cur_bpm != def_bpm
            self._tempo_reset_btn.setEnabled(is_modified)
            if def_bpm is None:
                self._tempo_default_lbl.setText("ברירת מחדל: לא זמינה")
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
            elif is_modified:
                self._tempo_default_lbl.setText(f"ברירת מחדל (מקור): {def_bpm} BPM (שונה)")
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #F59E0B; border: none;")
            else:
                self._tempo_default_lbl.setText(f"ברירת מחדל (מקור): {def_bpm} BPM (ללא שינוי)")
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #34D399; border: none;")
        elif kind == "pad":
            self._pad_vol_card.setVisible(True)
            pct = max(0, min(200, info.pad_volume_pct))
            self._pad_vol_slider.blockSignals(True)
            self._pad_vol_slider.setValue(pct)
            self._pad_vol_slider.blockSignals(False)
            self._pad_vol_lbl.setText(f"{pct}%")
        self._remove_btn.setText("הסר פריט מהסט הסופי")
        self._remove_btn.setVisible(True)

        rows = [
            ("מיקום יעד", self._ltr(f"{bank_lbl} | P{self._cur_page + 1} | {slot_num}")),
            ("סט מקור", self._ltr(info.source_set)),
            ("מיקום מקור", self._ltr(info.source_loc)),
            ("שם מקורי", self._ltr(info.orig_name)),
        ]
        if kind == "style" and info.accompaniment_raw_mb is not None:
            rows.append(("משקל מקצב גולמי (ללא STS)", self._ltr(f"{info.accompaniment_raw_mb:.2f} MB")))
            rows.append(("משקל כולל (מקצב + STS)", self._ltr(f"{info.raw_mb:.2f} MB")))
        else:
            rows.append(("נפח גולמי", self._ltr(f"{info.raw_mb:.2f} MB")))
        rows.append(("חיסכון RAM בהסרה", self._ltr(f"-{info.net_mb:.2f} MB")))
        if kind == "style" and info.tempo is not None:
            rows.append(("טמפו", self._ltr(f"{info.tempo} BPM")))
        html = self._kv_rows(rows)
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
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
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

    def _on_remove_page(self) -> None:
        if self._mode == "target" and self._active_focus == "page":
            self.target_page_removed.emit(self._current_kind, self._cur_bank, self._cur_page)

    def _on_move_item(self) -> None:
        if self._mode != "target" or self._active_focus != "item" or len(self._cur_entries) != 1:
            return
        cur_slot = self._cur_page * 8 + (self._selected_slot or 0)
        occupied = {
            (bf.upper(), sl)
            for (bf, sl), lst in self._cur_slots_map.items()
            if lst
        }
        dlg = _MoveTargetDialog(
            self._cur_banks,
            self._cur_n_pages,
            self._cur_bank,
            cur_slot,
            occupied,
            parent=self,
        )
        if dlg.exec():
            dst_bank, dst_slot = dlg.chosen_location()
            self.target_item_moved.emit(self._current_kind, self._cur_entries[0].item_index, dst_bank, dst_slot)

    def _on_tempo_changed(self, bpm: int) -> None:
        if (
            self._mode != "target"
            or self._current_kind != "style"
            or self._active_focus != "item"
            or len(self._cur_entries) != 1
            or self._multi_count > 1
        ):
            return
        self.target_tempo_changed.emit(self._cur_entries[0].item_index, bpm)

    def _on_tempo_reset_clicked(self) -> None:
        if self._mode != "target" or self._current_kind != "style":
            return
        if self._active_focus in ("bank", "page") or self._multi_count > 1:
            self.target_batch_tempo_requested.emit(None)
        elif self._active_focus == "item" and len(self._cur_entries) == 1:
            self.target_tempo_reset.emit(self._cur_entries[0].item_index)

    def _on_pad_volume_changed(self, pct: int) -> None:
        self._pad_vol_lbl.setText(f"{pct}%")
        if self._mode != "target" or self._current_kind != "pad" or self._active_focus != "item" or len(self._cur_entries) != 1:
            return
        self.target_pad_volume_changed.emit(self._cur_entries[0].item_index, pct)

    def _on_pad_volume_reset(self) -> None:
        self._pad_vol_slider.setValue(100)

    def _on_multi_copy(self) -> None:
        if self._mode != "source" or self._multi_count <= 0:
            return
        dst_bank = str(self._cb_dst_bank.currentData() or self._cur_bank)
        dst_page = max(0, self._cb_dst_page.currentIndex())
        placement_mode = str(self._cb_multi_mode.currentData() or "fill_free")
        self.source_multi_copy_requested.emit(dst_bank, dst_page, placement_mode)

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
            self.source_bank_sts_action.emit(kind, self._cur_bank, dst_bank, self.get_batch_sts_mask(), add)
        elif self._active_focus == "page":
            dst_page = max(0, self._cb_dst_page.currentIndex())
            self.source_page_action.emit(
                kind, self._cur_bank, self._cur_page, dst_bank, dst_page, add
            )
            self.source_page_sts_action.emit(
                kind, self._cur_bank, self._cur_page, dst_bank, dst_page, self.get_batch_sts_mask(), add
            )
        elif self._active_focus == "item" and len(self._cur_entries) == 1:
            dst_slot = max(0, self._cb_dst_page.currentIndex()) * 8 + max(0, self._cb_dst_pos.currentIndex())
            mask = self._cur_entries[0].sts_mask if kind == "style" else STS_SECTIONS
            self.source_item_action.emit(kind, self._cur_entries[0].item_index, dst_bank, dst_slot, mask, add)
