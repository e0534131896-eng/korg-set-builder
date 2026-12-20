"""Async loading, project save/load, build collection/export, and search helpers for SetBuilderMvpWindow."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtWidgets import QDialog, QFileDialog, QMenu, QMessageBox

from .clipboard_ops import SelectionKey, allocate_selection_key
from .i18n import tr
from .models import DEFAULT_OUT_SET, DEFAULT_SETS_ROOT, STS_SECTIONS, BuilderItem, SelectedEntry
from .project_io import load_builder_project, parse_source_sts_pref_key, save_builder_project
from .set_browser_dialog import SetBrowserDialog
from .theme import ltr_token, rtl_text
from .worker import BuildWorker, LoadSetWorker


class WindowBuildMixin:
    """Set loading queue, project persistence, export build orchestration, and search."""

    def _set_loading_ui_state(self, active: bool) -> None:
        self._loading_strip.setVisible(active)
        self._btn_add_set.setEnabled(not active)
        self._btn_save_proj.setEnabled(not active)
        self._btn_load_proj.setEnabled(not active)
        if active:
            self._btn_build.setEnabled(False)

    def start_load_sets(
        self,
        set_entries: Sequence[Tuple[Path, Optional[str]]],
        on_all_done: Optional[Callable[[], None]] = None,
    ) -> None:
        queue: List[Tuple[Path, str]] = []
        seen_paths: Set[Path] = {p.resolve() for p in self._source_dirs.values()}
        seen_names: Set[str] = set(self._source_dirs.keys())
        for set_dir, hint in set_entries:
            resolved = set_dir.resolve()
            if resolved in seen_paths:
                continue
            sn = hint if (hint and hint not in seen_names) else set_dir.stem
            idx = 2
            while sn in seen_names:
                sn = f"{set_dir.stem}_{idx}"
                idx += 1
            seen_paths.add(resolved)
            seen_names.add(sn)
            queue.append((set_dir, sn))

        if not queue:
            if on_all_done is not None:
                on_all_done()
            return

        self._pending_load_queue.extend(queue)
        if on_all_done is not None:
            self._post_load_callback = on_all_done
        if self._load_worker is None:
            self._start_next_queued_load()

    def _start_next_queued_load(self) -> None:
        if not self._pending_load_queue:
            self._set_loading_ui_state(False)
            cb = self._post_load_callback
            self._post_load_callback = None
            self._recalculate_stats()
            if cb is not None:
                cb()
            return

        set_dir, sn = self._pending_load_queue.pop(0)
        self._set_loading_ui_state(True)
        self._load_progress.setValue(0)
        self._load_status_lbl.setText(tr("header.loading_set", sn=sn))

        worker = LoadSetWorker(set_dir, sn)
        self._load_worker = worker
        worker.progress.connect(self._on_load_progress)
        worker.finished_set.connect(self._on_worker_set_finished)
        worker.failed.connect(self._on_worker_set_failed)
        worker.start()

    def _on_load_progress(self, cur: int, total: int, msg: str) -> None:
        self._load_progress.setRange(0, max(1, total))
        self._load_progress.setValue(cur)
        self._load_status_lbl.setText(msg)

    def _on_worker_set_finished(
        self,
        sn: str,
        resolved_dir: Path,
        styles: List[BuilderItem],
        perfs: List[BuilderItem],
        pads: List[BuilderItem],
        bank_names: Dict[str, str],
    ) -> None:
        if self._load_worker is not None:
            self._load_worker.wait()
            self._load_worker = None
        self._on_set_items_loaded(sn, resolved_dir, styles, perfs, pads, bank_names)
        self._start_next_queued_load()

    def _on_worker_set_failed(self, err_msg: str) -> None:
        if self._load_worker is not None:
            self._load_worker.wait()
            self._load_worker = None
        self._pending_load_queue.clear()
        self._post_load_callback = None
        self._set_loading_ui_state(False)
        self._recalculate_stats()
        QMessageBox.critical(self, tr("dialog.load_set.error_title"), err_msg)

    def _on_add_set_clicked(self) -> None:
        custom = Path(self._settings.default_sets_dir) if self._settings.default_sets_dir else None
        if custom is not None and custom.is_dir():
            start_dir = custom
        elif DEFAULT_SETS_ROOT.is_dir():
            start_dir = DEFAULT_SETS_ROOT
        else:
            start_dir = Path.home()
        dlg = SetBrowserDialog(mode="import", start_dir=start_dir, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen_dirs = dlg.selected_sets()
            if chosen_dirs:
                self.start_load_sets([(p, None) for p in chosen_dirs])

    def save_project_file(self, path: Path) -> None:
        save_builder_project(
            path=path,
            source_dirs=self._source_dirs,
            selections=self._selections,
            target_bank_names=self._target_bank_names,
            auto_relocate_perfs=self._auto_relocate_perfs,
            auto_relocate_pads=self._auto_relocate_pads,
            source_sts_prefs=self._source_sts_prefs,
        )
        self._project_path = path
        self._set_dirty(False)
        self._clear_autosave()
        self._update_window_title()

    def _on_save_project_clicked(self) -> bool:
        default_path = str(self._project_path or (DEFAULT_SETS_ROOT.parent / "project.korgproj"))
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.project.save_title"), default_path, "Korg Set Project (*.korgproj *.json)"
        )
        if not chosen:
            return False
        p = Path(chosen)
        if not p.suffix:
            p = p.with_suffix(".korgproj")
        try:
            self.save_project_file(p)
            return True
        except Exception as exc:
            QMessageBox.critical(self, tr("dialog.project.save_error"), str(exc))
            return False

    def _update_sources_label(self) -> None:
        visible = [
            f"\u2066{k}\u2069 (\u2066{v}\u2069)"
            for k, v in self._source_dirs.items()
            if k not in self._hidden_source_sets
        ]
        hidden_cnt = len(self._hidden_source_sets)
        if not visible and hidden_cnt == 0:
            self._sources_lbl.setText(rtl_text(tr("status.sources_empty", ext=ltr_token(".SET"))))
            return
        list_str = ", ".join(visible) if visible else tr("status.sources_none_open")
        text = tr("status.sources_prefix", list=list_str)
        if hidden_cnt:
            text += tr("status.sources_hidden", count=hidden_cnt)
        self._sources_lbl.setText(text)

    def _source_usage_counts(self, sn: str) -> Tuple[int, int]:
        sel_cnt = sum(1 for key in self._selections if key[0] == sn)
        ov_cnt = sum(
            1
            for entry in self._selections.values()
            for p_sn, _p_bf, _p_sl in entry.sts_overrides.values()
            if p_sn == sn
        )
        return sel_cnt, ov_cnt

    def _cleanup_unused_hidden_sets(self) -> None:
        for sn in list(self._hidden_source_sets):
            sel_cnt, ov_cnt = self._source_usage_counts(sn)
            if sel_cnt == 0 and ov_cnt == 0:
                self._hidden_source_sets.discard(sn)
                self._source_dirs.pop(sn, None)
                self._source_items.pop(sn, None)
                self._source_bank_names.pop(sn, None)
                for k in [k for k in self._source_sts_prefs if k[0] == sn]:
                    self._source_sts_prefs.pop(k, None)
                self._update_sources_label()

    def _on_tab_close_requested(self, tab_idx: int) -> None:
        if tab_idx <= 0:
            return
        widget = self._tabs.widget(tab_idx)
        sn = next((name for name, w in self._source_previews.items() if w is widget), None)
        if sn is not None:
            self.remove_set(sn)

    def _on_tab_context_menu(self, pos) -> None:
        tab_idx = self._tabs.tabBar().tabAt(pos)
        if tab_idx <= 0:
            return
        widget = self._tabs.widget(tab_idx)
        sn = next((name for name, w in self._source_previews.items() if w is widget), None)
        if sn is None:
            return
        menu = QMenu(self)
        act_remove = menu.addAction(tr("dialog.remove_set.menu", sn=sn))
        if menu.exec(self._tabs.tabBar().mapToGlobal(pos)) == act_remove:
            self.remove_set(sn)

    def remove_set(self, sn: str, mode: Optional[str] = None) -> bool:
        """Remove a source SET tab, keeping or removing its copied items/overrides.

        mode: None (prompt user), "keep" (hide tab, preserve items for export), "remove_all".
        """
        if sn not in self._source_dirs:
            return False
        sel_cnt, ov_cnt = self._source_usage_counts(sn)
        has_refs = (sel_cnt + ov_cnt) > 0

        chosen = mode
        if chosen is None:
            if not has_refs:
                ans = QMessageBox.question(
                    self,
                    tr("dialog.remove_set.title"),
                    tr("dialog.remove_set.text", sn=sn),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return False
                chosen = "remove_all"
            else:
                parts: List[str] = []
                if sel_cnt:
                    parts.append(tr("dialog.remove_set.part_items", count=sel_cnt))
                if ov_cnt:
                    parts.append(tr("dialog.remove_set.part_sts", count=ov_cnt))
                box = QMessageBox(self)
                box.setWindowTitle(tr("dialog.remove_set.used_title"))
                box.setIcon(QMessageBox.Icon.Question)
                box.setText(
                    tr(
                        "dialog.remove_set.used_text",
                        sn=sn,
                        parts=tr("dialog.remove_set.parts_join").join(parts),
                    )
                )
                btn_keep = box.addButton(tr("dialog.remove_set.keep_hidden"), QMessageBox.ButtonRole.AcceptRole)
                btn_drop = box.addButton(tr("dialog.remove_set.drop_all"), QMessageBox.ButtonRole.DestructiveRole)
                box.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
                box.setDefaultButton(btn_keep)
                box.exec()
                clicked = box.clickedButton()
                if clicked == btn_keep:
                    chosen = "keep"
                elif clicked == btn_drop:
                    chosen = "remove_all"
                else:
                    return False

        w = self._source_previews.pop(sn, None)
        if w is not None:
            idx = self._tabs.indexOf(w)
            if idx >= 0:
                self._tabs.removeTab(idx)
            w.deleteLater()

        if chosen == "keep" and has_refs:
            self._hidden_source_sets.add(sn)
        else:
            self._hidden_source_sets.discard(sn)
            for key in [k for k in self._selections if k[0] == sn]:
                self._selections.pop(key, None)
            for entry in self._selections.values():
                for sec in [s for s, (p_sn, _b, _sl) in entry.sts_overrides.items() if p_sn == sn]:
                    entry.sts_overrides.pop(sec, None)
            for k in [k for k in self._source_sts_prefs if k[0] == sn]:
                self._source_sts_prefs.pop(k, None)
            self._source_dirs.pop(sn, None)
            self._source_items.pop(sn, None)
            self._source_bank_names.pop(sn, None)

        self._update_sources_label()
        if not (chosen == "keep" and has_refs):
            self._reset_undo_history()
        self._set_dirty(True)
        self._recalculate_stats()
        return True

    def _clear_workspace(self) -> None:
        self._selections.clear()
        self._source_sts_prefs.clear()
        self._target_bank_names.clear()
        self._source_dirs.clear()
        self._source_bank_names.clear()
        self._source_items.clear()
        self._hidden_source_sets.clear()
        for w in self._source_previews.values():
            idx = self._tabs.indexOf(w)
            if idx >= 0:
                self._tabs.removeTab(idx)
            w.deleteLater()
        self._source_previews.clear()
        self._reset_undo_history()
        self._update_sources_label()

    def load_project_file(self, path: Path, async_load: bool = True, is_recovery: bool = False) -> None:
        data = load_builder_project(path)
        sources_raw: Dict[str, str] = data.get("sources", {})
        missing_dirs = [p for p in sources_raw.values() if not Path(p).is_dir()]
        if missing_dirs:
            raise FileNotFoundError(tr("dialog.project.missing_dirs", dirs="\n".join(missing_dirs)))

        self._suppress_dirty = True
        try:
            self._clear_workspace()
            self._target_bank_names = {
                str(k).upper(): str(v) for k, v in (data.get("target_bank_names") or {}).items()
            }
            self._auto_relocate_perfs = bool(data.get("auto_relocate_perfs", self._settings.auto_relocate_perfs))
            self._auto_relocate_pads = bool(data.get("auto_relocate_pads", self._settings.auto_relocate_pads))
        finally:
            self._suppress_dirty = False

        def _apply_selections() -> None:
            self._suppress_dirty = True
            try:
                for raw_k, raw_v in (data.get("source_sts_prefs") or {}).items():
                    parsed = parse_source_sts_pref_key(raw_k)
                    if parsed is not None:
                        self._source_sts_prefs[parsed] = tuple(s for s in raw_v if s in STS_SECTIONS)
                lookup: Dict[Tuple[str, str, str, int], Tuple[int, BuilderItem]] = {}
                for sn, kind_map in self._source_items.items():
                    for kind, items in kind_map.items():
                        for idx, it in enumerate(items):
                            lookup[(sn, kind, it.bank_file.upper(), it.slot_index)] = (idx, it)
                for rec in data.get("selections", []):
                    sn = rec["set_name"]
                    kind = rec["kind"]
                    found = lookup.get((sn, kind, str(rec["src_bank"]).upper(), int(rec["src_slot"])))
                    if found is None:
                        continue
                    idx, it = found
                    raw_ov = rec.get("sts_overrides") or {}
                    ov_parsed = {
                        sec: (str(val[0]), str(val[1]).upper(), int(val[2]))
                        for sec, val in raw_ov.items()
                        if isinstance(val, list) and len(val) == 3
                    }
                    sel_key = allocate_selection_key(self._selections, (sn, kind, idx))
                    self._selections[sel_key] = SelectedEntry(
                        item=it,
                        dst_bank=str(rec["dst_bank"]).upper(),
                        dst_slot=int(rec["dst_slot"]),
                        sts_mask=tuple(rec.get("sts_mask", STS_SECTIONS)),
                        custom_name=rec.get("custom_name"),
                        sts_overrides=ov_parsed,
                        tempo_override=rec.get("tempo_override"),
                        pad_volume_pct=int(rec.get("pad_volume_pct", 100)),
                    )
                self._project_path = None if is_recovery else path
            finally:
                self._suppress_dirty = False
            self._set_dirty(is_recovery)
            self._reset_undo_history()
            self._update_window_title()
            self._recalculate_stats()

        entries = [(Path(p_str), sn) for sn, p_str in sources_raw.items()]
        if async_load and entries:
            self.start_load_sets(entries, on_all_done=_apply_selections)
        else:
            self._suppress_dirty = True
            try:
                for sdir, sn in entries:
                    self.add_set_folder(sdir, set_name_hint=sn)
            finally:
                self._suppress_dirty = False
            _apply_selections()

    def _on_load_project_clicked(self) -> None:
        if self._dirty:
            ans = QMessageBox.question(
                self,
                tr("dialog.unsaved.title"),
                tr("dialog.unsaved.load_text"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("dialog.project.load_title"), str(DEFAULT_SETS_ROOT.parent), "Korg Set Project (*.korgproj *.json)"
        )
        if not chosen:
            return
        try:
            self.load_project_file(Path(chosen), async_load=True)
        except Exception as exc:
            QMessageBox.critical(self, tr("dialog.project.load_error"), str(exc))

    def collect_build_ops(
        self,
    ) -> Tuple[
        Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]],
        Dict[str, List[Optional[Tuple[str, ...]]]],
        Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]],
        Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]], List[Optional[int]]]],
    ]:
        resolved_dsts, _ = self._resolve_final_slots()
        style_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]] = defaultdict(lambda: ([], []))
        style_sts_masks: Dict[str, List[Optional[Tuple[str, ...]]]] = defaultdict(list)
        perf_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]] = defaultdict(lambda: ([], []))
        pad_ops: Dict[str, Tuple[List[Tuple[str, int]], List[Tuple[str, int]], List[Optional[int]]]] = defaultdict(
            lambda: ([], [], [])
        )

        for key, entry in self._selections.items():
            sn, kind = key[0], key[1]
            it = entry.item
            dst = resolved_dsts[key]
            if kind == "style":
                style_ops[sn][0].append((it.bank_file, it.slot_index))
                style_ops[sn][1].append(dst)
                eff_mask = tuple(s for s in entry.sts_mask if s not in entry.sts_overrides)
                style_sts_masks[sn].append(None if (len(eff_mask) == 4 and not entry.sts_overrides) else eff_mask)
            elif kind == "perf":
                perf_ops[sn][0].append((it.bank_file, it.slot_index))
                perf_ops[sn][1].append(dst)
            elif kind == "pad":
                pad_ops[sn][0].append((it.bank_file, it.slot_index))
                pad_ops[sn][1].append(dst)
                pad_ops[sn][2].append(None)

        return dict(style_ops), dict(style_sts_masks), dict(perf_ops), dict(pad_ops)

    def collect_build_modifiers(
        self,
    ) -> Tuple[Dict[str, List[Optional[int]]], Dict[str, List[Optional[int]]]]:
        style_tempos: Dict[str, List[Optional[int]]] = defaultdict(list)
        pad_volume_scales: Dict[str, List[Optional[int]]] = defaultdict(list)
        for key, entry in self._selections.items():
            sn, kind = key[0], key[1]
            if kind == "style":
                style_tempos[sn].append(entry.tempo_override)
            elif kind == "pad":
                pad_volume_scales[sn].append(entry.pad_volume_pct if entry.pad_volume_pct != 100 else None)
        return dict(style_tempos), dict(pad_volume_scales)

    def collect_renames(
        self,
    ) -> Tuple[List[Tuple[str, int, str]], List[Tuple[str, int, str]], List[Tuple[str, int, str]]]:
        resolved_dsts, _ = self._resolve_final_slots()
        s_renames: List[Tuple[str, int, str]] = []
        p_renames: List[Tuple[str, int, str]] = []
        d_renames: List[Tuple[str, int, str]] = []
        for key, entry in self._selections.items():
            if entry.custom_name and entry.custom_name != entry.item.name:
                bf, sl = resolved_dsts[key]
                rec = (bf, sl, entry.custom_name)
                if key[1] == "style":
                    s_renames.append(rec)
                elif key[1] == "perf":
                    p_renames.append(rec)
                elif key[1] == "pad":
                    d_renames.append(rec)
        return s_renames, p_renames, d_renames

    def collect_sts_overrides(self) -> Dict[str, List[Tuple[str, int, str, str, int]]]:
        resolved_dsts, _ = self._resolve_final_slots()
        by_perf_set: Dict[str, List[Tuple[str, int, str, str, int]]] = defaultdict(list)
        for key, entry in self._selections.items():
            if key[1] != "style" or not entry.sts_overrides:
                continue
            tgt_bank, tgt_slot = resolved_dsts[key]
            for sts_sec, (perf_sn, perf_bf, perf_sl) in entry.sts_overrides.items():
                if sts_sec in entry.sts_mask:
                    by_perf_set[perf_sn].append((tgt_bank, tgt_slot, sts_sec, perf_bf, perf_sl))
        return dict(by_perf_set)

    def _on_build_clicked(self) -> None:
        custom = Path(self._settings.default_export_dir) if self._settings.default_export_dir else None
        if custom is not None and custom.is_dir():
            start_dir = custom
        elif DEFAULT_OUT_SET.parent.is_dir():
            start_dir = DEFAULT_OUT_SET.parent
        else:
            start_dir = Path.home()
        dlg = SetBrowserDialog(
            mode="export",
            start_dir=start_dir,
            default_export_name=DEFAULT_OUT_SET.name,
            parent=self,
        )
        self._export_dialog = dlg
        dlg.export_requested.connect(self._start_export_build)
        dlg.exec()
        self._export_dialog = None

    def _start_export_build(self, out_dir: Path) -> None:
        if out_dir.suffix.upper() != ".SET":
            out_dir = out_dir.with_suffix(".SET")

        resolved_out = out_dir.resolve()
        for sn, src_path in self._source_dirs.items():
            resolved_src = src_path.resolve()
            if (
                resolved_out == resolved_src
                or resolved_out.is_relative_to(resolved_src)
                or resolved_src.is_relative_to(resolved_out)
            ):
                msg = tr("dialog.export.invalid_target_msg", sn=sn, path=resolved_src)
                if self._export_dialog is not None:
                    self._export_dialog.set_build_finished(False, msg)
                else:
                    QMessageBox.critical(self, tr("dialog.export.invalid_target_title"), msg)
                return

        style_ops, style_sts_masks, perf_ops, pad_ops = self.collect_build_ops()
        style_tempos, pad_volume_scales = self.collect_build_modifiers()
        style_renames, perf_renames, pad_renames = self.collect_renames()
        sts_overrides_by_perf_set = self.collect_sts_overrides()
        self._btn_build.setEnabled(False)
        self._btn_build.setText(rtl_text(tr("header.building")))
        self._build_progress.setRange(0, 100)
        self._build_progress.setValue(0)
        self._build_progress.setFormat(rtl_text(tr("browser.starting_build")))
        self._build_progress.setVisible(True)
        self._worker = BuildWorker(
            out_dir,
            dict(self._source_dirs),
            style_ops,
            style_sts_masks,
            perf_ops,
            pad_ops,
            style_renames=style_renames,
            perf_renames=perf_renames,
            pad_renames=pad_renames,
            target_bank_names=dict(self._target_bank_names),
            sts_overrides_by_perf_set=sts_overrides_by_perf_set,
            style_tempos=style_tempos,
            pad_volume_scales=pad_volume_scales,
        )
        self._worker.progress_changed.connect(self._on_build_progress)
        self._worker.finished_report.connect(self._on_build_finished)
        self._worker.start()

    def _on_build_progress(self, cur: int, total: int, msg: str) -> None:
        self._build_progress.setRange(0, max(1, total))
        self._build_progress.setValue(cur)
        self._build_progress.setFormat(f"%p% — {msg}")
        if self._export_dialog is not None:
            self._export_dialog.set_build_progress(cur, total, msg)

    def _on_build_finished(self, ok: bool, report_text: str) -> None:
        if self._worker is not None:
            self._worker.wait()
            self._worker = None
        self._build_progress.setVisible(False)
        self._btn_build.setText(tr("header.build_set"))
        self._recalculate_stats()
        if self._export_dialog is not None:
            self._export_dialog.set_build_finished(ok, report_text)
        elif ok:
            QMessageBox.information(self, tr("dialog.export.success_title"), report_text.strip())
        else:
            QMessageBox.critical(self, tr("dialog.export.error_title"), report_text.strip())

    def _jump_to_preview_slot(
        self, widget: OrganPreviewWidget, kind: str, bank_file: str, page_idx: int, slot_offset: int
    ) -> None:
        self._tabs.setCurrentWidget(widget)
        widget.select_kind(kind)
        widget.select_bank(bank_file)
        widget.select_page(page_idx)
        widget.select_slot(slot_offset)

    def _jump_to_target_slot(self, kind: str, bank_file: str, page_idx: int, slot_offset: int) -> None:
        self._jump_to_preview_slot(self._organ_preview, kind, bank_file, page_idx, slot_offset)

    def _on_search_text_changed(self, text: str) -> None:
        if len(text.strip()) >= 2:
            self._search_timer.start()
        else:
            self._search_timer.stop()

    def _on_search_triggered(self) -> None:
        self._search_timer.stop()
        query = self._search_edit.text().strip().lower()
        if not query:
            return
        search_all = bool(self._search_scope_combo.currentData())
        current_widget = self._tabs.currentWidget()

        matches: List[Tuple[str, OrganPreviewWidget, str, str, int, str]] = []
        if search_all or current_widget is self._organ_preview:
            resolved_dsts, _ = self._resolve_final_slots()
            for key, entry in self._selections.items():
                eff_name = entry.effective_name()
                if query in eff_name.lower() or query in entry.item.name.lower():
                    bf, sl = resolved_dsts[key]
                    matches.append((eff_name, self._organ_preview, key[1], bf, sl, tr("common.final_set")))

        for sn, src_widget in self._source_previews.items():
            if not search_all and current_widget is not src_widget:
                continue
            for kind, items in self._source_items.get(sn, {}).items():
                for it in items:
                    if query in it.name.lower():
                        matches.append((it.name, src_widget, kind, it.bank_file.upper(), it.slot_index, sn))

        menu = QMenu(self._search_edit)
        if not matches:
            empty_act = menu.addAction(tr("search.no_results"))
            empty_act.setEnabled(False)
        else:
            for name, widget, kind, bf, sl, tab_lbl in matches[:40]:
                pg, pos = sl // 8, (sl % 8) + 1
                act = menu.addAction(f"{name}  [{kind}]  ({tab_lbl}: {bf} P{pg + 1} #{pos})")
                act.triggered.connect(
                    lambda _chk=False, w=widget, k=kind, b=bf, p=pg, o=sl % 8: self._jump_to_preview_slot(
                        w, k, b, p, o
                    )
                )
        menu.popup(self._search_edit.mapToGlobal(self._search_edit.rect().bottomLeft()))
