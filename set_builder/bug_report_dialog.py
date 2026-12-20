"""Bug report dialog with transparent preview, Google Sheets submission, copy, and file export."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .bug_report import (
    MAX_CONTACT_CHARS,
    MAX_DESCRIPTION_CHARS,
    BugReportSubmitWorker,
    build_payload,
    collect_diagnostics,
    format_report_text,
    get_bug_report_endpoint,
)
from .i18n import qt_direction, tr
from .theme import STUDIO_QSS, rtl_text


class BugReportDialog(QDialog):
    """Shows diagnostics preview and lets the user submit a bug report or export it."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        crash_traceback: str = "",
        endpoint: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self._is_crash = bool(crash_traceback.strip())
        self._endpoint = (endpoint if endpoint is not None else get_bug_report_endpoint()).strip()
        self._diagnostics = collect_diagnostics(extra_traceback=crash_traceback)
        self._worker: Optional[BugReportSubmitWorker] = None
        self._submitted = False

        title_key = "bug_report.crash_title" if self._is_crash else "bug_report.title"
        self.setWindowTitle(tr(title_key))
        self.setLayoutDirection(qt_direction())
        self.setMinimumSize(560, 520)
        self.setStyleSheet(STUDIO_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(10)

        if self._is_crash:
            banner = QLabel(rtl_text(tr("bug_report.crash_banner")))
            banner.setWordWrap(True)
            banner.setStyleSheet(
                "background: #3B1D1D; color: #FCA5A5; border: 1px solid #7F1D1D; "
                "border-radius: 6px; padding: 8px 10px; font-weight: 600;"
            )
            root.addWidget(banner)

        intro = QLabel(rtl_text(tr("bug_report.privacy_note")))
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        root.addWidget(intro)

        desc_lbl = QLabel(rtl_text(tr("bug_report.description_label")))
        desc_lbl.setStyleSheet("font-weight: 600;")
        root.addWidget(desc_lbl)

        self._desc_edit = QPlainTextEdit()
        self._desc_edit.setPlaceholderText(tr("bug_report.description_placeholder"))
        self._desc_edit.setFixedHeight(90)
        self._desc_edit.textChanged.connect(self._refresh_preview)
        root.addWidget(self._desc_edit)

        contact_lbl = QLabel(rtl_text(tr("bug_report.contact_label")))
        contact_lbl.setStyleSheet("font-weight: 600;")
        root.addWidget(contact_lbl)

        self._contact_edit = QLineEdit()
        self._contact_edit.setMaxLength(MAX_CONTACT_CHARS)
        self._contact_edit.setPlaceholderText(tr("bug_report.contact_placeholder"))
        self._contact_edit.textChanged.connect(self._refresh_preview)
        root.addWidget(self._contact_edit)

        preview_lbl = QLabel(rtl_text(tr("bug_report.preview_label")))
        preview_lbl.setStyleSheet("font-weight: 600;")
        root.addWidget(preview_lbl)

        self._preview = QPlainTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._preview.setStyleSheet(
            "font-family: Consolas, 'Courier New', monospace; font-size: 11px; "
            "background: #111827; color: #D1D5DB; border: 1px solid #374151; border-radius: 6px;"
        )
        root.addWidget(self._preview, stretch=1)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet("font-size: 12px; color: #9CA3AF;")
        root.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._btn_send = QPushButton(tr("bug_report.send"))
        self._btn_send.setStyleSheet(
            "QPushButton { background: #2563EB; color: #FFFFFF; font-weight: 600; "
            "padding: 6px 16px; border-radius: 6px; }"
            "QPushButton:hover { background: #1D4ED8; }"
            "QPushButton:disabled { background: #374151; color: #9CA3AF; }"
        )
        self._btn_send.clicked.connect(self._on_send_clicked)

        self._btn_copy = QPushButton(tr("bug_report.copy"))
        self._btn_copy.clicked.connect(self._on_copy_clicked)

        self._btn_save = QPushButton(tr("bug_report.save_file"))
        self._btn_save.clicked.connect(self._on_save_clicked)

        self._btn_close = QPushButton(tr("bug_report.close"))
        self._btn_close.clicked.connect(self.reject)

        btn_row.addWidget(self._btn_send)
        btn_row.addWidget(self._btn_copy)
        btn_row.addWidget(self._btn_save)
        btn_row.addStretch(1)
        btn_row.addWidget(self._btn_close)
        root.addLayout(btn_row)

        if not self._endpoint:
            self._btn_send.setEnabled(False)
            self._status_lbl.setText(rtl_text(tr("bug_report.endpoint_not_configured")))
            self._status_lbl.setStyleSheet("font-size: 12px; color: #FBBF24;")

        self._refresh_preview()

    def _current_payload(self) -> dict:
        desc = self._desc_edit.toPlainText()[:MAX_DESCRIPTION_CHARS]
        contact = self._contact_edit.text()[:MAX_CONTACT_CHARS]
        return build_payload(
            description=desc,
            contact=contact,
            report_type="crash" if self._is_crash else "manual",
            diagnostics=self._diagnostics,
        )

    def _refresh_preview(self) -> None:
        self._preview.setPlainText(format_report_text(self._current_payload()))

    def _set_busy(self, busy: bool) -> None:
        self._btn_send.setEnabled((not busy) and bool(self._endpoint) and (not self._submitted))
        self._btn_copy.setEnabled(not busy)
        self._btn_save.setEnabled(not busy)
        self._desc_edit.setReadOnly(busy or self._submitted)
        self._contact_edit.setReadOnly(busy or self._submitted)

    def _on_send_clicked(self) -> None:
        if not self._endpoint or self._worker is not None:
            return
        desc = self._desc_edit.toPlainText().strip()
        if (not self._is_crash) and (not desc):
            QMessageBox.information(
                self,
                tr("bug_report.title"),
                rtl_text(tr("bug_report.description_required")),
            )
            self._desc_edit.setFocus()
            return

        payload = self._current_payload()
        self._set_busy(True)
        self._status_lbl.setStyleSheet("font-size: 12px; color: #93C5FD;")
        self._status_lbl.setText(rtl_text(tr("bug_report.sending")))

        worker = BugReportSubmitWorker(payload, endpoint=self._endpoint, parent=self)
        worker.succeeded.connect(self._on_submit_ok)
        worker.failed.connect(self._on_submit_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()

    def _on_submit_ok(self) -> None:
        self._submitted = True
        self._status_lbl.setStyleSheet("font-size: 12px; color: #34D399; font-weight: 600;")
        self._status_lbl.setText(rtl_text(tr("bug_report.sent_ok")))

    def _on_submit_failed(self, reason: str) -> None:
        self._status_lbl.setStyleSheet("font-size: 12px; color: #FCA5A5;")
        self._status_lbl.setText(rtl_text(tr("bug_report.send_failed", reason=reason)))

    def _on_worker_finished(self) -> None:
        self._worker = None
        self._set_busy(False)

    def _on_copy_clicked(self) -> None:
        text = format_report_text(self._current_payload())
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self._status_lbl.setStyleSheet("font-size: 12px; color: #34D399;")
        self._status_lbl.setText(rtl_text(tr("bug_report.copied")))

    def _on_save_clicked(self) -> None:
        default_name = "korg_set_builder_bug_report.txt"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            tr("bug_report.save_dialog_title"),
            str(Path.home() / default_name),
            "Text Files (*.txt);;All Files (*)",
        )
        if not path_str:
            return
        try:
            Path(path_str).write_text(
                format_report_text(self._current_payload()),
                encoding="utf-8",
            )
        except OSError as exc:
            self._status_lbl.setStyleSheet("font-size: 12px; color: #FCA5A5;")
            self._status_lbl.setText(rtl_text(tr("bug_report.save_failed", reason=str(exc))))
            return
        self._status_lbl.setStyleSheet("font-size: 12px; color: #34D399;")
        self._status_lbl.setText(rtl_text(tr("bug_report.saved_ok")))

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(2000)
        super().closeEvent(event)
