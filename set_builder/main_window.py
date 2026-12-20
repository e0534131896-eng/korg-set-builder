"""Main PyQt6 window for the Korg Pa600 Set Builder MVP (per-SET Pa600 tabs + Final Set tab)."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Callable, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import Qt, QTimer, qInstallMessageHandler
from PyQt6.QtGui import QAction, QCloseEvent, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStyle,
    QTabBar,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from korg_pa.bank_names import read_favorite_bank_names

from .bug_report import install_crash_handler, log_message, setup_file_logging
from .bug_report_dialog import BugReportDialog
from .clipboard_ops import ClipboardPayload, SelectionKey, clone_selected_entry
from .help import AboutDialog, HelpDialog
from .i18n import qt_direction, set_language, tr
from .models import (
    DEFAULT_OUT_SET,
    BuilderItem,
    SelectedEntry,
    load_set_items,
)
from .organ_preview import OrganPreviewWidget
from .project_io import save_builder_project
from .set_browser_dialog import SetBrowserDialog
from .settings import AppSettings, DEFAULT_SETTINGS_PATH, load_app_settings, save_app_settings
from .settings_dialog import SettingsDialog
from .theme import STUDIO_QSS, loading_bar_qss, ltr_token, ram_bar_qss, rtl_text
from .update_dialog import UpdateDialog
from .updater import ReleaseInfo, UpdateCheckWorker
from .window_build import WindowBuildMixin
from .window_editing import WindowEditingMixin
from .window_stats import WindowStatsMixin
from .worker import BuildWorker, LoadSetWorker


class SetBuilderMvpWindow(WindowEditingMixin, WindowStatsMixin, WindowBuildMixin, QMainWindow):
    DEFAULT_AUTOSAVE_PATH = Path.home() / ".korg_set_builder" / "autosave_recovery.korgproj"
    _UNDO_LIMIT = 50

    def __init__(
        self,
        autosave_path: Optional[Path] = None,
        enable_autosave: bool = True,
        settings_path: Optional[Path] = None,
        enable_update_check: bool = True,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Korg Pa600 Set Builder — MVP")
        icon_path = Path(__file__).resolve().parent / "assets" / "app_icon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self._settings_path = settings_path or DEFAULT_SETTINGS_PATH
        self._settings: AppSettings = load_app_settings(self._settings_path)
        set_language(self._settings.language)
        self.setLayoutDirection(qt_direction())
        self.resize(1280, 780)

        self._source_dirs: Dict[str, Path] = {}
        self._source_bank_names: Dict[str, Dict[str, str]] = {}
        self._source_items: Dict[str, Dict[str, List[BuilderItem]]] = {}
        self._source_previews: Dict[str, OrganPreviewWidget] = {}
        self._hidden_source_sets: Set[str] = set()
        self._selections: Dict[SelectionKey, SelectedEntry] = {}
        self._source_sts_prefs: Dict[Tuple[str, str, int], Tuple[str, ...]] = {}
        self._target_bank_names: Dict[str, str] = {}
        self._target_entry_keys: List[SelectionKey] = []
        self._clipboard: Optional[ClipboardPayload] = None

        self._worker: Optional[BuildWorker] = None
        self._export_dialog: Optional[SetBrowserDialog] = None
        self._load_worker: Optional[LoadSetWorker] = None
        self._pending_load_queue: List[Tuple[Path, str]] = []
        self._post_load_callback: Optional[Callable[[], None]] = None
        self._dirty = False
        self._suppress_dirty = False
        self._project_path: Optional[Path] = None
        self._undo_stack: List[Tuple[Dict[SelectionKey, SelectedEntry], Dict[str, str], Dict[Tuple[str, str, int], Tuple[str, ...]]]] = []
        self._redo_stack: List[Tuple[Dict[SelectionKey, SelectedEntry], Dict[str, str], Dict[Tuple[str, str, int], Tuple[str, ...]]]] = []
        self._undo_in_progress = False
        self._current_snapshot = self._capture_undo_snapshot()
        self._autosave_allowed = enable_autosave
        self._enable_autosave = enable_autosave and self._settings.enable_autosave
        self._autosave_path = autosave_path or self.DEFAULT_AUTOSAVE_PATH
        self._auto_relocate_perfs = self._settings.auto_relocate_perfs
        self._auto_relocate_pads = self._settings.auto_relocate_pads
        self._enable_update_check = enable_update_check
        self._update_worker: Optional[UpdateCheckWorker] = None
        self._update_check_silent = True
        self._update_check_timer = QTimer(self)
        self._update_check_timer.setSingleShot(True)
        self._update_check_timer.setInterval(1500)
        self._update_check_timer.timeout.connect(lambda: self.check_for_updates(silent=True))
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(1200)
        self._autosave_timer.timeout.connect(self._write_autosave)

        self._init_ui()
        self._update_window_title()
        self._recalculate_stats()
        if self._enable_autosave and self._autosave_path.is_file():
            QTimer.singleShot(0, self._check_autosave_recovery)
        if self._enable_update_check and self._settings.auto_check_updates:
            self._update_check_timer.start()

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
        if dirty and self._enable_autosave:
            self._autosave_timer.start()

    def _capture_undo_snapshot(
        self,
    ) -> Tuple[Dict[SelectionKey, SelectedEntry], Dict[str, str], Dict[Tuple[str, str, int], Tuple[str, ...]]]:
        return (
            {k: clone_selected_entry(v, v.dst_bank, v.dst_slot) for k, v in self._selections.items()},
            dict(self._target_bank_names),
            {k: tuple(v) for k, v in self._source_sts_prefs.items()},
        )

    def _reset_undo_history(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._current_snapshot = self._capture_undo_snapshot()

    def _record_undo_step(self) -> None:
        if self._undo_in_progress or self._suppress_dirty:
            return
        new_snap = self._capture_undo_snapshot()
        if new_snap == self._current_snapshot:
            return
        self._undo_stack.append(self._current_snapshot)
        if len(self._undo_stack) > self._UNDO_LIMIT:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._current_snapshot = new_snap

    def _apply_undo_snapshot(
        self,
        snapshot: Tuple[Dict[SelectionKey, SelectedEntry], Dict[str, str], Dict[Tuple[str, str, int], Tuple[str, ...]]],
    ) -> None:
        sels, bank_names, sts_prefs = snapshot
        self._undo_in_progress = True
        try:
            self._selections = {k: clone_selected_entry(v, v.dst_bank, v.dst_slot) for k, v in sels.items()}
            self._target_bank_names = dict(bank_names)
            self._source_sts_prefs = {k: tuple(v) for k, v in sts_prefs.items()}
            self._current_snapshot = self._capture_undo_snapshot()
            self._set_dirty(True)
            self._recalculate_stats()
        finally:
            self._undo_in_progress = False

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._current_snapshot)
        self._apply_undo_snapshot(self._undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._current_snapshot)
        self._apply_undo_snapshot(self._redo_stack.pop())
        return True

    def _on_shortcut_undo(self) -> None:
        if self._is_text_input_focused():
            fw = QApplication.focusWidget()
            if isinstance(fw, QLineEdit):
                fw.undo()
            return
        if self.undo():
            self.statusBar().showMessage(tr("status.undo"), 2000)

    def _on_shortcut_redo(self) -> None:
        if self._is_text_input_focused():
            fw = QApplication.focusWidget()
            if isinstance(fw, QLineEdit):
                fw.redo()
            return
        if self.redo():
            self.statusBar().showMessage(tr("status.redo"), 2000)

    def _write_autosave(self) -> None:
        if not self._enable_autosave or not self._dirty:
            return
        try:
            self._autosave_path.parent.mkdir(parents=True, exist_ok=True)
            save_builder_project(
                path=self._autosave_path,
                source_dirs=self._source_dirs,
                selections=self._selections,
                target_bank_names=self._target_bank_names,
                auto_relocate_perfs=self._auto_relocate_perfs,
                auto_relocate_pads=self._auto_relocate_pads,
                source_sts_prefs=self._source_sts_prefs,
            )
        except OSError:
            pass

    def _clear_autosave(self) -> None:
        self._autosave_timer.stop()
        try:
            if self._autosave_path.is_file():
                self._autosave_path.unlink()
        except OSError:
            pass

    def _check_autosave_recovery(self) -> None:
        if not self._autosave_path.is_file():
            return
        box = QMessageBox(self)
        box.setWindowTitle(tr("dialog.recovery.title"))
        box.setText(tr("dialog.recovery.text"))
        box.setIcon(QMessageBox.Icon.Question)
        btn_restore = box.addButton(tr("dialog.recovery.restore"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(tr("dialog.recovery.discard"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(btn_restore)
        box.exec()
        if box.clickedButton() == btn_restore:
            try:
                self.load_project_file(self._autosave_path, async_load=True, is_recovery=True)
            except Exception as exc:
                QMessageBox.critical(
                    self,
                    tr("dialog.recovery.error_title"),
                    tr("dialog.recovery.error_text", exc=exc),
                )
                self._clear_autosave()
        else:
            self._clear_autosave()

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

        self._btn_add_set = QPushButton(rtl_text(tr("header.add_set", ext=ltr_token(".SET"))))
        self._btn_add_set.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self._btn_add_set.setToolTip(tr("header.add_set_tooltip"))
        self._btn_add_set.clicked.connect(self._on_add_set_clicked)

        self._btn_save_proj = QPushButton(tr("header.save_project"))
        self._btn_save_proj.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self._btn_save_proj.setToolTip(tr("header.save_project_tooltip"))
        self._btn_save_proj.clicked.connect(self._on_save_project_clicked)

        self._btn_load_proj = QPushButton(tr("header.load_project"))
        self._btn_load_proj.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self._btn_load_proj.setToolTip(tr("header.load_project_tooltip"))
        self._btn_load_proj.clicked.connect(self._on_load_project_clicked)

        self._btn_settings = QPushButton(tr("header.settings"))
        self._btn_settings.setToolTip(tr("header.settings_tooltip"))
        self._btn_settings.clicked.connect(self._on_open_settings)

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
        self._collision_btn = QToolButton()
        self._collision_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._collision_btn.setAutoRaise(True)
        self._collision_btn.setStyleSheet("font-size: 11px; font-weight: 700; border: none; padding: 0 4px;")
        meta_row.addWidget(self._stats_lbl)
        meta_row.addStretch()
        meta_row.addWidget(self._collision_btn)

        center_lay.addWidget(self._ram_bar)
        center_lay.addLayout(meta_row)

        self._btn_build = QPushButton(tr("header.build_set"))
        self._btn_build.setObjectName("primaryBuildBtn")
        self._btn_build.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton))
        self._btn_build.setToolTip(tr("header.build_set_tooltip"))
        self._btn_build.clicked.connect(self._on_build_clicked)

        self._btn_help = QToolButton()
        self._btn_help.setText(tr("header.help"))
        self._btn_help.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion))
        self._btn_help.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._btn_help.setToolTip(tr("header.help_tooltip"))
        self._btn_help.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        help_menu = QMenu(self._btn_help)
        act_guide = QAction(rtl_text(tr("menu.user_guide")), self)
        act_guide.triggered.connect(lambda: self._on_open_help("welcome"))
        act_shortcuts = QAction(tr("menu.shortcuts"), self)
        act_shortcuts.triggered.connect(lambda: self._on_open_help("shortcuts"))
        act_faq = QAction(tr("menu.faq"), self)
        act_faq.triggered.connect(lambda: self._on_open_help("faq_troubleshooting"))
        act_check_updates = QAction(tr("menu.check_updates"), self)
        act_check_updates.triggered.connect(lambda: self.check_for_updates(silent=False))
        act_report_bug = QAction(rtl_text(tr("menu.report_bug")), self)
        act_report_bug.triggered.connect(lambda: self._on_report_bug())
        act_about = QAction(rtl_text(tr("menu.about")), self)
        act_about.triggered.connect(self._on_open_about)
        help_menu.addAction(act_guide)
        help_menu.addAction(act_shortcuts)
        help_menu.addAction(act_faq)
        help_menu.addSeparator()
        help_menu.addAction(act_check_updates)
        help_menu.addAction(act_report_bug)
        help_menu.addAction(act_about)
        self._btn_help.setMenu(help_menu)

        header_lay.addWidget(self._btn_add_set)
        header_lay.addWidget(self._btn_save_proj)
        header_lay.addWidget(self._btn_load_proj)
        header_lay.addWidget(self._btn_settings)
        header_lay.addStretch(1)
        header_lay.addWidget(center_meter, stretch=2)
        header_lay.addStretch(1)
        header_lay.addWidget(self._btn_help)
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
        self._load_status_lbl = QLabel(rtl_text(tr("header.loading")))
        self._load_status_lbl.setStyleSheet("color: #10B981; font-weight: bold;")
        self._load_progress = QProgressBar()
        self._load_progress.setRange(0, 100)
        self._load_progress.setMinimumHeight(18)
        self._load_progress.setStyleSheet(loading_bar_qss())
        load_layout.addWidget(self._load_status_lbl)
        load_layout.addWidget(self._load_progress, stretch=1)
        self._loading_strip.setVisible(False)
        ws_lay.addWidget(self._loading_strip)

        self._build_progress = QProgressBar()
        self._build_progress.setRange(0, 100)
        self._build_progress.setMinimumHeight(18)
        self._build_progress.setStyleSheet(loading_bar_qss())
        self._build_progress.setVisible(False)
        ws_lay.addWidget(self._build_progress)

        self._tabs = QTabWidget()
        self._tabs.setTabsClosable(True)
        self._tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        tb = self._tabs.tabBar()
        tb.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tb.customContextMenuRequested.connect(self._on_tab_context_menu)

        search_corner = QWidget()
        search_lay = QHBoxLayout(search_corner)
        search_lay.setContentsMargins(6, 2, 6, 4)
        search_lay.setSpacing(6)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(rtl_text(tr("search.placeholder")))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMinimumWidth(210)
        self._search_edit.setMaximumWidth(270)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self._on_search_triggered)
        self._search_edit.textChanged.connect(self._on_search_text_changed)
        self._search_edit.returnPressed.connect(self._on_search_triggered)
        self._search_btn = QPushButton(tr("search.button"))
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._search_btn.setToolTip(tr("search.tooltip"))
        self._search_btn.clicked.connect(self._on_search_triggered)
        self._search_scope_combo = QComboBox()
        self._search_scope_combo.addItem(tr("search.scope_all"), True)
        self._search_scope_combo.addItem(tr("search.scope_current"), False)
        self._search_scope_combo.setToolTip(tr("search.scope_tooltip"))
        search_lay.addWidget(self._search_edit)
        search_lay.addWidget(self._search_btn)
        search_lay.addWidget(self._search_scope_combo)
        self._tabs.setCornerWidget(search_corner, Qt.Corner.TopRightCorner)

        search_sc = QShortcut(QKeySequence("Ctrl+F"), self)
        search_sc.activated.connect(lambda: (self._search_edit.setFocus(), self._search_edit.selectAll()))
        copy_sc = QShortcut(QKeySequence("Ctrl+C"), self)
        copy_sc.activated.connect(self._on_shortcut_copy)
        cut_sc = QShortcut(QKeySequence("Ctrl+X"), self)
        cut_sc.activated.connect(self._on_shortcut_cut)
        paste_sc = QShortcut(QKeySequence("Ctrl+V"), self)
        paste_sc.activated.connect(self._on_shortcut_paste)
        undo_sc = QShortcut(QKeySequence.StandardKey.Undo, self)
        undo_sc.activated.connect(self._on_shortcut_undo)
        redo_sc = QShortcut(QKeySequence("Ctrl+Y"), self)
        redo_sc.activated.connect(self._on_shortcut_redo)
        redo_alt_sc = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        redo_alt_sc.activated.connect(self._on_shortcut_redo)
        help_sc = QShortcut(QKeySequence("F1"), self)
        help_sc.activated.connect(lambda: self._on_open_help("welcome"))
        self._organ_preview = OrganPreviewWidget(mode="target")
        self._organ_preview.item_renamed.connect(self._on_target_item_renamed)
        self._organ_preview.item_removed.connect(self._on_target_item_removed)
        self._organ_preview.bank_removed.connect(self._on_target_bank_removed)
        self._organ_preview.target_page_removed.connect(self._on_target_page_removed)
        self._organ_preview.target_slots_swapped.connect(self._on_target_slots_swapped)
        self._organ_preview.target_drag_dropped.connect(self._on_target_drag_dropped)
        self._organ_preview.target_item_moved.connect(self._on_target_item_moved)
        self._organ_preview.target_pad_volume_changed.connect(self._on_target_pad_volume_changed)
        self._organ_preview.target_tempo_changed.connect(self._on_target_tempo_changed)
        self._organ_preview.target_tempo_reset.connect(self._on_target_tempo_reset)
        self._organ_preview.target_batch_tempo_applied.connect(self._on_target_batch_tempo_applied)
        self._organ_preview.bank_name_changed.connect(self._on_target_bank_name_changed)
        self._organ_preview.target_item_sts_changed.connect(self._on_target_item_sts_changed)
        self._organ_preview.target_item_sts_override_changed.connect(self._on_target_item_sts_override_changed)
        self._organ_preview.target_batch_sts_mask_applied.connect(self._on_target_batch_sts_mask_applied)
        self._organ_preview.target_batch_sts_override_applied.connect(self._on_target_batch_sts_override_applied)
        self._tabs.addTab(
            self._organ_preview,
            self.style().standardIcon(QStyle.StandardPixmap.SP_DriveHDIcon),
            tr("common.final_set"),
        )
        # Never allow closing Tab 0 ("הסט הסופי")
        self._tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)
        self._tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.LeftSide, None)

        ws_lay.addWidget(self._tabs, stretch=1)
        main_layout.addWidget(workspace, stretch=1)

        footer = QFrame()
        footer.setObjectName("studioFooter")
        footer_lay = QHBoxLayout(footer)
        footer_lay.setContentsMargins(14, 5, 14, 5)
        self._sources_lbl = QLabel(rtl_text(tr("status.sources_empty", ext=ltr_token(".SET"))))
        self._sources_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        footer_lay.addWidget(self._sources_lbl)
        footer_lay.addStretch()
        main_layout.addWidget(footer)

    def _on_open_help(self, topic_id: str = "welcome") -> None:
        dlg = getattr(self, "_help_dialog", None)
        if dlg is None:
            dlg = HelpDialog(self, initial_topic=topic_id)
            self._help_dialog = dlg
        else:
            dlg.show_topic(topic_id)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_open_about(self) -> None:
        AboutDialog(self, on_open_help=self._on_open_help).exec()

    def _on_report_bug(self, crash_traceback: str = "") -> None:
        BugReportDialog(self, crash_traceback=crash_traceback).exec()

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
        src_widget.source_bank_sts_action.connect(
            lambda kind, sb, db, bmask, add, s=sn: self._on_source_bank_action(s, kind, sb, db, add, bmask)
        )
        src_widget.source_page_sts_action.connect(
            lambda kind, sb, sp, db, dp, bmask, add, s=sn: self._on_source_page_action(
                s, kind, sb, sp, db, dp, add, bmask
            )
        )
        src_widget.source_multi_action.connect(
            lambda kind, idxs, db, dp, mode="fill_free", s=sn: self._on_source_multi_action(
                s, kind, idxs, db, dp, mode
            )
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
        self._hidden_source_sets.discard(sn)
        self._sync_perf_choices()
        tab_idx = self._tabs.addTab(
            src_widget,
            self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon),
            sn,
        )
        close_btn = QToolButton()
        close_btn.setObjectName("tabCloseBtn")
        close_btn.setText("×")
        close_btn.setToolTip(tr("status.remove_set_tooltip", sn=sn))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(lambda _=False, w=src_widget: self._on_tab_close_requested(self._tabs.indexOf(w)))
        self._tabs.tabBar().setTabButton(tab_idx, QTabBar.ButtonPosition.RightSide, close_btn)
        self._tabs.tabBar().setTabButton(tab_idx, QTabBar.ButtonPosition.LeftSide, None)
        self._tabs.setCurrentIndex(tab_idx)

        self._update_sources_label()
        self._set_dirty(True)
        self._recalculate_stats()

    def _on_open_settings(self) -> None:
        dlg = SettingsDialog(
            settings=self._settings,
            active_relocate_perfs=self._auto_relocate_perfs,
            active_relocate_pads=self._auto_relocate_pads,
            on_check_updates=lambda: self.check_for_updates(silent=False),
            on_report_bug=lambda: self._on_report_bug(),
            parent=self,
        )
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        new_settings = dlg.result_settings()
        reloc_changed = (
            new_settings.auto_relocate_perfs != self._auto_relocate_perfs
            or new_settings.auto_relocate_pads != self._auto_relocate_pads
        )
        self._settings = new_settings
        self._enable_autosave = self._autosave_allowed and self._settings.enable_autosave
        if not self._enable_autosave:
            self._autosave_timer.stop()
        try:
            save_app_settings(self._settings, self._settings_path)
        except OSError:
            pass
        if reloc_changed:
            self._auto_relocate_perfs = new_settings.auto_relocate_perfs
            self._auto_relocate_pads = new_settings.auto_relocate_pads
            self._on_relocate_toggled()

    def check_for_updates(self, silent: bool = False) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            if not silent:
                QMessageBox.information(
                    self,
                    tr("dialog.update.already_running_title"),
                    tr("dialog.update.already_running_text"),
                )
            return
        self._update_check_silent = silent
        worker = UpdateCheckWorker(parent=self)
        worker.update_available.connect(self._on_update_available)
        worker.up_to_date.connect(self._on_update_up_to_date)
        worker.check_failed.connect(self._on_update_check_failed)
        self._update_worker = worker
        worker.start()

    def _on_update_available(self, release: ReleaseInfo, current_ver: str, dist_channel: str) -> None:
        self._update_worker = None
        dlg = UpdateDialog(
            release=release,
            current_version=current_ver,
            dist_channel=dist_channel,
            confirm_before_exit=lambda: self._confirm_save_before_exit(for_update=True),
            on_request_quit=self._quit_for_update,
            parent=self,
        )
        dlg.exec()

    def _on_update_up_to_date(self, current_ver: str, latest_ver: str) -> None:
        self._update_worker = None
        if not self._update_check_silent:
            QMessageBox.information(
                self,
                tr("dialog.update.up_to_date_title"),
                rtl_text(
                    tr("dialog.update.up_to_date_text", ver=ltr_token(current_ver))
                    if latest_ver
                    else tr("dialog.update.current_ver", ver=ltr_token(current_ver))
                ),
            )

    def _on_update_check_failed(self, error_msg: str) -> None:
        self._update_worker = None
        if not self._update_check_silent:
            QMessageBox.warning(self, tr("dialog.update.check_error_title"), error_msg)

    def _quit_for_update(self) -> None:
        self._dirty = False
        self._clear_autosave()
        QApplication.quit()

    def _confirm_save_before_exit(self, for_update: bool = False) -> bool:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.warning(
                self,
                tr("dialog.build_busy.title"),
                tr("dialog.build_busy.text"),
            )
            return False
        if not self._dirty:
            self._clear_autosave()
            return True
        box = QMessageBox(self)
        box.setWindowTitle(tr("dialog.unsaved.title"))
        box.setText(tr("dialog.unsaved.exit_text"))
        box.setIcon(QMessageBox.Icon.Warning)
        btn_save = box.addButton(
            tr("dialog.unsaved.save_continue") if for_update else tr("dialog.unsaved.save_exit"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        btn_discard = box.addButton(
            tr("dialog.unsaved.continue_no_save") if for_update else tr("dialog.unsaved.exit_no_save"),
            QMessageBox.ButtonRole.DestructiveRole,
        )
        btn_cancel = box.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_cancel or clicked is None:
            return False
        if clicked == btn_save:
            if not self._on_save_project_clicked():
                return False
            self._clear_autosave()
            return True
        if clicked == btn_discard:
            self._clear_autosave()
            return True
        return False

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._confirm_save_before_exit():
            event.ignore()
            return

        self._update_check_timer.stop()
        if self._update_worker is not None and self._update_worker.isRunning():
            self._update_worker.wait(3000)
        if self._load_worker is not None and self._load_worker.isRunning():
            self._load_worker.wait(5000)
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(5000)
        super().closeEvent(event)


def _qt_message_filter(_msg_type: object, _context: object, message: str) -> None:
    if "QEventDispatcherWin32Private::registerTimer" in message:
        return
    log_message("WARNING", f"Qt: {message}")
    sys.stderr.write(f"{message}\n")


def main() -> int:
    setup_file_logging()
    qInstallMessageHandler(_qt_message_filter)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STUDIO_QSS)
    set_language(load_app_settings().language)
    app.setLayoutDirection(qt_direction())
    icon_path = Path(__file__).resolve().parent / "assets" / "app_icon.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    win = SetBuilderMvpWindow()

    def _on_unhandled_crash(tb_text: str) -> None:
        QTimer.singleShot(0, lambda: win._on_report_bug(crash_traceback=tb_text))

    install_crash_handler(on_crash=_on_unhandled_crash)
    win.show()
    return app.exec()
