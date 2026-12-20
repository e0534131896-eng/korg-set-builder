"""Dedicated Settings dialog for Korg Pa600 Set Builder."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import available_languages, qt_direction, tr
from .settings import AppSettings
from .theme import STUDIO_QSS, ltr_token, rtl_text
from .updater import dist_channel_label, get_dist_channel
from .version import get_app_version


class SettingsDialog(QDialog):
    """Extensible dark Settings dialog grouped by category."""

    def __init__(
        self,
        settings: AppSettings,
        active_relocate_perfs: bool,
        active_relocate_pads: bool,
        on_check_updates: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("settings.title"))
        self.setLayoutDirection(qt_direction())
        self.setMinimumWidth(460)
        self.setStyleSheet(STUDIO_QSS)
        self._on_check_updates = on_check_updates
        self._initial_language = settings.language

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # Group 0: Language
        grp_lang = QGroupBox(tr("settings.group_language"))
        lang_lay = QVBoxLayout(grp_lang)
        lang_lay.setSpacing(6)
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel(tr("settings.language_label")))
        self._cb_language = QComboBox()
        for meta in available_languages():
            label = f"{meta.name} ({meta.code.upper()})"
            self._cb_language.addItem(label, meta.code)
        idx = self._cb_language.findData(settings.language)
        if idx >= 0:
            self._cb_language.setCurrentIndex(idx)
        lang_row.addWidget(self._cb_language, 1)
        lang_lay.addLayout(lang_row)
        lang_hint = QLabel(tr("settings.language_restart_hint"))
        lang_hint.setWordWrap(True)
        lang_hint.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        lang_lay.addWidget(lang_hint)
        root.addWidget(grp_lang)

        # Group 1: Collision handling & relocation
        grp_reloc = QGroupBox(tr("settings.group_reloc"))
        reloc_lay = QVBoxLayout(grp_reloc)
        reloc_lay.setSpacing(8)
        self._chk_relocate_perfs = QCheckBox(
            rtl_text(tr("settings.reloc_perfs", token=ltr_token("Performances")))
        )
        self._chk_relocate_perfs.setChecked(active_relocate_perfs)
        self._chk_relocate_pads = QCheckBox(tr("settings.reloc_pads"))
        self._chk_relocate_pads.setChecked(active_relocate_pads)
        reloc_hint = QLabel(tr("settings.reloc_hint"))
        reloc_hint.setWordWrap(True)
        reloc_hint.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        reloc_lay.addWidget(self._chk_relocate_perfs)
        reloc_lay.addWidget(self._chk_relocate_pads)
        reloc_lay.addWidget(reloc_hint)
        root.addWidget(grp_reloc)

        # Group 2: Updates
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
        self._btn_check_now.setEnabled(on_check_updates is not None)
        self._btn_check_now.clicked.connect(self._handle_check_now)
        ver_row.addWidget(self._btn_check_now)

        upd_lay.addWidget(self._chk_auto_updates)
        upd_lay.addLayout(ver_row)
        root.addWidget(grp_updates)

        root.addStretch(1)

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

    def _handle_check_now(self) -> None:
        if self._on_check_updates is not None:
            self._on_check_updates()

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
        )
