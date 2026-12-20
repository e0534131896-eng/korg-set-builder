"""Side Properties / Copy Panel for the Pa600 OrganPreviewWidget."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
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

from .i18n import is_rtl, qt_direction, tr
from .models import STS_SECTIONS, slot_to_page_pos
from .perf_picker_dialog import PerfChoice
from .properties_render import (
    compute_group_ram_stats,
    kv_rows,
    ltr,
    rtl_doc,
    slot_list_table,
)
from .properties_sts import StsEditCard
from .properties_widgets import (
    KindSlotsMap,
    PreviewSlotInfo,
    _MoveTargetDialog,
    _populate_target_combos,
    PropertiesTargetMixin,
    _refresh_target_page_and_pos_combos,
    _set_combo_item_state,
)
from .theme import ltr_token, rtl_text

__all__ = ["KindSlotsMap", "PreviewSlotInfo", "PropertiesPanel"]


class PropertiesPanel(PropertiesTargetMixin, QFrame):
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
    target_batch_sts_mask_requested = pyqtSignal(tuple)
    target_batch_sts_override_requested = pyqtSignal(str, object)
    bank_name_changed = pyqtSignal(str, str)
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
        self._multi_entries: List[PreviewSlotInfo] = []
        self._target_pcm_ref_count: Dict[bytes, int] = {}
        self._perf_tabs_data: List[Tuple[str, Sequence[PerfChoice]]] = []
        self._target_banks: List[Tuple[str, str]] = []
        self._target_n_pages = 0
        self._occupied_slots: Set[Tuple[str, int]] = set()
        self._has_occupancy = False
        self._cur_banks: List[Tuple[str, str]] = []
        self._cur_bank_names: Dict[str, str] = {}
        self._cur_n_pages = 0
        self._cur_slots_map: KindSlotsMap = {}
        self._multi_count = 0
        self._state_gen = 0
        self._pending_tempo_args: Optional[Tuple[int, int]] = None
        self._pending_pad_vol_args: Optional[Tuple[int, int]] = None
        self._tempo_timer = QTimer(self)
        self._tempo_timer.setSingleShot(True)
        self._tempo_timer.setInterval(60)
        self._tempo_timer.timeout.connect(self._flush_pending_tempo)
        self._pad_vol_timer = QTimer(self)
        self._pad_vol_timer.setSingleShot(True)
        self._pad_vol_timer.setInterval(60)
        self._pad_vol_timer.timeout.connect(self._flush_pending_pad_volume)

        self._init_ui()

    def _init_ui(self) -> None:
        self.setFixedWidth(340)
        self.setLayoutDirection(qt_direction())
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
        self._badge = QLabel(tr("props.badge"))
        self._badge.setStyleSheet(
            f"background: {badge_bg}; color: #FFFFFF; font-weight: 700; font-size: 11px; "
            "padding: 4px 10px; border-radius: 4px;"
        )
        top_hdr.addWidget(self._badge, stretch=1)
        if self._mode == "source":
            self._btn_base_set = QPushButton(tr("props.set_base"))
            self._btn_base_set.setObjectName("accentBtn")
            self._btn_base_set.setToolTip(tr("props.set_base_tooltip"))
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
        self._save_btn = QPushButton(tr("props.update_name"))
        self._save_btn.setObjectName("accentBtn")
        self._save_btn.clicked.connect(self._on_save_name)
        edit_lay.addWidget(self._name_edit, stretch=1)
        edit_lay.addWidget(self._save_btn)
        lay.addWidget(self._edit_box)

        # Target-mode move + tempo + pad volume controls
        self._move_btn = QPushButton(rtl_text(tr("props.move_to")))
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
        tempo_lbl = QLabel(tr("props.tempo_label"))
        tempo_lbl.setStyleSheet("font-weight: 700; font-size: 12px; color: #9CA3AF; border: none;")
        self._tempo_spin = QSpinBox()
        self._tempo_spin.setRange(30, 250)
        self._tempo_spin.setSuffix(" BPM")
        self._tempo_spin.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._tempo_spin.valueChanged.connect(self._on_tempo_changed)
        self._tempo_apply_btn = QPushButton(tr("common.apply"))
        self._tempo_apply_btn.setObjectName("accentBtn")
        self._tempo_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tempo_apply_btn.clicked.connect(lambda: self.target_batch_tempo_requested.emit(self._tempo_spin.value()))
        self._tempo_apply_btn.setVisible(False)
        self._tempo_reset_btn = QPushButton(tr("common.reset"))
        self._tempo_reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tempo_reset_btn.clicked.connect(self._on_tempo_reset_clicked)
        tempo_row.addWidget(tempo_lbl)
        tempo_row.addWidget(self._tempo_spin, stretch=1)
        tempo_row.addWidget(self._tempo_reset_btn)
        tempo_outer.addLayout(tempo_row)
        tempo_outer.addWidget(self._tempo_apply_btn)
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
        pad_vol_hdr = QLabel(tr("props.pad_vol_header"))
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
        self._pad_vol_reset_btn = QPushButton(tr("common.reset"))
        self._pad_vol_reset_btn.clicked.connect(self._on_pad_volume_reset)
        pad_vol_row.addWidget(self._pad_vol_slider, stretch=1)
        pad_vol_row.addWidget(self._pad_vol_lbl)
        pad_vol_row.addWidget(self._pad_vol_reset_btn)
        pad_vol_lay.addLayout(pad_vol_row)
        self._pad_vol_card.setVisible(False)
        lay.addWidget(self._pad_vol_card)

        # Shared STS card (single-item override + batch page/bank/multi mask & override)
        self._sts_card = StsEditCard(mode=self._mode, parent=self)
        self._sts_card.single_override_changed.connect(self.item_sts_override_changed)
        self._sts_card.batch_mask_requested.connect(self.target_batch_sts_mask_requested)
        self._sts_card.batch_override_requested.connect(self.target_batch_sts_override_requested)
        # Compatibility aliases for existing tests / external inspection
        self._sts_ov_widget = self._sts_card._ov_widget
        self._cb_sts_slot = self._sts_card._cb_sts_slot
        self._btn_pick_perf = self._sts_card._btn_pick_perf
        self._btn_sts_reset = self._sts_card._btn_sts_reset
        self._sts_ov_status_lbl = self._sts_card._status_lbl
        lay.addWidget(self._sts_card)

        # Source-mode target selector card
        self._src_box = QFrame()
        self._src_box.setStyleSheet(card_qss)
        src_lay = QVBoxLayout(self._src_box)
        src_lay.setContentsMargins(10, 8, 10, 8)
        src_lay.setSpacing(8)

        dst_grid = QGridLayout()
        dst_grid.setSpacing(6)
        self._lbl_dst_bank = QLabel(tr("props.dst_bank"))
        self._cb_dst_bank = QComboBox()
        self._lbl_dst_page = QLabel(tr("props.dst_page"))
        self._cb_dst_page = QComboBox()
        self._lbl_dst_pos = QLabel(tr("props.dst_pos"))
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

        src_btns = QHBoxLayout()
        src_btns.setSpacing(6)
        self._src_add_btn = QPushButton(rtl_text(tr("props.add_to_final")))
        self._src_add_btn.setObjectName("primaryBuildBtn")
        self._src_add_btn.clicked.connect(lambda: self._emit_source_action(True))
        self._src_del_btn = QPushButton(tr("common.remove"))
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
        self._cb_multi_mode.addItem(tr("props.multi_mode_fill"), "fill_free")
        self._cb_multi_mode.addItem(tr("props.multi_mode_keep"), "keep_pos")
        self._cb_multi_mode.setToolTip(tr("props.multi_mode_tooltip"))
        self._src_multi_btn = QPushButton(tr("props.copy_selected"))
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
        self._body_lbl.setAlignment(
            Qt.AlignmentFlag.AlignTop | (Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft)
        )
        self._body_lbl.setStyleSheet("color: #D1D5DB; font-size: 12px; border: none; background: transparent;")
        scroll.setWidget(self._body_lbl)
        details_lay.addWidget(scroll)
        lay.addWidget(details_card, stretch=1)

        remove_row = QHBoxLayout()
        remove_row.setSpacing(6)
        self._remove_btn = QPushButton(tr("props.remove_from_final"))
        self._remove_btn.setObjectName("dangerBtn")
        self._remove_btn.clicked.connect(self._on_remove_item)
        self._remove_page_btn = QPushButton(tr("props.clear_page"))
        self._remove_page_btn.setObjectName("dangerBtn")
        self._remove_page_btn.clicked.connect(self._on_remove_page)
        self._remove_page_btn.setVisible(False)
        remove_row.addWidget(self._remove_btn, stretch=1)
        remove_row.addWidget(self._remove_page_btn, stretch=1)
        lay.addLayout(remove_row)

    def set_perf_choices(self, tabs_data: Sequence[Tuple[str, Sequence[PerfChoice]]]) -> None:
        self._perf_tabs_data = list(tabs_data)
        self._sts_card.set_perf_choices(tabs_data)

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


    def set_multi_selected_count(self, count: int) -> None:
        """Update the multi-selection count and show/hide the batch copy button in source mode."""
        self._multi_count = max(0, count)
        if self._multi_count > 0:
            self._src_multi_btn.setText(tr("props.copy_selected_count", count=self._multi_count))
        else:
            self._src_multi_btn.setText(tr("props.copy_selected"))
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
        multi_entries: Optional[Sequence[PreviewSlotInfo]] = None,
    ) -> None:
        self._state_gen += 1
        my_gen = self._state_gen
        new_entries = (
            slots_map.get((cur_bank, cur_page * 8 + selected_slot), [])
            if selected_slot is not None
            else []
        )
        same_item = (
            self._mode == "target"
            and kind == self._current_kind
            and active_focus == "item"
            and len(self._cur_entries) == 1
            and len(new_entries) == 1
            and new_entries[0].item_index == self._cur_entries[0].item_index
        )
        if self._tempo_timer.isActive():
            self._tempo_timer.stop()
            if same_item and kind == "style" and self._multi_count <= 1:
                self._flush_pending_tempo()
            else:
                self._pending_tempo_args = None
        if self._pad_vol_timer.isActive():
            self._pad_vol_timer.stop()
            if same_item and kind == "pad":
                self._flush_pending_pad_volume()
            else:
                self._pending_pad_vol_args = None
        if self._state_gen != my_gen:
            return

        self._current_kind = kind
        self._cur_bank = cur_bank
        self._cur_page = cur_page
        self._selected_slot = selected_slot
        self._active_focus = active_focus
        self._cur_banks = list(banks)
        self._cur_bank_names = {k.upper(): v for k, v in bank_names.items() if v}
        self._cur_n_pages = n_pages
        self._cur_slots_map = slots_map
        self._target_pcm_ref_count = target_pcm_ref_count
        self._cur_entries = new_entries
        self._multi_entries = list(multi_entries) if multi_entries else []
        bank_lbl = next((lbl for bf, lbl in banks if bf.upper() == cur_bank), cur_bank)

        if self._mode == "source":
            self._render_source(kind, kind_title, bank_lbl, n_pages, slots_map, bank_names)
        else:
            self._render_target(kind, kind_title, bank_lbl, n_pages, slots_map, bank_names)

    @staticmethod
    def _ltr(val: object) -> str:
        return ltr(val)

    @staticmethod
    def _rtl_doc(body_html: str) -> str:
        return rtl_doc(body_html)

    @staticmethod
    def _kv_rows(rows: Sequence[Tuple[str, str]]) -> str:
        return kv_rows(rows)

    def _sync_sts_override_ui(self) -> bool:
        if (
            self._current_kind != "style"
            or self._active_focus != "item"
            or len(self._cur_entries) != 1
        ):
            return self._sts_card.sync_single(None, False)
        return self._sts_card.sync_single(self._cur_entries[0], True)

    def _compute_group_ram_stats(self, entries: Sequence[PreviewSlotInfo]) -> Tuple[float, float, float]:
        return compute_group_ram_stats(entries, self._target_pcm_ref_count)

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
            self._badge.setText(tr("props.src_badge_bank", set=self._set_name))
            self._title.setText(f"{bank_lbl} — {custom}" if custom else bank_lbl)
            self._lbl_dst_page.setVisible(False)
            self._cb_dst_page.setVisible(False)
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
            self._src_add_btn.setText(rtl_text(tr("props.add_whole_bank")))
            self._src_del_btn.setText(tr("props.remove_bank"))

            entries = [e for (bf, _sl), lst in slots_map.items() if bf == self._cur_bank for e in lst]
            sel_cnt = sum(1 for e in entries if e.is_selected)
            pcm_mb, add_mb, rem_mb = self._compute_group_ram_stats(entries)
            self._src_del_btn.setVisible(sel_cnt > 0)
            self._src_add_btn.setEnabled(len(entries) > 0)
            rows = [
                (tr("props.row_items_bank"), self._ltr(len(entries))),
                (tr("props.row_already_selected"), self._ltr(sel_cnt)),
                (tr("props.row_bank_pcm"), self._ltr(f"{pcm_mb:.2f} MB")),
                (tr("props.row_net_add"), self._ltr(f"+{add_mb:.2f} MB")),
            ]
            if sel_cnt > 0:
                rows.append((tr("props.row_save_remove_bank"), self._ltr(f"-{rem_mb:.2f} MB")))
            self._body_lbl.setText(self._rtl_doc(self._kv_rows(rows)))
            self._refresh_target_combo_states()
            self._update_source_copy_availability()
            return

        if self._active_focus == "page":
            self._badge.setText(tr("props.src_badge_page", set=self._set_name))
            self._title.setText(rtl_text(tr("props.page_title", bank=bank_lbl, page=ltr_token(f"P{self._cur_page + 1}"))))
            self._lbl_dst_page.setVisible(True)
            self._cb_dst_page.setVisible(True)
            self._cb_dst_page.setCurrentIndex(self._cur_page)
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
            self._src_add_btn.setText(rtl_text(tr("props.add_whole_page")))
            self._src_del_btn.setText(tr("props.remove_page"))

            base_slot = self._cur_page * 8
            entries = [e for i in range(8) for e in slots_map.get((self._cur_bank, base_slot + i), [])]
            sel_cnt = sum(1 for e in entries if e.is_selected)
            pcm_mb, add_mb, rem_mb = self._compute_group_ram_stats(entries)
            self._src_del_btn.setVisible(sel_cnt > 0)
            self._src_add_btn.setEnabled(len(entries) > 0)
            rows = [
                (tr("props.row_items_page"), self._ltr(f"{len(entries)} / 8")),
                (tr("props.row_already_selected"), self._ltr(sel_cnt)),
                (tr("props.row_page_pcm"), self._ltr(f"{pcm_mb:.2f} MB")),
                (tr("props.row_net_add"), self._ltr(f"+{add_mb:.2f} MB")),
            ]
            if sel_cnt > 0:
                rows.append((tr("props.row_save_remove_page"), self._ltr(f"-{rem_mb:.2f} MB")))
            self._body_lbl.setText(self._rtl_doc(self._kv_rows(rows)))
            self._refresh_target_combo_states()
            self._update_source_copy_availability()
            return

        slot_num = (self._selected_slot or 0) + 1
        self._badge.setText(tr("props.src_badge_item", set=self._set_name, kind=kind_title))
        if not self._cur_entries:
            self._title.setText(
                rtl_text(tr("props.slot_title", bank=bank_lbl, page=ltr_token(f"P{self._cur_page + 1}"), slot=slot_num))
            )
            self._src_box.setVisible(False)
            self._body_lbl.setText(self._rtl_doc(tr("props.empty_src_slot")))
            return

        info = self._cur_entries[0]
        self._title.setText(info.name)
        if kind == "style":
            self._sync_sts_override_ui()
        else:
            self._sts_card.setVisible(False)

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
        self._src_add_btn.setText(tr("props.update_target_loc") if info.is_selected else rtl_text(tr("props.add_to_final")))
        self._src_del_btn.setVisible(not is_multi_source and info.is_selected)
        self._src_del_btn.setText(tr("props.remove_from_set"))
        if is_multi_source:
            self._lbl_dst_pos.setVisible(False)
            self._cb_dst_pos.setVisible(False)
        self._refresh_target_combo_states()
        self._update_source_copy_availability()

        delta_key = tr("props.row_save_remove") if info.is_selected else tr("props.row_net_add_ram")
        delta_val = self._ltr(f"-{info.net_mb:.2f} MB" if info.is_selected else f"+{info.net_mb:.2f} MB")
        status_lbl = tr("props.status_included") if info.is_selected else tr("props.status_not_selected")
        rows = [
            (tr("props.row_status"), status_lbl),
            (tr("props.row_source_loc"), self._ltr(info.source_loc)),
        ]
        if kind == "style" and info.accompaniment_raw_mb is not None:
            rows.append((tr("props.row_style_raw"), self._ltr(f"{info.accompaniment_raw_mb:.2f} MB")))
            rows.append((tr("props.row_style_total"), self._ltr(f"{info.raw_mb:.2f} MB")))
        else:
            rows.append((tr("props.row_raw_size"), self._ltr(f"{info.raw_mb:.2f} MB")))
        rows.append((delta_key, delta_val))
        if kind == "style" and info.tempo is not None:
            rows.append((tr("props.row_tempo"), self._ltr(f"{info.tempo} BPM")))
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
            self._badge.setText(tr("props.final_badge_bank", kind=kind_title))
            custom = bank_names.get(self._cur_bank, "") if kind == "style" else ""
            self._title.setText(f"{bank_lbl} — {custom}" if custom else bank_lbl)

            bank_entries = [e for (bf, _sl), lst in slots_map.items() if bf == self._cur_bank for e in lst]
            occupied = sum(1 for (bf, _sl) in slots_map if bf == self._cur_bank)
            pcm_mb, _, _ = self._compute_group_ram_stats(bank_entries)
            src_sets = list(dict.fromkeys(e.source_set for e in bank_entries))

            if kind == "style" and self._cur_bank.startswith("FAVORITE"):
                self._edit_box.setVisible(True)
                self._name_edit.setPlaceholderText(rtl_text(tr("props.bank_name_placeholder")))
                self._name_edit.setText(custom)
                self._save_btn.setText(tr("props.update_bank_name"))

            if occupied > 0:
                self._remove_btn.setText(tr("props.clear_bank_final"))
                self._remove_btn.setVisible(True)

            if kind == "style" and occupied > 0:
                self._tempo_card.setVisible(True)
                self._tempo_apply_btn.setText(rtl_text(tr("props.apply_bank", count=occupied)))
                self._tempo_apply_btn.setVisible(True)
                self._tempo_reset_btn.setEnabled(True)
                self._tempo_default_lbl.setText(tr("props.apply_bank_tempo", count=occupied))
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
                self._sts_card.sync_batch(bank_entries, tr("props.scope_bank"))

            self._body_lbl.setText(
                self._rtl_doc(
                    self._kv_rows([
                        (tr("props.row_target_file"), self._ltr(self._cur_bank)),
                        (tr("props.row_occupied"), self._ltr(f"{occupied} / {max_slots}")),
                        (tr("props.row_unique_pcm"), self._ltr(f"{pcm_mb:.2f} MB")),
                        (tr("props.row_source_sets"), self._ltr(", ".join(src_sets)) if src_sets else tr("props.row_no_items")),
                    ])
                )
            )
            return

        if self._active_focus == "page":
            self._badge.setText(tr("props.final_badge_page", kind=kind_title))
            self._title.setText(rtl_text(tr("props.page_title", bank=bank_lbl, page=ltr_token(f"P{self._cur_page + 1}"))))
            base_slot = self._cur_page * 8
            page_entries: List[PreviewSlotInfo] = []
            occupied = 0
            entries_by_pos: List[List[PreviewSlotInfo]] = []
            for i in range(8):
                entries = slots_map.get((self._cur_bank, base_slot + i), [])
                entries_by_pos.append(entries)
                if entries:
                    occupied += 1
                    page_entries.extend(entries)

            pcm_mb, _, _ = self._compute_group_ram_stats(page_entries)
            self._remove_page_btn.setVisible(occupied > 0)
            if kind == "style" and occupied > 0:
                self._tempo_card.setVisible(True)
                self._tempo_apply_btn.setText(rtl_text(tr("props.apply_page", count=occupied)))
                self._tempo_apply_btn.setVisible(True)
                self._tempo_reset_btn.setEnabled(True)
                self._tempo_default_lbl.setText(tr("props.apply_page_tempo", count=occupied))
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
                self._sts_card.sync_batch(page_entries, tr("props.scope_page"))
            html = self._kv_rows([
                (tr("props.row_occupied"), self._ltr(f"{occupied} / 8")),
                (tr("props.row_unique_pcm"), self._ltr(f"{pcm_mb:.2f} MB")),
            ])
            html += "<hr style='border:none; border-top:1px solid #3A3F47; margin:8px 0;'>"
            html += slot_list_table(entries_by_pos)
            self._body_lbl.setText(self._rtl_doc(html))
            return

        slot_num = (self._selected_slot or 0) + 1
        self._badge.setText(tr("props.final_badge_item", kind=kind_title))
        if not self._cur_entries:
            self._title.setText(
                rtl_text(tr("props.slot_title", bank=bank_lbl, page=ltr_token(f"P{self._cur_page + 1}"), slot=slot_num))
            )
            self._body_lbl.setText(self._rtl_doc(tr("props.empty_final_slot")))
            return

        if len(self._cur_entries) > 1:
            self._title.setText(tr("props.collision_title", slot=slot_num, count=len(self._cur_entries)))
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
        self._name_edit.setPlaceholderText(rtl_text(tr("props.item_name_placeholder")))
        self._name_edit.setText(info.name)
        self._save_btn.setText(tr("props.update_name"))
        self._move_btn.setVisible(True)
        if kind == "style" and self._multi_count > 1:
            self._tempo_card.setVisible(True)
            self._tempo_apply_btn.setText(tr("props.apply_selected", count=self._multi_count))
            self._tempo_apply_btn.setVisible(True)
            self._tempo_reset_btn.setEnabled(True)
            self._tempo_default_lbl.setText(tr("props.apply_selected_tempo", count=self._multi_count))
            self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #A78BFA; border: none;")
            batch_entries = (
                self._multi_entries
                if len(self._multi_entries) > 1
                else [e for e in self._cur_entries if e is not None]
            )
            self._sts_card.sync_batch(batch_entries, tr("props.scope_selected", count=len(batch_entries)))
        elif kind == "style":
            self._sync_sts_override_ui()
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
                self._tempo_default_lbl.setText(tr("props.tempo_default_na"))
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #9CA3AF; border: none;")
            elif is_modified:
                self._tempo_default_lbl.setText(
                    rtl_text(tr("props.tempo_default_changed", bpm=ltr_token(f"{def_bpm} BPM")))
                )
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #F59E0B; border: none;")
            else:
                self._tempo_default_lbl.setText(
                    rtl_text(tr("props.tempo_default_same", bpm=ltr_token(f"{def_bpm} BPM")))
                )
                self._tempo_default_lbl.setStyleSheet("font-size: 11px; color: #34D399; border: none;")
        elif kind == "pad":
            self._pad_vol_card.setVisible(True)
            pct = max(0, min(200, info.pad_volume_pct))
            self._pad_vol_slider.blockSignals(True)
            self._pad_vol_slider.setValue(pct)
            self._pad_vol_slider.blockSignals(False)
            self._pad_vol_lbl.setText(f"{pct}%")
        self._remove_btn.setText(tr("props.remove_from_final"))
        self._remove_btn.setVisible(True)

        rows = [
            (tr("props.row_target_loc"), self._ltr(f"{bank_lbl} | P{self._cur_page + 1} | {slot_num}")),
            (tr("props.row_source_set"), self._ltr(info.source_set)),
            (tr("props.row_source_loc"), self._ltr(info.source_loc)),
            (tr("props.row_orig_name"), self._ltr(info.orig_name)),
        ]
        if kind == "style" and info.accompaniment_raw_mb is not None:
            rows.append((tr("props.row_style_raw"), self._ltr(f"{info.accompaniment_raw_mb:.2f} MB")))
            rows.append((tr("props.row_style_total"), self._ltr(f"{info.raw_mb:.2f} MB")))
        else:
            rows.append((tr("props.row_raw_volume"), self._ltr(f"{info.raw_mb:.2f} MB")))
        rows.append((tr("props.row_ram_save_remove"), self._ltr(f"-{info.net_mb:.2f} MB")))
        if kind == "style" and info.tempo is not None:
            rows.append((tr("props.row_tempo"), self._ltr(f"{info.tempo} BPM")))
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
        hdr = QLabel(tr("props.collision_hdr"))
        hdr.setStyleSheet("font-weight: 700; font-size: 11px; color: #F87171; border: none;")
        self._collision_lay.addWidget(hdr)
        for entry in self._cur_entries:
            row = QHBoxLayout()
            row.setSpacing(6)
            lbl = QLabel(f"{entry.name} ({entry.source_set})")
            lbl.setStyleSheet("color: #E5E7EB; font-size: 12px; border: none;")
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            btn = QPushButton(tr("common.remove"))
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
        move_banks: List[Tuple[str, str]] = []
        for bf, lbl in self._cur_banks:
            custom = self._cur_bank_names.get(bf.upper(), "").strip() if self._current_kind == "style" else ""
            move_banks.append((bf, f"{custom} ({lbl})" if custom else lbl))
        dlg = _MoveTargetDialog(
            move_banks,
            self._cur_n_pages,
            self._cur_bank,
            cur_slot,
            occupied,
            parent=self,
        )
        if dlg.exec():
            dst_bank, dst_slot = dlg.chosen_location()
            self.target_item_moved.emit(self._current_kind, self._cur_entries[0].item_index, dst_bank, dst_slot)

    def _flush_pending_tempo(self) -> None:
        args = self._pending_tempo_args
        self._pending_tempo_args = None
        if (
            args is None
            or self._mode != "target"
            or self._current_kind != "style"
            or self._active_focus != "item"
            or len(self._cur_entries) != 1
            or self._multi_count > 1
            or self._cur_entries[0].item_index != args[0]
        ):
            return
        self.target_tempo_changed.emit(args[0], args[1])

    def _flush_pending_pad_volume(self) -> None:
        args = self._pending_pad_vol_args
        self._pending_pad_vol_args = None
        if (
            args is None
            or self._mode != "target"
            or self._current_kind != "pad"
            or self._active_focus != "item"
            or len(self._cur_entries) != 1
            or self._cur_entries[0].item_index != args[0]
        ):
            return
        self.target_pad_volume_changed.emit(args[0], args[1])

    def _on_tempo_changed(self, bpm: int) -> None:
        if (
            self._mode != "target"
            or self._current_kind != "style"
            or self._active_focus != "item"
            or len(self._cur_entries) != 1
            or self._multi_count > 1
        ):
            return
        self._pending_tempo_args = (self._cur_entries[0].item_index, bpm)
        self._tempo_timer.start()

    def _on_tempo_reset_clicked(self) -> None:
        self._tempo_timer.stop()
        self._pending_tempo_args = None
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
        self._pending_pad_vol_args = (self._cur_entries[0].item_index, pct)
        self._pad_vol_timer.start()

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
        self._sts_card._on_open_perf_picker()

    def _on_sts_override_reset(self) -> None:
        self._sts_card._on_override_reset()

    def _emit_source_action(self, add: bool) -> None:
        if self._mode != "source":
            return
        kind = self._current_kind
        dst_bank = str(self._cb_dst_bank.currentData() or self._cur_bank)
        if self._active_focus == "bank":
            self.source_bank_sts_action.emit(kind, self._cur_bank, dst_bank, STS_SECTIONS, add)
        elif self._active_focus == "page":
            dst_page = max(0, self._cb_dst_page.currentIndex())
            self.source_page_sts_action.emit(
                kind, self._cur_bank, self._cur_page, dst_bank, dst_page, STS_SECTIONS, add
            )
        elif self._active_focus == "item" and len(self._cur_entries) == 1:
            dst_slot = max(0, self._cb_dst_page.currentIndex()) * 8 + max(0, self._cb_dst_pos.currentIndex())
            mask = self._cur_entries[0].sts_mask if kind == "style" else STS_SECTIONS
            self.source_item_action.emit(kind, self._cur_entries[0].item_index, dst_bank, dst_slot, mask, add)
