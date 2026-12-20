"""Clipboard, drag-drop placement planning, and collision resolution helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox, QWidget

from .models import SelectedEntry

SelectionKey = Union[Tuple[str, str, int], Tuple[str, str, int, int]]


@dataclass
class ClipboardItem:
    source_set: str
    item_index: int
    rel_slot: int
    orig_bank: str
    orig_slot: int
    target_key: Optional[SelectionKey] = None
    entry_snapshot: Optional[SelectedEntry] = None


@dataclass
class ClipboardPayload:
    from_target: bool
    cut: bool
    kind: str
    scope: str  # "slots" | "page" | "bank"
    src_bank: str
    src_page: int
    items: List[ClipboardItem]
    custom_bank_name: str = ""


def clone_selected_entry(entry: SelectedEntry, dst_bank: str, dst_slot: int) -> SelectedEntry:
    """Create a deep-enough copy of a SelectedEntry placed at a new destination slot."""
    return SelectedEntry(
        item=entry.item,
        dst_bank=dst_bank.upper(),
        dst_slot=dst_slot,
        sts_mask=tuple(entry.sts_mask),
        custom_name=entry.custom_name,
        sts_overrides=dict(entry.sts_overrides),
        tempo_override=entry.tempo_override,
        pad_volume_pct=int(entry.pad_volume_pct),
    )


def allocate_selection_key(
    selections: Mapping[SelectionKey, Any],
    base_key: Tuple[str, str, int],
) -> SelectionKey:
    """Return `base_key` if unused, otherwise allocate a unique 4-tuple duplicate key."""
    if base_key not in selections:
        return base_key
    sn, kind, idx = base_key
    dup_id = 1
    while (sn, kind, idx, dup_id) in selections:
        dup_id += 1
    return (sn, kind, idx, dup_id)


def compute_desired_slots(
    scope: str,
    rel_slots: Sequence[int],
    orig_slots: Sequence[int],
    dst_bank: str,
    dst_page: int,
    dst_slot_offset: Optional[int],
    n_pages: int,
) -> List[Optional[Tuple[str, int]]]:
    """Compute desired `(bank, slot)` for each item (None if it falls outside bank capacity)."""
    bf = dst_bank.upper()
    total_slots = n_pages * 8
    out: List[Optional[Tuple[str, int]]] = []
    if scope == "bank":
        for orig_sl in orig_slots:
            out.append((bf, orig_sl) if 0 <= orig_sl < total_slots else None)
    elif scope == "page":
        for orig_sl in orig_slots:
            tgt = dst_page * 8 + (orig_sl % 8)
            out.append((bf, tgt) if 0 <= tgt < total_slots else None)
    else:
        anchor = dst_page * 8 + (dst_slot_offset or 0)
        for rel in rel_slots:
            tgt = anchor + rel
            out.append((bf, tgt) if 0 <= tgt < total_slots else None)
    return out


def plan_fill_free_slots(
    count: int,
    dst_bank: str,
    start_slot: int,
    occupied_slots: Set[Tuple[str, int]],
    n_pages: int,
) -> List[Optional[Tuple[str, int]]]:
    """Find `count` free slots in `dst_bank`, searching from `start_slot` forward then wrapping."""
    bf = dst_bank.upper()
    total_slots = n_pages * 8
    start = max(0, min(total_slots - 1, start_slot)) if total_slots > 0 else 0
    order = list(range(start, total_slots)) + list(range(0, start))
    used = set(occupied_slots)
    assigned: List[Optional[Tuple[str, int]]] = []
    free_iter = (sl for sl in order if (bf, sl) not in used)
    for _ in range(count):
        nxt = next(free_iter, None)
        if nxt is not None:
            used.add((bf, nxt))
            assigned.append((bf, nxt))
        else:
            assigned.append(None)
    return assigned


from .i18n import qt_direction, tr


def ask_collision_action(
    parent: QWidget,
    collision_count: int,
    is_swap: bool,
) -> str:
    """Prompt the user on target collision: returns 'swap', 'fill_free', or 'cancel'."""
    box = QMessageBox(parent)
    box.setLayoutDirection(qt_direction())
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(tr("dialog.collision.title"))
    verb = tr("dialog.collision.verb_swap") if is_swap else tr("dialog.collision.verb_overwrite")
    box.setText(tr("dialog.collision.text", count=collision_count))
    btn_swap = box.addButton(
        tr("dialog.collision.replace", verb=verb),
        QMessageBox.ButtonRole.AcceptRole,
    )
    btn_fill = box.addButton(
        tr("dialog.collision.fill_free"),
        QMessageBox.ButtonRole.ActionRole,
    )
    box.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_fill)
    box.exec()
    clicked = box.clickedButton()
    if clicked is btn_swap:
        return "swap"
    if clicked is btn_fill:
        return "fill_free"
    return "cancel"
