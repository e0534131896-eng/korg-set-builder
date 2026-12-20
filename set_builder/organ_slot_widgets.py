"""Interactive drag-and-drop bank/page buttons and LCD slot frames for OrganPreviewWidget."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Optional

from PyQt6.QtCore import QMimeData, QPoint, Qt, QTimer
from PyQt6.QtGui import QDrag
from PyQt6.QtWidgets import QApplication, QFrame, QPushButton

if TYPE_CHECKING:
    from .organ_preview import OrganPreviewWidget

_DRAG_MIME = "application/x-korg-drag"
_HOVER_SWITCH_MS = 450


class _DragDropButton(QPushButton):
    """Bank or Page button supporting drag start and hover-to-switch / drop in target mode."""

    def __init__(
        self,
        text: str,
        owner: "OrganPreviewWidget",
        scope: str,
        bank_file: str = "",
        page_index: int = -1,
    ) -> None:
        super().__init__(text)
        self._owner = owner
        self._scope = scope  # "bank" | "page"
        self._bank_file = bank_file.upper()
        self._page_index = page_index
        self._drag_start_pos: Optional[QPoint] = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(_HOVER_SWITCH_MS)
        self._hover_timer.timeout.connect(self._on_hover_switch)
        self.setAcceptDrops(owner._mode == "target")

    def _on_hover_switch(self) -> None:
        if self._scope == "bank" and self._bank_file:
            self._owner.select_bank(self._bank_file, keep_drag_state=True)
        elif self._scope == "page" and self._page_index >= 0:
            self._owner.select_page(self._page_index, keep_drag_state=True)

    def mousePressEvent(self, ev) -> None:  # type: ignore[override]
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = ev.position().toPoint()
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:  # type: ignore[override]
        if self._owner._mode != "target":
            super().mouseMoveEvent(ev)
            return
        if not (ev.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            return
        if (ev.position().toPoint() - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            return
        kind = self._owner._current_kind
        if self._scope == "bank":
            bf = self._bank_file
            if not self._owner._bank_has_items(kind, bf):
                return
            payload = {"scope": "bank", "kind": kind, "src_bank": bf}
        else:
            bf = self._owner._current_bank[kind]
            if not self._owner._page_has_items(kind, bf, self._page_index):
                return
            payload = {"scope": "page", "kind": kind, "src_bank": bf, "src_page": self._page_index}
        self._drag_start_pos = None
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(_DRAG_MIME, json.dumps(payload).encode("utf-8"))
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, ev) -> None:  # type: ignore[override]
        if self._owner._mode == "target" and ev.mimeData().hasFormat(_DRAG_MIME):
            self._hover_timer.start()
            ev.acceptProposedAction()
            return
        super().dragEnterEvent(ev)

    def dragLeaveEvent(self, ev) -> None:  # type: ignore[override]
        self._hover_timer.stop()
        super().dragLeaveEvent(ev)

    def dropEvent(self, ev) -> None:  # type: ignore[override]
        self._hover_timer.stop()
        if self._owner._mode == "target" and ev.mimeData().hasFormat(_DRAG_MIME):
            raw = bytes(ev.mimeData().data(_DRAG_MIME)).decode("utf-8", errors="ignore")
            kind = self._owner._current_kind
            if self._scope == "bank":
                dst_bank = self._bank_file
                dst_page = self._owner._current_page[kind]
            else:
                dst_bank = self._owner._current_bank[kind]
                dst_page = self._page_index
            self._owner.target_drag_dropped.emit(raw, dst_bank, dst_page, -1)
            ev.acceptProposedAction()
            return
        super().dropEvent(ev)


class _SlotFrame(QFrame):
    """Clickable LCD slot cell supporting target drag-and-drop reordering."""

    def __init__(self, slot_offset: int, owner: "OrganPreviewWidget") -> None:
        super().__init__()
        self._slot_offset = slot_offset
        self._owner = owner
        self._drag_start_pos: Optional[QPoint] = None
        self._defer_collapse = False
        self.setAcceptDrops(owner._mode == "target")

    def mousePressEvent(self, ev) -> None:  # type: ignore[override]
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = ev.position().toPoint()
            is_ctrl = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
            abs_slot = self._owner._abs_slot(self._slot_offset)
            if (
                self._owner._mode == "target"
                and not is_ctrl
                and len(self._owner._multi_selected_slots) > 1
                and abs_slot in self._owner._multi_selected_slots
            ):
                # Preserve multi-selection so mouseMoveEvent can drag all selected slots.
                self._defer_collapse = True
                ev.accept()
                return
            self._defer_collapse = False
            self._owner._on_slot_clicked(self._slot_offset, ev.modifiers())
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:  # type: ignore[override]
        if self._defer_collapse and ev.button() == Qt.MouseButton.LeftButton:
            self._defer_collapse = False
            self._owner._on_slot_clicked(self._slot_offset, ev.modifiers())
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseMoveEvent(self, ev) -> None:  # type: ignore[override]
        if self._owner._mode != "target":
            super().mouseMoveEvent(ev)
            return
        if not (ev.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            return
        if (ev.position().toPoint() - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            return
        if not self._owner._is_slot_occupied(self._slot_offset):
            return
        self._drag_start_pos = None
        self._defer_collapse = False
        kind = self._owner._current_kind
        cur_bank = self._owner._current_bank[kind]
        abs_slot = self._owner._abs_slot(self._slot_offset)
        if len(self._owner._multi_selected_slots) > 1 and abs_slot in self._owner._multi_selected_slots:
            slots = sorted(self._owner._multi_selected_slots)
        else:
            slots = [abs_slot]
        payload = {
            "scope": "slots",
            "kind": kind,
            "src_bank": cur_bank,
            "src_page": self._owner._current_page[kind],
            "anchor_slot": abs_slot,
            "slots": slots,
        }
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(_DRAG_MIME, json.dumps(payload).encode("utf-8"))
        mime.setData("application/x-korg-slot", str(abs_slot).encode("utf-8"))
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, ev) -> None:  # type: ignore[override]
        if self._owner._mode == "target" and (
            ev.mimeData().hasFormat(_DRAG_MIME) or ev.mimeData().hasFormat("application/x-korg-slot")
        ):
            ev.acceptProposedAction()
            return
        super().dragEnterEvent(ev)

    def dropEvent(self, ev) -> None:  # type: ignore[override]
        if self._owner._mode != "target":
            super().dropEvent(ev)
            return
        kind = self._owner._current_kind
        dst_bank = self._owner._current_bank[kind]
        dst_page = self._owner._current_page[kind]
        if ev.mimeData().hasFormat(_DRAG_MIME):
            raw = bytes(ev.mimeData().data(_DRAG_MIME)).decode("utf-8", errors="ignore")
            self._owner.target_drag_dropped.emit(raw, dst_bank, dst_page, self._slot_offset)
            ev.acceptProposedAction()
            return
        if ev.mimeData().hasFormat("application/x-korg-slot"):
            try:
                src_slot = int(bytes(ev.mimeData().data("application/x-korg-slot")).decode("utf-8"))
            except ValueError:
                return
            dst_slot = self._owner._abs_slot(self._slot_offset)
            if src_slot != dst_slot:
                self._owner.target_slots_swapped.emit(kind, dst_bank, src_slot, dst_slot)
            ev.acceptProposedAction()
            return
        super().dropEvent(ev)


