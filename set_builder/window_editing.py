"""Editing, clipboard, drag-and-drop, tempo, pad volume, and STS override handlers for SetBuilderMvpWindow."""

from __future__ import annotations

import json
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox

from .clipboard_ops import (
    ClipboardItem,
    ClipboardPayload,
    SelectionKey,
    allocate_selection_key,
    ask_collision_action,
    clone_selected_entry,
    compute_desired_slots,
    plan_fill_free_slots,
)
from .i18n import tr
from .models import STS_SECTIONS, BuilderItem, SelectedEntry
from .organ_preview import OrganPreviewWidget


class WindowEditingMixin:
    """Source/target selection, clipboard, drag-and-drop, tempo, and STS override actions."""

    def _commit_ui_change(self) -> None:
        if hasattr(self, "_cleanup_unused_hidden_sets"):
            self._cleanup_unused_hidden_sets()
        self._record_undo_step()
        self._set_dirty(True)
        self._recalculate_stats()

    def _on_relocate_toggled(self) -> None:
        self._commit_ui_change()

    def _effective_batch_sts_mask(
        self,
        key: Tuple[str, str, int],
        batch_sts_mask: Optional[Tuple[str, ...]],
        prev: Optional[SelectedEntry],
    ) -> Tuple[str, ...]:
        if key[1] != "style":
            return STS_SECTIONS
        pref = self._source_sts_prefs.get(key)
        if batch_sts_mask is not None:
            if len(batch_sts_mask) < 4:
                base = pref if pref is not None else (prev.sts_mask if prev else None)
                if base is not None:
                    return tuple(s for s in base if s in batch_sts_mask)
                return tuple(batch_sts_mask)
            if pref is not None:
                return pref
            return prev.sts_mask if prev else STS_SECTIONS
        if pref is not None:
            return pref
        return prev.sts_mask if prev else STS_SECTIONS

    def _on_source_bank_action(
        self,
        sn: str,
        kind: str,
        src_bank: str,
        dst_bank: str,
        add: bool,
        batch_sts_mask: Optional[Tuple[str, ...]] = None,
    ) -> None:
        items = self._source_items.get(sn, {}).get(kind, [])
        src_bf, dst_bf = src_bank.upper(), dst_bank.upper()
        for idx, it in enumerate(items):
            if it.bank_file.upper() == src_bf:
                key = (sn, kind, idx)
                if add:
                    prev = self._selections.get(key)
                    self._selections[key] = SelectedEntry(
                        item=it,
                        dst_bank=dst_bf,
                        dst_slot=it.slot_index,
                        sts_mask=self._effective_batch_sts_mask(key, batch_sts_mask, prev),
                        custom_name=prev.custom_name if prev else None,
                        sts_overrides=dict(prev.sts_overrides) if prev else {},
                        tempo_override=prev.tempo_override if prev else None,
                        pad_volume_pct=prev.pad_volume_pct if prev else 100,
                    )
                else:
                    self._selections.pop(key, None)

        if add and kind == "style" and dst_bf.startswith("FAVORITE") and dst_bf not in self._target_bank_names:
            src_custom = self._source_bank_names.get(sn, {}).get(src_bf, "")
            if src_custom:
                self._target_bank_names[dst_bf] = src_custom
        self._commit_ui_change()

    def _on_source_page_action(
        self,
        sn: str,
        kind: str,
        src_bank: str,
        src_page: int,
        dst_bank: str,
        dst_page: int,
        add: bool,
        batch_sts_mask: Optional[Tuple[str, ...]] = None,
    ) -> None:
        items = self._source_items.get(sn, {}).get(kind, [])
        src_bf, dst_bf = src_bank.upper(), dst_bank.upper()
        s_lo, s_hi = src_page * 8, src_page * 8 + 8
        for idx, it in enumerate(items):
            if it.bank_file.upper() == src_bf and s_lo <= it.slot_index < s_hi:
                key = (sn, kind, idx)
                if add:
                    prev = self._selections.get(key)
                    dst_slot = dst_page * 8 + (it.slot_index % 8)
                    self._selections[key] = SelectedEntry(
                        item=it,
                        dst_bank=dst_bf,
                        dst_slot=dst_slot,
                        sts_mask=self._effective_batch_sts_mask(key, batch_sts_mask, prev),
                        custom_name=prev.custom_name if prev else None,
                        sts_overrides=dict(prev.sts_overrides) if prev else {},
                        tempo_override=prev.tempo_override if prev else None,
                        pad_volume_pct=prev.pad_volume_pct if prev else 100,
                    )
                else:
                    self._selections.pop(key, None)
        self._commit_ui_change()

    def _on_source_multi_action(
        self,
        sn: str,
        kind: str,
        item_indices: List[int],
        dst_bank: str,
        dst_page: int,
        placement_mode: str = "fill_free",
    ) -> None:
        items = self._source_items.get(sn, {}).get(kind, [])
        if not items or not item_indices:
            return
        dst_bf = dst_bank.upper()
        resolved_dsts, _ = self._resolve_final_slots()
        occupied_in_bank = {
            sl
            for k, (bf, sl) in resolved_dsts.items()
            if k[1] == kind and bf.upper() == dst_bf
        }
        slots_per_bank = 32 if kind == "pad" else 40
        p_lo, p_hi = dst_page * 8, dst_page * 8 + 8

        if placement_mode == "keep_pos":
            planned: List[Tuple[int, object, int]] = []
            batch_used: Set[int] = set()
            conflicts: List[str] = []
            for idx in item_indices:
                if not (0 <= idx < len(items)):
                    continue
                it = items[idx]
                target_slot = p_lo + (it.slot_index % 8)
                key = (sn, kind, idx)
                prev = self._selections.get(key)
                same_existing = (
                    prev is not None
                    and prev.dst_bank.upper() == dst_bf
                    and prev.dst_slot == target_slot
                )
                if (target_slot in occupied_in_bank and not same_existing) or target_slot in batch_used:
                    conflicts.append(f"{it.name} → P{dst_page + 1}#{(target_slot % 8) + 1}")
                else:
                    batch_used.add(target_slot)
                    planned.append((idx, it, target_slot))
            if conflicts:
                QMessageBox.warning(
                    self,
                    tr("dialog.collision.title"),
                    tr("dialog.collision.keep_pos_blocked")
                    + "\n".join(conflicts[:8]),
                )
                return
            changed = False
            for idx, it, target_slot in planned:
                key = (sn, kind, idx)
                prev = self._selections.get(key)
                self._selections[key] = SelectedEntry(
                    item=it,
                    dst_bank=dst_bf,
                    dst_slot=target_slot,
                    sts_mask=self._effective_batch_sts_mask(key, None, prev),
                    custom_name=prev.custom_name if prev else None,
                    sts_overrides=dict(prev.sts_overrides) if prev else {},
                    tempo_override=prev.tempo_override if prev else None,
                    pad_volume_pct=prev.pad_volume_pct if prev else 100,
                )
                changed = True
            src_widget = self._source_previews.get(sn)
            if src_widget is not None:
                src_widget.clear_multi_selection()
            if changed:
                self._commit_ui_change()
            return

        changed = False
        for idx in item_indices:
            if not (0 <= idx < len(items)):
                continue
            it = items[idx]
            key = (sn, kind, idx)
            target_slot = next(
                (sl for sl in range(p_lo, slots_per_bank) if sl not in occupied_in_bank),
                next(
                    (sl for sl in range(slots_per_bank) if sl not in occupied_in_bank),
                    p_lo + (it.slot_index % 8),
                ),
            )
            occupied_in_bank.add(target_slot)
            prev = self._selections.get(key)
            self._selections[key] = SelectedEntry(
                item=it,
                dst_bank=dst_bf,
                dst_slot=target_slot,
                sts_mask=self._effective_batch_sts_mask(key, None, prev),
                custom_name=prev.custom_name if prev else None,
                sts_overrides=dict(prev.sts_overrides) if prev else {},
                tempo_override=prev.tempo_override if prev else None,
                pad_volume_pct=prev.pad_volume_pct if prev else 100,
            )
            changed = True
        src_widget = self._source_previews.get(sn)
        if src_widget is not None:
            src_widget.clear_multi_selection()
        if changed:
            self._commit_ui_change()

    def _on_source_item_action(
        self,
        sn: str,
        kind: str,
        item_idx: int,
        dst_bank: str,
        dst_slot: int,
        sts_mask: Tuple[str, ...],
        add: bool,
    ) -> None:
        items = self._source_items.get(sn, {}).get(kind, [])
        if not (0 <= item_idx < len(items)):
            return
        key = (sn, kind, item_idx)
        if add:
            prev = self._selections.get(key)
            eff_mask = sts_mask if kind == "style" else STS_SECTIONS
            if kind == "style":
                self._source_sts_prefs[key] = tuple(eff_mask)
            self._selections[key] = SelectedEntry(
                item=items[item_idx],
                dst_bank=dst_bank.upper(),
                dst_slot=dst_slot,
                sts_mask=eff_mask,
                custom_name=prev.custom_name if prev else None,
                sts_overrides=dict(prev.sts_overrides) if prev else {},
                tempo_override=prev.tempo_override if prev else None,
                pad_volume_pct=prev.pad_volume_pct if prev else 100,
            )
        else:
            self._selections.pop(key, None)
        self._commit_ui_change()

    def _on_source_item_sts_changed(self, sn: str, _kind: str, item_idx: int, sts_mask: Tuple[str, ...]) -> None:
        key = (sn, "style", item_idx)
        norm_mask = tuple(sts_mask)
        self._source_sts_prefs[key] = norm_mask
        entry = self._selections.get(key)
        if entry is not None:
            entry.sts_mask = norm_mask
        self._commit_ui_change()

    def _on_source_item_sts_override_changed(
        self,
        sn: str,
        _kind: str,
        item_idx: int,
        sts_sec: str,
        perf_ref: Optional[Tuple[str, str, int]],
    ) -> None:
        key = (sn, "style", item_idx)
        entry = self._selections.get(key)
        if entry is not None:
            if perf_ref is None:
                entry.sts_overrides.pop(sts_sec, None)
            else:
                entry.sts_overrides[sts_sec] = perf_ref
            self._commit_ui_change()

    def _on_target_item_renamed(self, _kind: str, target_idx: int, new_name: str) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            entry = self._selections.get(key)
            if entry is not None:
                entry.custom_name = new_name if new_name != entry.item.name else None
                self._commit_ui_change()

    def _on_target_item_removed(self, _kind: str, target_idx: int) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            if self._selections.pop(key, None) is not None:
                self._commit_ui_change()

    def _on_target_bank_removed(self, kind: str, bank_file: str) -> None:
        bf = bank_file.upper()
        resolved_dsts, _ = self._resolve_final_slots()
        to_remove = [
            key
            for key in self._selections
            if key[1] == kind and resolved_dsts.get(key, ("", -1))[0].upper() == bf
        ]
        changed = False
        for key in to_remove:
            self._selections.pop(key, None)
            changed = True
        if kind == "style" and self._target_bank_names.pop(bf, None) is not None:
            changed = True
        if changed:
            self._commit_ui_change()

    def _on_target_page_removed(self, kind: str, bank_file: str, page_idx: int) -> None:
        bf = bank_file.upper()
        lo, hi = page_idx * 8, page_idx * 8 + 8
        resolved_dsts, _ = self._resolve_final_slots()
        to_remove = [
            key
            for key in self._selections
            if key[1] == kind
            and resolved_dsts.get(key, ("", -1))[0].upper() == bf
            and lo <= resolved_dsts.get(key, ("", -1))[1] < hi
        ]
        if to_remove:
            for key in to_remove:
                self._selections.pop(key, None)
            self._commit_ui_change()

    def _on_target_slots_swapped(self, kind: str, bank_file: str, src_slot: int, dst_slot: int) -> None:
        if src_slot == dst_slot:
            return
        bf = bank_file.upper()
        resolved_dsts, _ = self._resolve_final_slots()
        src_keys = [k for k in self._selections if k[1] == kind and resolved_dsts.get(k) == (bf, src_slot)]
        dst_keys = [k for k in self._selections if k[1] == kind and resolved_dsts.get(k) == (bf, dst_slot)]
        if not src_keys:
            return
        src_entry = self._selections[src_keys[0]]
        if dst_keys:
            dst_entry = self._selections[dst_keys[0]]
            src_entry.dst_bank, src_entry.dst_slot = bf, dst_slot
            dst_entry.dst_bank, dst_entry.dst_slot = bf, src_slot
        else:
            src_entry.dst_bank, src_entry.dst_slot = bf, dst_slot
        self._commit_ui_change()
        self._organ_preview.select_slot(dst_slot % 8)

    def _is_text_input_focused(self) -> bool:
        fw = QApplication.focusWidget()
        return isinstance(fw, QLineEdit)

    def _capture_active_payload(self, cut: bool) -> Optional[ClipboardPayload]:
        cur = self._tabs.currentWidget()
        if not isinstance(cur, OrganPreviewWidget):
            return None
        from_target = cur is self._organ_preview
        if cut and not from_target:
            return None
        kind = cur._current_kind
        cur_bank = cur._current_bank[kind].upper()
        cur_page = cur._current_page[kind]
        focus = cur._active_focus
        multi = sorted(cur._multi_selected_slots)

        if from_target:
            resolved_dsts, _ = self._resolve_final_slots()
            entries_at: Dict[int, Tuple[SelectionKey, SelectedEntry]] = {}
            for k, entry in self._selections.items():
                if k[1] == kind:
                    rb, rsl = resolved_dsts.get(k, (entry.dst_bank.upper(), entry.dst_slot))
                    if rb == cur_bank:
                        entries_at[rsl] = (k, entry)
            if focus == "bank":
                scope = "bank"
                sel_slots = sorted(entries_at.keys())
            elif focus == "page":
                scope = "page"
                lo, hi = cur_page * 8, cur_page * 8 + 8
                sel_slots = sorted(s for s in entries_at if lo <= s < hi)
            elif len(multi) > 1:
                scope = "slots"
                sel_slots = [s for s in multi if s in entries_at]
            else:
                scope = "slots"
                abs_sl = cur_page * 8 + (cur._selected_slot if cur._selected_slot is not None else 0)
                sel_slots = [abs_sl] if abs_sl in entries_at else []
            if not sel_slots:
                return None
            anchor = sel_slots[0]
            items = [
                ClipboardItem(
                    source_set=entries_at[sl][0][0],
                    item_index=entries_at[sl][0][2],
                    rel_slot=sl - anchor,
                    orig_bank=cur_bank,
                    orig_slot=sl,
                    target_key=entries_at[sl][0],
                    entry_snapshot=clone_selected_entry(entries_at[sl][1], cur_bank, sl),
                )
                for sl in sel_slots
            ]
            custom_bn = self._target_bank_names.get(cur_bank, "") if (kind == "style" and scope == "bank") else ""
            return ClipboardPayload(
                from_target=True,
                cut=cut,
                kind=kind,
                scope=scope,
                src_bank=cur_bank,
                src_page=cur_page,
                items=items,
                custom_bank_name=custom_bn,
            )

        # Source tab (copy only)
        sn = cur._set_name
        src_list = self._source_items.get(sn, {}).get(kind, [])
        by_slot = {it.slot_index: idx for idx, it in enumerate(src_list) if it.bank_file.upper() == cur_bank}
        if focus == "bank":
            scope = "bank"
            sel_slots = sorted(by_slot.keys())
        elif focus == "page":
            scope = "page"
            lo, hi = cur_page * 8, cur_page * 8 + 8
            sel_slots = sorted(s for s in by_slot if lo <= s < hi)
        elif len(multi) > 1:
            scope = "slots"
            sel_slots = [s for s in multi if s in by_slot]
        else:
            scope = "slots"
            abs_sl = cur_page * 8 + (cur._selected_slot if cur._selected_slot is not None else 0)
            sel_slots = [abs_sl] if abs_sl in by_slot else []
        if not sel_slots:
            return None
        anchor = sel_slots[0]
        items = [
            ClipboardItem(
                source_set=sn,
                item_index=by_slot[sl],
                rel_slot=sl - anchor,
                orig_bank=cur_bank,
                orig_slot=sl,
            )
            for sl in sel_slots
        ]
        custom_bn = (
            self._source_bank_names.get(sn, {}).get(cur_bank, "") if (kind == "style" and scope == "bank") else ""
        )
        return ClipboardPayload(
            from_target=False,
            cut=False,
            kind=kind,
            scope=scope,
            src_bank=cur_bank,
            src_page=cur_page,
            items=items,
            custom_bank_name=custom_bn,
        )

    def _on_shortcut_copy(self) -> None:
        if self._is_text_input_focused():
            fw = QApplication.focusWidget()
            if isinstance(fw, QLineEdit):
                fw.copy()
            return
        payload = self._capture_active_payload(cut=False)
        if payload is not None:
            self._clipboard = payload
            self.statusBar().showMessage(tr("status.copied_items", count=len(payload.items)), 2500)

    def _on_shortcut_cut(self) -> None:
        if self._is_text_input_focused():
            fw = QApplication.focusWidget()
            if isinstance(fw, QLineEdit):
                fw.cut()
            return
        payload = self._capture_active_payload(cut=True)
        if payload is not None:
            self._clipboard = payload
            self.statusBar().showMessage(tr("status.cut_items", count=len(payload.items)), 2500)

    def _on_shortcut_paste(self) -> None:
        if self._is_text_input_focused():
            fw = QApplication.focusWidget()
            if isinstance(fw, QLineEdit):
                fw.paste()
            return
        if self._clipboard is None or self._tabs.currentWidget() is not self._organ_preview:
            return
        kind = self._clipboard.kind
        if self._organ_preview._current_kind != kind:
            self._organ_preview.select_kind(kind)
        dst_bank = self._organ_preview._current_bank[kind].upper()
        dst_page = self._organ_preview._current_page[kind]
        dst_slot_offset = (
            self._organ_preview._selected_slot if self._clipboard.scope == "slots" else None
        )
        completed = self._apply_payload_to_target(
            self._clipboard, dst_bank, dst_page, dst_slot_offset
        )
        if completed and self._clipboard.cut:
            self._clipboard = None

    def _on_target_drag_dropped(
        self, raw_json: str, dst_bank: str, dst_page: int, dst_slot_offset: int
    ) -> None:
        try:
            data = json.loads(raw_json)
        except ValueError:
            return
        scope = str(data.get("scope", ""))
        kind = str(data.get("kind", ""))
        src_bank = str(data.get("src_bank", "")).upper()
        src_page = int(data.get("src_page", 0))
        if kind not in self._organ_preview._KIND_CONFIG or not src_bank:
            return

        resolved_dsts, _ = self._resolve_final_slots()
        entries_at: Dict[int, Tuple[SelectionKey, SelectedEntry]] = {}
        for k, entry in self._selections.items():
            if k[1] == kind:
                rb, rsl = resolved_dsts.get(k, (entry.dst_bank.upper(), entry.dst_slot))
                if rb == src_bank:
                    entries_at[rsl] = (k, entry)

        if scope == "bank":
            sel_slots = sorted(entries_at.keys())
        elif scope == "page":
            lo, hi = src_page * 8, src_page * 8 + 8
            sel_slots = sorted(s for s in entries_at if lo <= s < hi)
        elif scope == "slots":
            raw_slots = [int(s) for s in (data.get("slots") or [])]
            sel_slots = sorted(s for s in raw_slots if s in entries_at)
        else:
            return
        if not sel_slots:
            return

        anchor = sel_slots[0]
        items = [
            ClipboardItem(
                source_set=entries_at[sl][0][0],
                item_index=entries_at[sl][0][2],
                rel_slot=sl - anchor,
                orig_bank=src_bank,
                orig_slot=sl,
                target_key=entries_at[sl][0],
                entry_snapshot=clone_selected_entry(entries_at[sl][1], src_bank, sl),
            )
            for sl in sel_slots
        ]
        custom_bn = self._target_bank_names.get(src_bank, "") if (kind == "style" and scope == "bank") else ""
        payload = ClipboardPayload(
            from_target=True,
            cut=True,
            kind=kind,
            scope=scope,
            src_bank=src_bank,
            src_page=src_page,
            items=items,
            custom_bank_name=custom_bn,
        )
        slot_opt = dst_slot_offset if dst_slot_offset >= 0 else None
        self._apply_payload_to_target(payload, dst_bank.upper(), dst_page, slot_opt)

    def _apply_payload_to_target(
        self,
        payload: ClipboardPayload,
        dst_bank: str,
        dst_page: int,
        dst_slot_offset: Optional[int],
    ) -> bool:
        kind = payload.kind
        _, _, _, n_pages = self._organ_preview._KIND_CONFIG[kind]
        dst_bf = dst_bank.upper()
        src_bf = payload.src_bank.upper()
        is_move = payload.from_target and payload.cut

        resolved_dsts, _ = self._resolve_final_slots()
        moving_keys: Set[SelectionKey] = set()
        if is_move:
            for ci in payload.items:
                if ci.target_key is not None and ci.target_key in self._selections:
                    moving_keys.add(ci.target_key)

        desired = compute_desired_slots(
            scope=payload.scope,
            rel_slots=[ci.rel_slot for ci in payload.items],
            orig_slots=[ci.orig_slot for ci in payload.items],
            dst_bank=dst_bf,
            dst_page=dst_page,
            dst_slot_offset=dst_slot_offset,
            n_pages=n_pages,
        )
        if is_move and all(
            d is not None and d == (ci.orig_bank.upper(), ci.orig_slot)
            for ci, d in zip(payload.items, desired)
        ):
            return False

        # Map occupied slots excluding the items being moved themselves.
        occ_map: Dict[Tuple[str, int], SelectionKey] = {}
        for k, entry in self._selections.items():
            if k[1] != kind or k in moving_keys:
                continue
            pos = resolved_dsts.get(k, (entry.dst_bank.upper(), entry.dst_slot))
            occ_map[pos] = k

        collisions = [i for i, d in enumerate(desired) if d is not None and d in occ_map]
        out_of_bounds = [i for i, d in enumerate(desired) if d is None]

        action = "apply"
        if collisions:
            action = ask_collision_action(self, len(collisions), is_swap=is_move)
            if action == "cancel":
                return False

        if action == "fill_free" or (out_of_bounds and not collisions):
            start_slot = (
                dst_page * 8 + (dst_slot_offset or 0) if payload.scope == "slots" else dst_page * 8
            )
            if payload.scope == "bank":
                start_slot = 0
            occupied_set = set(occ_map.keys())
            assigned = plan_fill_free_slots(
                len(payload.items), dst_bf, start_slot, occupied_set, n_pages
            )
            if any(a is None for a in assigned):
                QMessageBox.warning(
                    self,
                    tr("dialog.collision.no_space_title"),
                    tr("dialog.collision.no_space_text", count=len(payload.items)),
                )
        else:
            assigned = desired

        if is_move and action == "swap":
            move_pairs = [
                (ci, dst)
                for ci, dst in zip(payload.items, assigned)
                if dst is not None and ci.target_key is not None and ci.target_key in self._selections
            ]
            orig_slots_list = [(ci.orig_bank.upper(), ci.orig_slot) for ci, _dst in move_pairs]
            target_slots_set = {dst for _ci, dst in move_pairs}
            freed_slots = list(
                dict.fromkeys(pos for pos in orig_slots_list if pos not in target_slots_set)
            )
            used_freed: Set[Tuple[str, int]] = set()
            displaced_targets: Dict[SelectionKey, Tuple[str, int]] = {}
            pending_displaced: List[Tuple[SelectionKey, Tuple[str, int]]] = []
            for ci, dst in move_pairs:
                displaced_key = occ_map.get(dst)
                if displaced_key is None or displaced_key not in self._selections:
                    continue
                own_orig = (ci.orig_bank.upper(), ci.orig_slot)
                if own_orig not in target_slots_set and own_orig not in used_freed:
                    displaced_targets[displaced_key] = own_orig
                    used_freed.add(own_orig)
                else:
                    pending_displaced.append((displaced_key, own_orig))
            for displaced_key, fallback_pos in pending_displaced:
                free_pos = next((p for p in freed_slots if p not in used_freed), fallback_pos)
                displaced_targets[displaced_key] = free_pos
                used_freed.add(free_pos)
            for displaced_key, (d_bf, d_sl) in displaced_targets.items():
                other = self._selections[displaced_key]
                other.dst_bank = d_bf
                other.dst_slot = d_sl

        changed = False
        first_dst: Optional[Tuple[str, int]] = None
        for ci, dst in zip(payload.items, assigned):
            if dst is None:
                continue
            t_bf, t_sl = dst
            if first_dst is None:
                first_dst = dst
            displaced_key = occ_map.get((t_bf, t_sl))

            if is_move:
                if ci.target_key is None or ci.target_key not in self._selections:
                    continue
                entry = self._selections[ci.target_key]
                entry.dst_bank = t_bf
                entry.dst_slot = t_sl
                changed = True
            else:
                if action == "swap" and displaced_key is not None:
                    self._selections.pop(displaced_key, None)
                    occ_map.pop((t_bf, t_sl), None)
                if ci.entry_snapshot is not None:
                    new_entry = clone_selected_entry(ci.entry_snapshot, t_bf, t_sl)
                else:
                    src_items = self._source_items.get(ci.source_set, {}).get(kind, [])
                    if not (0 <= ci.item_index < len(src_items)):
                        continue
                    it = src_items[ci.item_index]
                    pref_key = (ci.source_set, kind, ci.item_index)
                    mask = (
                        self._source_sts_prefs.get(pref_key, STS_SECTIONS)
                        if kind == "style"
                        else STS_SECTIONS
                    )
                    new_entry = SelectedEntry(
                        item=it,
                        dst_bank=t_bf,
                        dst_slot=t_sl,
                        sts_mask=mask,
                    )
                new_key = allocate_selection_key(
                    self._selections, (ci.source_set, kind, ci.item_index)
                )
                self._selections[new_key] = new_entry
                occ_map[(t_bf, t_sl)] = new_key
                changed = True

        # Update Favorite Style custom bank names when operating on a whole bank.
        if (
            changed
            and kind == "style"
            and payload.scope == "bank"
            and dst_bf.startswith("FAVORITE")
            and src_bf != dst_bf
        ):
            src_name = payload.custom_bank_name.strip()
            dst_name = self._target_bank_names.get(dst_bf, "").strip()
            if is_move:
                if action == "swap":
                    if dst_name:
                        self._target_bank_names[src_bf] = dst_name
                    else:
                        self._target_bank_names.pop(src_bf, None)
                    if src_name:
                        self._target_bank_names[dst_bf] = src_name
                    else:
                        self._target_bank_names.pop(dst_bf, None)
                else:
                    if src_name:
                        self._target_bank_names[dst_bf] = src_name
                    self._target_bank_names.pop(src_bf, None)
            elif src_name and not dst_name:
                self._target_bank_names[dst_bf] = src_name

        if changed:
            self._commit_ui_change()
            if first_dst is not None:
                self._jump_to_target_slot(kind, first_dst[0], first_dst[1] // 8, first_dst[1] % 8)
        return changed

    def _on_target_item_moved(self, kind: str, target_idx: int, dst_bank: str, dst_slot: int) -> None:
        if not (0 <= target_idx < len(self._target_entry_keys)):
            return
        key = self._target_entry_keys[target_idx]
        entry = self._selections.get(key)
        if entry is None:
            return
        bf = dst_bank.upper()
        resolved_dsts, _ = self._resolve_final_slots()
        cur_bf, cur_sl = resolved_dsts.get(key, (entry.dst_bank.upper(), entry.dst_slot))
        if (cur_bf, cur_sl) == (bf, dst_slot):
            return
        other_keys = [
            k
            for k in self._selections
            if k != key and k[1] == kind and resolved_dsts.get(k) == (bf, dst_slot)
        ]
        if other_keys:
            other_entry = self._selections[other_keys[0]]
            other_entry.dst_bank, other_entry.dst_slot = cur_bf, cur_sl
        entry.dst_bank, entry.dst_slot = bf, dst_slot
        self._commit_ui_change()
        self._jump_to_target_slot(kind, bf, dst_slot // 8, dst_slot % 8)

    def _on_target_pad_volume_changed(self, target_idx: int, pct: int) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            entry = self._selections.get(key)
            if entry is not None and key[1] == "pad":
                entry.pad_volume_pct = max(0, min(200, int(pct)))
                self._record_undo_step()
                self._set_dirty(True)
                self._refresh_target_slot_metadata()

    def _on_target_tempo_changed(self, target_idx: int, bpm: int) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            entry = self._selections.get(key)
            if entry is not None and key[1] == "style":
                clamped = max(30, min(250, int(bpm)))
                entry.tempo_override = None if clamped == entry.item.tempo else clamped
                self._record_undo_step()
                self._set_dirty(True)
                self._refresh_target_slot_metadata()

    def _on_target_tempo_reset(self, target_idx: int) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            entry = self._selections.get(key)
            if entry is not None and key[1] == "style" and entry.tempo_override is not None:
                entry.tempo_override = None
                self._record_undo_step()
                self._set_dirty(True)
                self._refresh_target_slot_metadata()

    def _on_target_batch_tempo_applied(self, target_indices: List[int], bpm: object) -> None:
        changed = False
        for target_idx in target_indices:
            if 0 <= target_idx < len(self._target_entry_keys):
                key = self._target_entry_keys[target_idx]
                entry = self._selections.get(key)
                if entry is not None and key[1] == "style":
                    if bpm is None:
                        if entry.tempo_override is not None:
                            entry.tempo_override = None
                            changed = True
                    else:
                        clamped = max(30, min(250, int(bpm)))  # type: ignore[arg-type]
                        new_ov = None if clamped == entry.item.tempo else clamped
                        if entry.tempo_override != new_ov:
                            entry.tempo_override = new_ov
                            changed = True
        if changed:
            self._commit_ui_change()

    def _on_set_base_set(self, sn: str) -> None:
        kinds_map = self._source_items.get(sn)
        if not kinds_map:
            return
        added = False
        for kind, items in kinds_map.items():
            for idx, it in enumerate(items):
                key = (sn, kind, idx)
                if key not in self._selections:
                    self._selections[key] = SelectedEntry(
                        item=it,
                        dst_bank=it.bank_file.upper(),
                        dst_slot=it.slot_index,
                    )
                    added = True
        for bf, name in self._source_bank_names.get(sn, {}).items():
            if bf not in self._target_bank_names and name:
                self._target_bank_names[bf] = name
                added = True
        if added:
            self._commit_ui_change()

    def _on_target_bank_name_changed(self, bank_file: str, new_name: str) -> None:
        bf = bank_file.upper()
        if new_name:
            self._target_bank_names[bf] = new_name
        else:
            self._target_bank_names.pop(bf, None)
        self._commit_ui_change()

    def _on_target_item_sts_changed(self, _kind: str, target_idx: int, sts_mask: Tuple[str, ...]) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            entry = self._selections.get(key)
            if entry is not None and key[1] == "style":
                entry.sts_mask = sts_mask
                self._commit_ui_change()

    def _on_target_item_sts_override_changed(
        self,
        _kind: str,
        target_idx: int,
        sts_sec: str,
        perf_ref: Optional[Tuple[str, str, int]],
    ) -> None:
        if 0 <= target_idx < len(self._target_entry_keys):
            key = self._target_entry_keys[target_idx]
            entry = self._selections.get(key)
            if entry is not None and key[1] == "style":
                if perf_ref is None:
                    entry.sts_overrides.pop(sts_sec, None)
                else:
                    entry.sts_overrides[sts_sec] = perf_ref
                self._commit_ui_change()

    def _on_target_batch_sts_mask_applied(self, target_indices: List[int], sts_mask: Tuple[str, ...]) -> None:
        changed = False
        for target_idx in target_indices:
            if 0 <= target_idx < len(self._target_entry_keys):
                key = self._target_entry_keys[target_idx]
                entry = self._selections.get(key)
                if entry is not None and key[1] == "style":
                    entry.sts_mask = sts_mask
                    changed = True
        if changed:
            self._commit_ui_change()

    def _on_target_batch_sts_override_applied(
        self,
        target_indices: List[int],
        sts_sec: str,
        perf_ref: Optional[Tuple[str, str, int]],
    ) -> None:
        changed = False
        for target_idx in target_indices:
            if 0 <= target_idx < len(self._target_entry_keys):
                key = self._target_entry_keys[target_idx]
                entry = self._selections.get(key)
                if entry is not None and key[1] == "style":
                    if perf_ref is None:
                        if sts_sec in entry.sts_overrides:
                            entry.sts_overrides.pop(sts_sec, None)
                            changed = True
                    elif not entry.item.format_name or entry.item.format_name == "PerfV1.0":
                        entry.sts_overrides[sts_sec] = perf_ref
                        changed = True
        if changed:
            self._commit_ui_change()
