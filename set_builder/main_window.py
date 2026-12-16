"""Main PyQt6 window for the Korg Pa600 Set Builder MVP (per-SET Pa600 tabs + Final Set tab)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import sys
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import Qt, qInstallMessageHandler
from PyQt6.QtGui import QAction, QCloseEvent, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStyle,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from korg_pa.bank_names import read_favorite_bank_names
from korg_pa.merger import PAD_BANK_IDS, PERF_BANK_IDS
from korg_pa.pcm import PA600_MAX_PCM_BYTES

from .models import (
    DEFAULT_SETS_ROOT,
    STS_SECTIONS,
    BuilderItem,
    SelectedEntry,
    load_set_items,
)
from .organ_preview import KindSlotsMap, OrganPreviewWidget, PreviewSlotInfo
from .project_io import load_builder_project, save_builder_project
from .theme import STUDIO_QSS, loading_bar_qss, ram_bar_qss
from .worker import BuildWorker, LoadSetWorker

DEFAULT_OUT_SET = DEFAULT_SETS_ROOT / "סופי.SET"


class SetBuilderMvpWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Korg Pa600 Set Builder — MVP")
        icon_path = Path(__file__).resolve().parent / "assets" / "app_icon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(1280, 780)

        self._source_dirs: Dict[str, Path] = {}
        self._source_bank_names: Dict[str, Dict[str, str]] = {}
        self._source_items: Dict[str, Dict[str, List[BuilderItem]]] = {}
        self._source_previews: Dict[str, OrganPreviewWidget] = {}
        self._selections: Dict[Tuple[str, str, int], SelectedEntry] = {}
        self._target_bank_names: Dict[str, str] = {}
        self._target_entry_keys: List[Tuple[str, str, int]] = []

        self._worker: Optional[BuildWorker] = None
        self._load_worker: Optional[LoadSetWorker] = None
        self._pending_load_queue: List[Tuple[Path, str]] = []
        self._post_load_callback: Optional[Callable[[], None]] = None
        self._dirty = False
        self._suppress_dirty = False
        self._project_path: Optional[Path] = None

        self._init_ui()
        self._update_window_title()
        self._recalculate_stats()

    def _update_window_title(self) -> None:
        base = "Korg Pa600 Set Builder — MVP"
        if self._project_path is not None:
            base += f" [{self._project_path.name}]"
        if self._dirty:
            base += " *"
        self.setWindowTitle(base)

    def _set_dirty(self, dirty: bool = True) -> None:
        if self._suppress_dirty and dirty:
            return
        if self._dirty != dirty:
            self._dirty = dirty
            self._update_window_title()

    def _init_ui(self) -> None:
        self.setStyleSheet(STUDIO_QSS)
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        st = self.style()
        header = QFrame()
        header.setObjectName("studioHeader")
        header_lay = QHBoxLayout(header)
        header_lay.setContentsMargins(14, 8, 14, 8)
        header_lay.setSpacing(10)

        self._btn_add_set = QPushButton("הוסף סט (.SET)")
        self._btn_add_set.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self._btn_add_set.clicked.connect(self._on_add_set_clicked)

        self._btn_save_proj = QPushButton("שמור פרויקט")
        self._btn_save_proj.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self._btn_save_proj.clicked.connect(self._on_save_project_clicked)

        self._btn_load_proj = QPushButton("טען פרויקט")
        self._btn_load_proj.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self._btn_load_proj.clicked.connect(self._on_load_project_clicked)

        self._btn_options = QToolButton()
        self._btn_options.setText("אפשרויות")
        self._btn_options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        opts_menu = QMenu(self._btn_options)
        self._chk_auto_relocate_perfs = QAction("שבץ \u2066Performances\u2069 מתנגשים אוטומטית במקום פנוי", self)
        self._chk_auto_relocate_perfs.setCheckable(True)
        self._chk_auto_relocate_perfs.setChecked(True)
        self._chk_auto_relocate_perfs.toggled.connect(self._on_relocate_toggled)
        self._chk_auto_relocate_pads = QAction("שבץ פאדים מתנגשים אוטומטית במקום פנוי", self)
        self._chk_auto_relocate_pads.setCheckable(True)
        self._chk_auto_relocate_pads.setChecked(True)
        self._chk_auto_relocate_pads.toggled.connect(self._on_relocate_toggled)
        opts_menu.addAction(self._chk_auto_relocate_perfs)
        opts_menu.addAction(self._chk_auto_relocate_pads)
        self._btn_options.setMenu(opts_menu)

        center_meter = QWidget()
        center_lay = QVBoxLayout(center_meter)
        center_lay.setContentsMargins(0, 0, 0, 0)
        center_lay.setSpacing(3)

        self._ram_bar = QProgressBar()
        self._ram_bar.setRange(0, 1000)
        self._ram_bar.setMinimumWidth(280)
        self._ram_bar.setFixedHeight(20)
        self._ram_bar.setFormat("0.00 / 96.00 MiB")
        self._apply_ram_bar_style("#10B981")

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(2, 0, 2, 0)
        meta_row.setSpacing(10)
        self._stats_lbl = QLabel()
        self._stats_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        self._collision_lbl = QLabel()
        self._collision_lbl.setStyleSheet("font-size: 11px; font-weight: 700;")
        meta_row.addWidget(self._stats_lbl)
        meta_row.addStretch()
        meta_row.addWidget(self._collision_lbl)

        center_lay.addWidget(self._ram_bar)
        center_lay.addLayout(meta_row)

        self._btn_build = QPushButton("בנה ואמת סט")
        self._btn_build.setObjectName("primaryBuildBtn")
        self._btn_build.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton))
        self._btn_build.clicked.connect(self._on_build_clicked)

        header_lay.addWidget(self._btn_add_set)
        header_lay.addWidget(self._btn_save_proj)
        header_lay.addWidget(self._btn_load_proj)
        header_lay.addWidget(self._btn_options)
        header_lay.addStretch(1)
        header_lay.addWidget(center_meter, stretch=2)
        header_lay.addStretch(1)
        header_lay.addWidget(self._btn_build)
        main_layout.addWidget(header)

        workspace = QWidget()
        ws_lay = QVBoxLayout(workspace)
        ws_lay.setContentsMargins(12, 8, 12, 8)
        ws_lay.setSpacing(6)

        self._loading_strip = QWidget()
        load_layout = QHBoxLayout(self._loading_strip)
        load_layout.setContentsMargins(0, 0, 0, 0)
        load_layout.setSpacing(8)
        self._load_status_lbl = QLabel("טוען...")
        self._load_status_lbl.setStyleSheet("color: #10B981; font-weight: bold;")
        self._load_progress = QProgressBar()
        self._load_progress.setRange(0, 100)
        self._load_progress.setMinimumHeight(18)
        self._load_progress.setStyleSheet(loading_bar_qss())
        load_layout.addWidget(self._load_status_lbl)
        load_layout.addWidget(self._load_progress, stretch=1)
        self._loading_strip.setVisible(False)
        ws_lay.addWidget(self._loading_strip)

        self._tabs = QTabWidget()
        self._organ_preview = OrganPreviewWidget(mode="target")
        self._organ_preview.item_renamed.connect(self._on_target_item_renamed)
        self._organ_preview.item_removed.connect(self._on_target_item_removed)
        self._organ_preview.bank_removed.connect(self._on_target_bank_removed)
        self._organ_preview.bank_name_changed.connect(self._on_target_bank_name_changed)
        self._organ_preview.target_item_sts_changed.connect(self._on_target_item_sts_changed)
        self._organ_preview.target_item_sts_override_changed.connect(self._on_target_item_sts_override_changed)
        self._tabs.addTab(
            self._organ_preview,
            self.style().standardIcon(QStyle.StandardPixmap.SP_DriveHDIcon),
            "הסט הסופי",
        )

        ws_lay.addWidget(self._tabs, stretch=1)
        main_layout.addWidget(workspace, stretch=1)

        footer = QFrame()
        footer.setObjectName("studioFooter")
        footer_lay = QHBoxLayout(footer)
        footer_lay.setContentsMargins(14, 5, 14, 5)
        self._sources_lbl = QLabel("סטים טעונים: אין (לחץ 'הוסף סט (.SET)')")
        self._sources_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        footer_lay.addWidget(self._sources_lbl)
        footer_lay.addStretch()
        main_layout.addWidget(footer)

    def _apply_ram_bar_style(self, chunk_color: str) -> None:
        self._ram_bar.setStyleSheet(ram_bar_qss(chunk_color))

    def _unique_set_name(self, set_dir: Path) -> Optional[str]:
        resolved = set_dir.resolve()
        for existing_path in self._source_dirs.values():
            if existing_path.resolve() == resolved:
                return None
        base = set_dir.stem
        name = base
        idx = 2
        while name in self._source_dirs:
            name = f"{base}_{idx}"
            idx += 1
        return name

    def _resolve_target_set_name(self, set_dir: Path, set_name_hint: Optional[str] = None) -> Optional[str]:
        if set_name_hint and set_name_hint not in self._source_dirs:
            return set_name_hint
        return self._unique_set_name(set_dir)

    def add_set_folder(self, set_dir: Path, set_name_hint: Optional[str] = None) -> Optional[str]:
        sn = self._resolve_target_set_name(set_dir, set_name_hint=set_name_hint)
        if sn is None:
            for k, v in self._source_dirs.items():
                if v.resolve() == set_dir.resolve():
                    return k
            return None

        styles, perfs, pads = load_set_items(set_dir, set_name=sn)
        bank_names = read_favorite_bank_names(set_dir)
        self._on_set_items_loaded(sn, set_dir.resolve(), styles, perfs, pads, bank_names)
        return sn

    def _on_set_items_loaded(
        self,
        sn: str,
        resolved_dir: Path,
        styles: List[BuilderItem],
        perfs: List[BuilderItem],
        pads: List[BuilderItem],
        bank_names: Optional[Dict[str, str]] = None,
    ) -> None:
        self._source_dirs[sn] = resolved_dir
        self._source_bank_names[sn] = bank_names or {}
        self._source_items[sn] = {"style": styles, "perf": perfs, "pad": pads}

        src_widget = OrganPreviewWidget(mode="source", set_name=sn)
        src_widget.source_bank_action.connect(
            lambda kind, sb, db, add, s=sn: self._on_source_bank_action(s, kind, sb, db, add)
        )
        src_widget.source_page_action.connect(
            lambda kind, sb, sp, db, dp, add, s=sn: self._on_source_page_action(s, kind, sb, sp, db, dp, add)
        )
        src_widget.source_item_action.connect(
            lambda kind, idx, db, dsl, mask, add, s=sn: self._on_source_item_action(s, kind, idx, db, dsl, mask, add)
        )
        src_widget.source_item_sts_changed.connect(
            lambda kind, idx, mask, s=sn: self._on_source_item_sts_changed(s, kind, idx, mask)
        )
        src_widget.source_item_sts_override_changed.connect(
            lambda kind, idx, sec, pref, s=sn: self._on_source_item_sts_override_changed(s, kind, idx, sec, pref)
        )
        src_widget.set_base_requested.connect(lambda s=sn: self._on_set_base_set(s))

        self._source_previews[sn] = src_widget
        self._sync_perf_choices()
        tab_idx = self._tabs.addTab(
            src_widget,
            self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon),
            sn,
        )
        self._tabs.setCurrentIndex(tab_idx)

        self._sources_lbl.setText(
            "סטים טעונים: "
            + ", ".join(f"\u2066{k}\u2069 (\u2066{v}\u2069)" for k, v in self._source_dirs.items())
        )
        self._set_dirty(True)
        self._recalculate_stats()

    def _commit_ui_change(self) -> None:
        self._set_dirty(True)
        self._recalculate_stats()

    def _on_relocate_toggled(self) -> None:
        self._commit_ui_change()

    def _on_source_bank_action(self, sn: str, kind: str, src_bank: str, dst_bank: str, add: bool) -> None:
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
                        sts_mask=prev.sts_mask if prev else STS_SECTIONS,
                        custom_name=prev.custom_name if prev else None,
                    )
                else:
                    self._selections.pop(key, None)

        if add and kind == "style" and dst_bf.startswith("FAVORITE") and dst_bf not in self._target_bank_names:
            src_custom = self._source_bank_names.get(sn, {}).get(src_bf, "")
            if src_custom:
                self._target_bank_names[dst_bf] = src_custom
        self._commit_ui_change()

    def _on_source_page_action(
        self, sn: str, kind: str, src_bank: str, src_page: int, dst_bank: str, dst_page: int, add: bool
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
                        sts_mask=prev.sts_mask if prev else STS_SECTIONS,
                        custom_name=prev.custom_name if prev else None,
                    )
                else:
                    self._selections.pop(key, None)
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
            self._selections[key] = SelectedEntry(
                item=items[item_idx],
                dst_bank=dst_bank.upper(),
                dst_slot=dst_slot,
                sts_mask=sts_mask if kind == "style" else STS_SECTIONS,
                custom_name=prev.custom_name if prev else None,
            )
        else:
            self._selections.pop(key, None)
        self._commit_ui_change()

    def _on_source_item_sts_changed(self, sn: str, _kind: str, item_idx: int, sts_mask: Tuple[str, ...]) -> None:
        key = (sn, "style", item_idx)
        entry = self._selections.get(key)
        if entry is not None:
            entry.sts_mask = sts_mask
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
        if to_remove:
            for key in to_remove:
                self._selections.pop(key, None)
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

    def _perf_lookup(self) -> Dict[Tuple[str, str, int], BuilderItem]:
        out: Dict[Tuple[str, str, int], BuilderItem] = {}
        for sn, kinds in self._source_items.items():
            for it in kinds.get("perf", ()):
                out[(sn, it.bank_file.upper(), it.slot_index)] = it
        return out

    def _sync_perf_choices(self, resolved_dsts: Optional[Dict[Tuple[str, str, int], Tuple[str, int]]] = None) -> None:
        tabs_data: List[Tuple[str, List[Tuple[str, str, int, str]]]] = []
        final_perfs: List[Tuple[str, str, int, str]] = []
        if resolved_dsts is None:
            resolved_dsts, _ = self._resolve_final_slots()
        for key, entry in self._selections.items():
            if key[1] == "perf" and entry.item.format_name == "PerfV1.0":
                _dst_b, dst_sl = resolved_dsts.get(key, (entry.dst_bank, entry.dst_slot))
                # Store the source (sn, src_bank, src_slot) as the ref, positioned at dst_sl in the Final tab?
                # Better: position by dst_b/dst_sl in UI? _PerfLcdTab keys by (bf, sl), so use (sn, src_bf, src_sl) if same,
                # or keep source bank/slot for source tabs and map cleanly.
                final_perfs.append((key[0], entry.item.bank_file.upper(), entry.item.slot_index, entry.effective_name()))
        tabs_data.append(("הסט הסופי", final_perfs))
        for sn, kinds in self._source_items.items():
            sn_perfs = [
                (sn, it.bank_file.upper(), it.slot_index, it.name)
                for it in kinds.get("perf", ())
                if it.format_name == "PerfV1.0"
            ]
            tabs_data.append((sn, sn_perfs))
        self._organ_preview.set_perf_choices(tabs_data)
        for pw in self._source_previews.values():
            pw.set_perf_choices(tabs_data)

    @staticmethod
    def _format_sounds_summary(item: BuilderItem, enabled_sts: Optional[Tuple[str, ...]] = None) -> str:
        if item.section_deps:
            parts: List[str] = []
            allowed = {"Accompany", *(enabled_sts or STS_SECTIONS)}
            for sec in ("Accompany", *STS_SECTIONS):
                if sec not in allowed:
                    continue
                sd = item.section_deps.get(sec)
                if sd and sd.sound_names:
                    parts.append(f"<b>{sec}:</b> {', '.join(sd.sound_names[:4])}")
            return "<br>".join(parts) if parts else "Factory / ROM בלבד"
        n_snd, n_dk = len(item.sound_keys), len(item.dk_keys)
        if n_snd or n_dk:
            return f"User Sounds: {n_snd} | DrumKits: {n_dk}"
        return "Factory / ROM בלבד"

    def _resolve_final_slots(
        self,
    ) -> Tuple[
        Dict[Tuple[str, str, int], Tuple[str, int]],
        Set[Tuple[str, str, int]],
    ]:
        """Return resolved (dst_bank, dst_slot) for every selected entry + set of conflicting keys."""
        resolved: Dict[Tuple[str, str, int], Tuple[str, int]] = {}
        conflicts: Set[Tuple[str, str, int]] = set()

        for kind, bank_ids, slots_per_bank, auto_reloc in (
            ("style", (), 40, False),
            ("perf", list(PERF_BANK_IDS), 40, self._chk_auto_relocate_perfs.isChecked()),
            ("pad", list(PAD_BANK_IDS), 32, self._chk_auto_relocate_pads.isChecked()),
        ):
            by_slot: Dict[Tuple[str, int], List[Tuple[str, str, int]]] = defaultdict(list)
            used: Set[Tuple[str, int]] = set()
            for key, entry in self._selections.items():
                if key[1] != kind:
                    continue
                dst = (entry.dst_bank.upper(), entry.dst_slot)
                if auto_reloc and dst in used:
                    reloc = next(
                        (
                            (bf, sl)
                            for bf in [dst[0], *(f for f in bank_ids if f != dst[0])]
                            for sl in range(slots_per_bank)
                            if (bf, sl) not in used
                        ),
                        None,
                    )
                    if reloc is not None:
                        dst = reloc
                used.add(dst)
                resolved[key] = dst
                by_slot[dst].append(key)
            if not auto_reloc:
                for keys_at_slot in by_slot.values():
                    if len(keys_at_slot) > 1:
                        conflicts.update(keys_at_slot)
        return resolved, conflicts

    def _recalculate_stats(self) -> None:
        pcm_by_hash: Dict[bytes, int] = {}
        pcm_ref_count: Dict[bytes, int] = defaultdict(int)
        sounds: Set[Tuple[str, int, int]] = set()
        dks: Set[Tuple[str, int, int]] = set()
        selected_counts = {"style": 0, "perf": 0, "pad": 0}
        perf_lookup = self._perf_lookup()

        for key, entry in self._selections.items():
            selected_counts[key[1]] += 1
            p_map, s_keys, d_keys = entry.deps(perf_lookup)
            pcm_by_hash.update(p_map)
            for h in p_map:
                pcm_ref_count[h] += 1
            sounds.update(s_keys)
            dks.update(d_keys)

        resolved_dsts, conflicts = self._resolve_final_slots()

        total_bytes = sum(pcm_by_hash.values())
        mib = total_bytes / (1024 * 1024)
        limit_mib = PA600_MAX_PCM_BYTES / (1024 * 1024)
        ratio = min(1.0, total_bytes / max(1, PA600_MAX_PCM_BYTES))
        self._ram_bar.setValue(int(ratio * 1000))
        self._ram_bar.setFormat(f"{mib:.2f} / {limit_mib:.2f} MiB")
        color = "#EF4444" if total_bytes > PA600_MAX_PCM_BYTES else ("#F59E0B" if ratio >= 0.85 else "#10B981")
        self._apply_ram_bar_style(color)

        self._stats_lbl.setText(
            f"מקצבים: {selected_counts['style']} | "
            f"\u2066Perf: {selected_counts['perf']}\u2069 | "
            f"פאדים: {selected_counts['pad']} | "
            f"\u2066Sounds: {len(sounds)}/256\u2069 | "
            f"\u2066DrumKits: {len(dks)}/128\u2069"
        )

        blocking_conflicts = len(conflicts)
        if blocking_conflicts:
            self._collision_lbl.setText(f"התנגשויות יעד: {blocking_conflicts} פריטים")
            self._collision_lbl.setStyleSheet("color: #F87171; font-size: 11px; font-weight: 700;")
        else:
            self._collision_lbl.setText("ללא התנגשויות חוסמות")
            self._collision_lbl.setStyleSheet("color: #34D399; font-size: 11px; font-weight: 700;")

        self._btn_build.setEnabled(
            sum(selected_counts.values()) > 0
            and total_bytes <= PA600_MAX_PCM_BYTES
            and len(sounds) <= 256
            and len(dks) <= 128
            and blocking_conflicts == 0
            and self._worker is None
            and self._load_worker is None
        )

        self._sync_perf_choices(resolved_dsts)
        self._refresh_all_previews(pcm_ref_count, resolved_dsts)

    def _refresh_all_previews(
        self,
        pcm_ref_count: Dict[bytes, int],
        resolved_dsts: Dict[Tuple[str, str, int], Tuple[str, int]],
    ) -> None:
        mib_div = 1024 * 1024
        perf_lookup = self._perf_lookup()

        # 1. Refresh Target ("הסט הסופי") preview
        self._target_entry_keys = []
        target_slots: Dict[str, KindSlotsMap] = {"style": defaultdict(list), "perf": defaultdict(list), "pad": defaultdict(list)}
        for key, entry in self._selections.items():
            target_idx = len(self._target_entry_keys)
            self._target_entry_keys.append(key)
            p_map, _, _ = entry.deps(perf_lookup)
            raw_mb = sum(p_map.values()) / mib_div
            net_mb = sum(sz for h, sz in p_map.items() if pcm_ref_count.get(h, 0) == 1) / mib_div
            dst = resolved_dsts[key]
            it = entry.item
            target_slots[key[1]][dst].append(
                PreviewSlotInfo(
                    item_index=target_idx,
                    name=entry.effective_name(),
                    orig_name=it.name,
                    source_set=it.set_name,
                    source_loc=f"{it.bank_label} | {it.page_label} | {it.pos_num}",
                    pcm_hashes=p_map,
                    raw_mb=raw_mb,
                    net_mb=net_mb,
                    sounds_summary=self._format_sounds_summary(it, entry.sts_mask if it.kind == "style" else None),
                    is_selected=True,
                    dst_bank=dst[0],
                    dst_slot=dst[1],
                    sts_mask=entry.sts_mask,
                    format_name=it.format_name,
                    sts_names=dict(it.sts_names),
                    sts_overrides=dict(entry.sts_overrides),
                )
            )
        self._organ_preview.update_preview(
            {k: dict(v) for k, v in target_slots.items()},
            dict(self._target_bank_names),
            target_pcm_ref_count=pcm_ref_count,
        )

        # 2. Refresh each Source .SET tab
        for sn, src_widget in self._source_previews.items():
            src_slots: Dict[str, KindSlotsMap] = {"style": defaultdict(list), "perf": defaultdict(list), "pad": defaultdict(list)}
            for kind, items in self._source_items.get(sn, {}).items():
                for idx, it in enumerate(items):
                    key = (sn, kind, idx)
                    sel = self._selections.get(key)
                    if sel is not None:
                        p_map, _, _ = sel.deps(perf_lookup)
                        net_mb = sum(sz for h, sz in p_map.items() if pcm_ref_count.get(h, 0) == 1) / mib_div
                        mask = sel.sts_mask
                        dst_b, dst_sl = sel.dst_bank, sel.dst_slot
                        ov_map = dict(sel.sts_overrides)
                    else:
                        p_map = it.pcm_hashes
                        net_mb = sum(sz for h, sz in p_map.items() if h not in pcm_ref_count) / mib_div
                        mask = STS_SECTIONS
                        dst_b, dst_sl = None, None
                        ov_map = {}
                    src_slots[kind][(it.bank_file.upper(), it.slot_index)].append(
                        PreviewSlotInfo(
                            item_index=idx,
                            name=sel.effective_name() if sel is not None else it.name,
                            orig_name=it.name,
                            source_set=sn,
                            source_loc=f"{it.bank_label} | {it.page_label} | {it.pos_num}",
                            pcm_hashes=p_map,
                            raw_mb=sum(p_map.values()) / mib_div,
                            net_mb=net_mb,
                            sounds_summary=self._format_sounds_summary(it, mask if kind == "style" else None),
                            is_selected=sel is not None,
                            dst_bank=dst_b,
                            dst_slot=dst_sl,
                            sts_mask=mask,
                            format_name=it.format_name,
                            sts_names=dict(it.sts_names),
                            sts_overrides=ov_map,
                        )
                    )
            src_widget.update_preview(
                {k: dict(v) for k, v in src_slots.items()},
                dict(self._source_bank_names.get(sn, {})),
                target_pcm_ref_count=pcm_ref_count,
            )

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
        self._load_status_lbl.setText(f"טוען {sn}...")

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
        QMessageBox.critical(self, "שגיאה בטעינת סט", err_msg)

    def _on_add_set_clicked(self) -> None:
        start_dir = str(DEFAULT_SETS_ROOT if DEFAULT_SETS_ROOT.is_dir() else Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "בחר תיקיית .SET", start_dir)
        if chosen:
            self.start_load_sets([(Path(chosen), None)])

    def save_project_file(self, path: Path) -> None:
        save_builder_project(
            path=path,
            source_dirs=self._source_dirs,
            selections=self._selections,
            target_bank_names=self._target_bank_names,
            auto_relocate_perfs=self._chk_auto_relocate_perfs.isChecked(),
            auto_relocate_pads=self._chk_auto_relocate_pads.isChecked(),
        )
        self._project_path = path
        self._set_dirty(False)
        self._update_window_title()

    def _on_save_project_clicked(self) -> bool:
        default_path = str(self._project_path or (DEFAULT_SETS_ROOT.parent / "project.korgproj"))
        chosen, _ = QFileDialog.getSaveFileName(
            self, "שמור פרויקט עבודה", default_path, "Korg Set Project (*.korgproj *.json)"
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
            QMessageBox.critical(self, "שגיאה בשמירת פרויקט", str(exc))
            return False

    def _clear_workspace(self) -> None:
        self._selections.clear()
        self._target_bank_names.clear()
        self._source_dirs.clear()
        self._source_bank_names.clear()
        self._source_items.clear()
        for w in self._source_previews.values():
            idx = self._tabs.indexOf(w)
            if idx >= 0:
                self._tabs.removeTab(idx)
            w.deleteLater()
        self._source_previews.clear()
        self._sources_lbl.setText("סטים טעונים: אין (לחץ '+ הוסף סט (.SET)')")

    def load_project_file(self, path: Path, async_load: bool = True) -> None:
        data = load_builder_project(path)
        sources_raw: Dict[str, str] = data.get("sources", {})
        missing_dirs = [p for p in sources_raw.values() if not Path(p).is_dir()]
        if missing_dirs:
            raise FileNotFoundError("תיקיות .SET מהפרויקט לא נמצאו:\n" + "\n".join(missing_dirs))

        self._suppress_dirty = True
        try:
            self._clear_workspace()
            self._target_bank_names = {
                str(k).upper(): str(v) for k, v in (data.get("target_bank_names") or {}).items()
            }
            self._chk_auto_relocate_perfs.setChecked(bool(data.get("auto_relocate_perfs", True)))
            self._chk_auto_relocate_pads.setChecked(bool(data.get("auto_relocate_pads", True)))
        finally:
            self._suppress_dirty = False

        def _apply_selections() -> None:
            self._suppress_dirty = True
            try:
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
                    self._selections[(sn, kind, idx)] = SelectedEntry(
                        item=it,
                        dst_bank=str(rec["dst_bank"]).upper(),
                        dst_slot=int(rec["dst_slot"]),
                        sts_mask=tuple(rec.get("sts_mask", STS_SECTIONS)),
                        custom_name=rec.get("custom_name"),
                        sts_overrides=ov_parsed,
                    )
                self._project_path = path
                self._set_dirty(False)
                self._update_window_title()
            finally:
                self._suppress_dirty = False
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
        chosen, _ = QFileDialog.getOpenFileName(
            self, "טען פרויקט עבודה", str(DEFAULT_SETS_ROOT.parent), "Korg Set Project (*.korgproj *.json)"
        )
        if not chosen:
            return
        try:
            self.load_project_file(Path(chosen), async_load=True)
        except Exception as exc:
            QMessageBox.critical(self, "שגיאה בטעינת פרויקט", str(exc))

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
            sn, kind, _ = key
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
        out_path_str, _ = QFileDialog.getSaveFileName(
            self, "שמור סט בנוי בשם (.SET)", str(DEFAULT_OUT_SET), "Korg SET (*.SET)"
        )
        if not out_path_str:
            return
        out_dir = Path(out_path_str)
        if out_dir.suffix.upper() != ".SET":
            out_dir = out_dir.with_suffix(".SET")

        style_ops, style_sts_masks, perf_ops, pad_ops = self.collect_build_ops()
        style_renames, perf_renames, pad_renames = self.collect_renames()
        sts_overrides_by_perf_set = self.collect_sts_overrides()
        self._btn_build.setEnabled(False)
        self._btn_build.setText("בונה ומאמת...")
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
        )
        self._worker.finished_report.connect(self._on_build_finished)
        self._worker.start()

    def _on_build_finished(self, ok: bool, report_text: str) -> None:
        self._worker = None
        self._btn_build.setText("בנה ואמת סט")
        self._recalculate_stats()
        if ok:
            QMessageBox.information(self, "הבנייה והאימות הושלמו בהצלחה", report_text.strip())
        else:
            QMessageBox.critical(self, "שגיאה בבנייה או באימות", report_text.strip())

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._dirty:
            box = QMessageBox(self)
            box.setWindowTitle("שינויים לא שמורים")
            box.setText("בוצעו שינויים מאז השמירה האחרונה. האם לשמור את הפרויקט לפני היציאה?")
            box.setIcon(QMessageBox.Icon.Warning)
            btn_save = box.addButton("שמור וצא", QMessageBox.ButtonRole.AcceptRole)
            btn_discard = box.addButton("צא בלי לשמור", QMessageBox.ButtonRole.DestructiveRole)
            btn_cancel = box.addButton("ביטול", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_save)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel or clicked is None:
                event.ignore()
                return
            if clicked == btn_save:
                if not self._on_save_project_clicked():
                    event.ignore()
                    return
            elif clicked != btn_discard:
                event.ignore()
                return

        if self._load_worker is not None and self._load_worker.isRunning():
            self._load_worker.wait(5000)
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(5000)
        super().closeEvent(event)


def _qt_message_filter(_msg_type: object, _context: object, message: str) -> None:
    if "QEventDispatcherWin32Private::registerTimer" in message:
        return
    sys.stderr.write(f"{message}\n")


def main() -> int:
    qInstallMessageHandler(_qt_message_filter)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STUDIO_QSS)
    icon_path = Path(__file__).resolve().parent / "assets" / "app_icon.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    win = SetBuilderMvpWindow()
    win.show()
    return app.exec()
