"""Dedicated Settings dialog with sidebar categories for Korg Pa600 Set Builder."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .i18n import available_languages, qt_direction, tr
from .settings import AppSettings
from .theme import STUDIO_QSS, ltr_token, rtl_text
from .updater import dist_channel_label, get_dist_channel
from .version import get_app_version

_SIDEBAR_QSS = """
QListWidget#settingsSidebar {
    background: #111827;
    border: 1px solid #374151;
    border-radius: 6px;
    padding: 4px;
    outline: 0;
}
QListWidget#settingsSidebar::item {
    padding: 9px 12px;
    border-radius: 5px;
    color: #D1D5DB;
    margin: 1px 0;
}
QListWidget#settingsSidebar::item:hover {
    background: #1F2937;
    color: #F9FAFB;
}
QListWidget#settingsSidebar::item:selected {
    background: #1E3A5F;
    color: #FFFFFF;
    font-weight: 600;
}
"""


def _make_hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")
    return lbl


class SettingsDialog(QDialog):
    """Extensible dark Settings dialog with sidebar categories and stacked pages."""

    def __init__(
        self,
        settings: AppSettings,
        active_relocate_perfs: bool,
        active_relocate_pads: bool,
        on_check_updates: Optional[Callable[[], None]] = None,
        on_report_bug: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("settings.title"))
        self.setLayoutDirection(qt_direction())
        self.setMinimumSize(640, 420)
        self.setStyleSheet(STUDIO_QSS + _SIDEBAR_QSS)
        self._on_check_updates = on_check_updates
        self._on_report_bug = on_report_bug
        self._initial_language = settings.language

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(12)

        self._sidebar = QListWidget()
        self._sidebar.setObjectName("settingsSidebar")
        self._sidebar.setFixedWidth(168)
        self._sidebar.setSpacing(2)

        self._stack = QStackedWidget()

        self._add_page(tr("settings.cat_general"), self._build_general_page(settings))
        self._add_page(
            tr("settings.cat_build"),
            self._build_placement_page(active_relocate_perfs, active_relocate_pads),
        )
        self._add_page(tr("settings.cat_updates"), self._build_updates_page(settings))

        self._sidebar.currentRowChanged.connect(self._stack.setCurrentIndex)
        self._sidebar.setCurrentRow(0)

        body.addWidget(self._sidebar)
        body.addWidget(self._stack, 1)
        root.addLayout(body, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._btn_cancel = QPushButton(tr("common.cancel"))
        self._btn_cancel.clicked.connect(self.reject)
        self._btn_save = QPushButton(tr("common.save"))
        self._btn_save.setObjectName("primaryBuildBtn")
        self._btn_save.setDefault(True)
        self._btn_save.clicked.connect(self._handle_save)
        btn_row.addWidget(self._btn_cancel)
        btn_row.addWidget(self._btn_save)
        root.addLayout(btn_row)

    def _add_page(self, title: str, widget: QWidget) -> None:
        self._sidebar.addItem(title)
        self._stack.addWidget(widget)

    def _make_dir_picker(
        self,
        initial_value: str,
        placeholder: str,
        dialog_title: str,
    ) -> tuple[QHBoxLayout, QLineEdit]:
        row = QHBoxLayout()
        row.setSpacing(6)
        edit = QLineEdit(initial_value)
        edit.setPlaceholderText(placeholder)
        edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        btn_browse = QPushButton(tr("settings.browse"))
        btn_browse.clicked.connect(lambda: self._browse_dir(edit, dialog_title))
        btn_reset = QPushButton(tr("settings.reset"))
        btn_reset.clicked.connect(edit.clear)
        row.addWidget(edit, 1)
        row.addWidget(btn_browse)
        row.addWidget(btn_reset)
        return row, edit

    def _browse_dir(self, target: QLineEdit, title: str) -> None:
        current = target.text().strip()
        start = current if current and Path(current).is_dir() else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, title, start)
        if chosen:
            target.setText(chosen)

    def _build_general_page(self, settings: AppSettings) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        grp_lang = QGroupBox(tr("settings.group_language"))
        lang_lay = QVBoxLayout(grp_lang)
        lang_lay.setSpacing(6)
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel(tr("settings.language_label")))
        self._cb_language = QComboBox()
        for meta in available_languages():
            self._cb_language.addItem(f"{meta.name} ({meta.code.upper()})", meta.code)
        idx = self._cb_language.findData(settings.language)
        if idx >= 0:
            self._cb_language.setCurrentIndex(idx)
        lang_row.addWidget(self._cb_language, 1)
        lang_lay.addLayout(lang_row)
        lang_lay.addWidget(_make_hint(tr("settings.language_restart_hint")))
        lay.addWidget(grp_lang)

        grp_paths = QGroupBox(tr("settings.group_paths"))
        paths_lay = QVBoxLayout(grp_paths)
        paths_lay.setSpacing(6)
        paths_lay.addWidget(QLabel(tr("settings.default_sets_dir_label")))
        sets_row, self._edit_sets_dir = self._make_dir_picker(
            settings.default_sets_dir,
            tr("settings.dir_default_placeholder"),
            tr("settings.default_sets_dir_label"),
        )
        paths_lay.addLayout(sets_row)

        paths_lay.addWidget(QLabel(tr("settings.default_export_dir_label")))
        exp_row, self._edit_export_dir = self._make_dir_picker(
            settings.default_export_dir,
            tr("settings.dir_default_placeholder"),
            tr("settings.default_export_dir_label"),
        )
        paths_lay.addLayout(exp_row)
        paths_lay.addWidget(_make_hint(tr("settings.paths_hint")))
        lay.addWidget(grp_paths)

        grp_auto = QGroupBox(tr("settings.group_autosave"))
        auto_lay = QVBoxLayout(grp_auto)
        auto_lay.setSpacing(6)
        self._chk_autosave = QCheckBox(tr("settings.enable_autosave"))
        self._chk_autosave.setChecked(settings.enable_autosave)
        auto_lay.addWidget(self._chk_autosave)
        auto_lay.addWidget(_make_hint(tr("settings.autosave_hint")))
        lay.addWidget(grp_auto)

        lay.addStretch(1)
        return page

    def _build_placement_page(
        self,
        active_relocate_perfs: bool,
        active_relocate_pads: bool,
    ) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        grp_reloc = QGroupBox(tr("settings.group_reloc"))
        reloc_lay = QVBoxLayout(grp_reloc)
        reloc_lay.setSpacing(8)
        self._chk_relocate_perfs = QCheckBox(
            rtl_text(tr("settings.reloc_perfs", token=ltr_token("Performances")))
        )
        self._chk_relocate_perfs.setChecked(active_relocate_perfs)
        self._chk_relocate_pads = QCheckBox(tr("settings.reloc_pads"))
        self._chk_relocate_pads.setChecked(active_relocate_pads)
        reloc_lay.addWidget(self._chk_relocate_perfs)
        reloc_lay.addWidget(self._chk_relocate_pads)
        reloc_lay.addWidget(_make_hint(tr("settings.reloc_hint")))
        lay.addWidget(grp_reloc)

        lay.addStretch(1)
        return page

    def _build_updates_page(self, settings: AppSettings) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        grp_updates = QGroupBox(tr("settings.group_updates"))
        upd_lay = QVBoxLayout(grp_updates)
        upd_lay.setSpacing(8)
        self._chk_auto_updates = QCheckBox(tr("settings.auto_updates"))
        self._chk_auto_updates.setChecked(settings.auto_check_updates)

        ver_row = QHBoxLayout()
        ver_str = get_app_version()
        channel_str = dist_channel_label(get_dist_channel())
        ver_lbl = QLabel(
            rtl_text(tr("settings.current_version", ver=ltr_token(ver_str), channel=channel_str))
        )
        ver_lbl.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        ver_row.addWidget(ver_lbl)
        ver_row.addStretch(1)

        self._btn_check_now = QPushButton(tr("settings.check_now"))
        self._btn_check_now.setEnabled(self._on_check_updates is not None)
        self._btn_check_now.clicked.connect(self._handle_check_now)
        ver_row.addWidget(self._btn_check_now)

        upd_lay.addWidget(self._chk_auto_updates)
        upd_lay.addLayout(ver_row)
        lay.addWidget(grp_updates)

        grp_support = QGroupBox(tr("settings.group_support"))
        sup_lay = QVBoxLayout(grp_support)
        sup_lay.setSpacing(8)
        sup_lay.addWidget(_make_hint(tr("settings.support_hint")))
        sup_row = QHBoxLayout()
        self._btn_report_bug = QPushButton(tr("settings.report_bug"))
        self._btn_report_bug.setEnabled(self._on_report_bug is not None)
        self._btn_report_bug.clicked.connect(self._handle_report_bug)
        sup_row.addWidget(self._btn_report_bug)
        sup_row.addStretch(1)
        sup_lay.addLayout(sup_row)
        lay.addWidget(grp_support)

        lay.addStretch(1)
        return page

    def _handle_check_now(self) -> None:
        if self._on_check_updates is not None:
            self._on_check_updates()

    def _handle_report_bug(self) -> None:
        if self._on_report_bug is not None:
            self._on_report_bug()

    def _handle_save(self) -> None:
        chosen = str(self._cb_language.currentData() or self._initial_language)
        if chosen != self._initial_language:
            QMessageBox.information(
                self,
                tr("settings.restart_notice_title"),
                tr("settings.restart_notice_text"),
            )
        self.accept()

    def result_settings(self) -> AppSettings:
        return AppSettings(
            auto_check_updates=self._chk_auto_updates.isChecked(),
            auto_relocate_perfs=self._chk_relocate_perfs.isChecked(),
            auto_relocate_pads=self._chk_relocate_pads.isChecked(),
            language=str(self._cb_language.currentData() or self._initial_language),
            default_sets_dir=self._edit_sets_dir.text().strip(),
            default_export_dir=self._edit_export_dir.text().strip(),
            enable_autosave=self._chk_autosave.isChecked(),
        )
