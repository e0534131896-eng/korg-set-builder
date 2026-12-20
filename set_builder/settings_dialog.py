"""Dedicated RTL Settings dialog for Korg Pa600 Set Builder."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .settings import AppSettings
from .theme import STUDIO_QSS, ltr_token, rtl_text
from .updater import dist_channel_label, get_dist_channel
from .version import get_app_version


class SettingsDialog(QDialog):
    """Extensible dark RTL Settings dialog grouped by category."""

    def __init__(
        self,
        settings: AppSettings,
        active_relocate_perfs: bool,
        active_relocate_pads: bool,
        on_check_updates: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("הגדרות")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setMinimumWidth(460)
        self.setStyleSheet(STUDIO_QSS)
        self._on_check_updates = on_check_updates

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # Group 1: Collision handling & relocation
        grp_reloc = QGroupBox("שיבוץ והתנגשויות")
        reloc_lay = QVBoxLayout(grp_reloc)
        reloc_lay.setSpacing(8)
        self._chk_relocate_perfs = QCheckBox(
            rtl_text(f"שבץ {ltr_token('Performances')} מתנגשים אוטומטית במקום פנוי")
        )
        self._chk_relocate_perfs.setChecked(active_relocate_perfs)
        self._chk_relocate_pads = QCheckBox("שבץ פאדים מתנגשים אוטומטית במקום פנוי")
        self._chk_relocate_pads.setChecked(active_relocate_pads)
        reloc_hint = QLabel("שינוי כאן חל על הפרויקט הפתוח וגם נשמר כברירת מחדל לפרויקטים חדשים.")
        reloc_hint.setWordWrap(True)
        reloc_hint.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        reloc_lay.addWidget(self._chk_relocate_perfs)
        reloc_lay.addWidget(self._chk_relocate_pads)
        reloc_lay.addWidget(reloc_hint)
        root.addWidget(grp_reloc)

        # Group 2: Updates
        grp_updates = QGroupBox("עדכונים")
        upd_lay = QVBoxLayout(grp_updates)
        upd_lay.setSpacing(8)
        self._chk_auto_updates = QCheckBox("בדוק עדכונים אוטומטית בהפעלת התוכנה")
        self._chk_auto_updates.setChecked(settings.auto_check_updates)

        ver_row = QHBoxLayout()
        ver_str = get_app_version()
        channel_str = dist_channel_label(get_dist_channel())
        ver_lbl = QLabel(rtl_text(f"גרסה נוכחית: {ltr_token(ver_str)} ({channel_str})"))
        ver_lbl.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        ver_row.addWidget(ver_lbl)
        ver_row.addStretch(1)

        self._btn_check_now = QPushButton("בדוק עדכונים עכשיו...")
        self._btn_check_now.setEnabled(on_check_updates is not None)
        self._btn_check_now.clicked.connect(self._handle_check_now)
        ver_row.addWidget(self._btn_check_now)

        upd_lay.addWidget(self._chk_auto_updates)
        upd_lay.addLayout(ver_row)
        root.addWidget(grp_updates)

        root.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._btn_cancel = QPushButton("ביטול")
        self._btn_cancel.clicked.connect(self.reject)
        self._btn_save = QPushButton("שמור")
        self._btn_save.setObjectName("primaryBuildBtn")
        self._btn_save.setDefault(True)
        self._btn_save.clicked.connect(self.accept)
        btn_row.addWidget(self._btn_cancel)
        btn_row.addWidget(self._btn_save)
        root.addLayout(btn_row)

    def _handle_check_now(self) -> None:
        if self._on_check_updates is not None:
            self._on_check_updates()

    def result_settings(self) -> AppSettings:
        return AppSettings(
            auto_check_updates=self._chk_auto_updates.isChecked(),
            auto_relocate_perfs=self._chk_relocate_perfs.isChecked(),
            auto_relocate_pads=self._chk_relocate_pads.isChecked(),
        )
