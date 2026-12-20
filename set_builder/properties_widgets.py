"""Shared data types, target combo helpers, and Move dialog for PropertiesPanel."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QStandardItemModel
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .models import STS_SECTIONS
from .i18n import qt_direction, tr
from .theme import rtl_text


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
        bank_lbl = tr("props.tag_full", label=lbl) if bank_full else lbl
        cb_bank.addItem(bank_lbl, bf_u)
        _set_combo_item_state(cb_bank, i, bank_lbl, not bank_full)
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
        _set_combo_item_state(
            cb_page,
            p_idx,
            tr("props.tag_full", label=f"P{p_idx + 1}") if page_full else f"P{p_idx + 1}",
            not page_full,
        )

    p_idx = max(0, cb_page.currentIndex())
    for pos in range(8):
        occ = has_occupancy and (bank_file, p_idx * 8 + pos) in occupied_slots
        _set_combo_item_state(
            cb_pos,
            pos,
            tr("props.tag_occupied", label=str(pos + 1)) if occ else str(pos + 1),
            not occ,
        )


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
        self.setWindowTitle(tr("props.move_title"))
        self.setLayoutDirection(qt_direction())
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

        grid.addWidget(QLabel(tr("props.dst_bank")), 0, 0)
        grid.addWidget(self._cb_bank, 0, 1)
        grid.addWidget(QLabel(tr("props.dst_page")), 1, 0)
        grid.addWidget(self._cb_page, 1, 1)
        grid.addWidget(QLabel(tr("props.dst_pos")), 2, 0)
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


class PropertiesTargetMixin:
    """Target bank/page/slot combo availability checks for PropertiesPanel."""

    def _refresh_target_combo_states(self) -> None:
        if self._has_occupancy and self._target_n_pages > 0:
            total_slots = self._target_n_pages * 8
            for i, (bf, lbl) in enumerate(self._target_banks):
                bf_u = bf.upper()
                occ_cnt = sum(1 for s in range(total_slots) if (bf_u, s) in self._occupied_slots)
                bank_full = occ_cnt >= total_slots
                bank_busy = occ_cnt > 0
                if self._active_focus == "bank":
                    txt = (
                        tr("props.tag_full", label=lbl)
                        if bank_full
                        else (tr("props.tag_occupied", label=lbl) if bank_busy else lbl)
                    )
                    _set_combo_item_state(self._cb_dst_bank, i, txt, not bank_busy)
                else:
                    _set_combo_item_state(
                        self._cb_dst_bank,
                        i,
                        tr("props.tag_full", label=lbl) if bank_full else lbl,
                        not bank_full,
                    )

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
        normal_text = rtl_text(tr("props.add_to_final"))

        if self._active_focus == "bank":
            normal_text = rtl_text(tr("props.add_whole_bank"))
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
            normal_text = rtl_text(tr("props.add_whole_page"))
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
            normal_text = tr("props.update_target_loc") if info.is_selected else rtl_text(tr("props.add_to_final"))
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
            self._src_add_btn.setText(tr("props.blocked_collision"))
            self._src_add_btn.setToolTip(tr("props.blocked_collision_tip"))
        else:
            self._src_add_btn.setEnabled(has_items)
            self._src_add_btn.setText(normal_text)
            self._src_add_btn.setToolTip("")
