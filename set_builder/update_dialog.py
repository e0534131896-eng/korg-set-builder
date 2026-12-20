"""RTL Update dialog supporting installed Setup auto-update, Portable download, and Git release link."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Callable, Optional

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .i18n import qt_direction, tr
from .theme import STUDIO_QSS, ltr_token, rtl_text
from .updater import (
    ReleaseAsset,
    ReleaseInfo,
    UpdateDownloadWorker,
    dist_channel_label,
    pick_release_asset,
)


def _format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _reveal_in_explorer(path: Path) -> None:
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def _launch_installer(installer_path: Path) -> None:
    args = [str(installer_path), "/SILENT", "/CLOSEAPPLICATIONS"]
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    subprocess.Popen(args, close_fds=True, **kwargs)


class UpdateDialog(QDialog):
    """Shows release notes and handles download/install according to dist_channel."""

    def __init__(
        self,
        release: ReleaseInfo,
        current_version: str,
        dist_channel: str,
        confirm_before_exit: Optional[Callable[[], bool]] = None,
        on_request_quit: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._release = release
        self._current_version = current_version
        self._dist_channel = dist_channel
        self._asset: Optional[ReleaseAsset] = pick_release_asset(release.assets, dist_channel)
        self._confirm_before_exit = confirm_before_exit
        self._on_request_quit = on_request_quit
        self._download_worker: Optional[UpdateDownloadWorker] = None
        self._downloaded_path: Optional[Path] = None

        self.setWindowTitle(tr("update.title"))
        self.setLayoutDirection(qt_direction())
        self.setMinimumSize(500, 360)
        self.setStyleSheet(STUDIO_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(10)

        title = QLabel(rtl_text(tr("update.new_version", ver=ltr_token(f"v{release.version}"))))
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #10B981;")
        root.addWidget(title)

        meta = QLabel(
            rtl_text(
                tr("update.meta", ver=ltr_token(current_version), channel=dist_channel_label(dist_channel))
            )
        )
        meta.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        root.addWidget(meta)

        if self._asset is not None and self._asset.size > 0:
            asset_lbl = QLabel(
                rtl_text(
                    tr("update.asset", name=ltr_token(self._asset.name), size=_format_mb(self._asset.size))
                )
            )
            asset_lbl.setStyleSheet("color: #D1D5DB; font-size: 12px;")
            root.addWidget(asset_lbl)

        notes_lbl = QLabel(tr("update.notes_label"))
        notes_lbl.setStyleSheet("font-weight: 600;")
        root.addWidget(notes_lbl)

        self._notes = QTextBrowser()
        self._notes.setReadOnly(True)
        self._notes.setOpenExternalLinks(True)
        self._notes.setPlainText(release.body or tr("update.no_notes"))
        root.addWidget(self._notes, stretch=1)

        self._status_lbl = QLabel("")
        self._status_lbl.setStyleSheet("color: #D1D5DB; font-size: 12px;")
        self._status_lbl.setVisible(False)
        root.addWidget(self._status_lbl)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setVisible(False)
        root.addWidget(self._progress)

        btn_row = QHBoxLayout()
        self._btn_open_page = QPushButton(tr("update.btn_open_page"))
        self._btn_open_page.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(self._release.html_url))
        )
        btn_row.addWidget(self._btn_open_page)
        btn_row.addStretch(1)

        self._btn_reveal = QPushButton(tr("update.btn_reveal"))
        self._btn_reveal.setVisible(False)
        self._btn_reveal.clicked.connect(self._on_reveal_clicked)
        btn_row.addWidget(self._btn_reveal)

        self._btn_cancel = QPushButton(tr("common.close"))
        self._btn_cancel.clicked.connect(self._on_cancel_clicked)
        btn_row.addWidget(self._btn_cancel)

        self._btn_primary = QPushButton(self._primary_button_text())
        self._btn_primary.setObjectName("primaryBuildBtn")
        self._btn_primary.setDefault(True)
        self._btn_primary.clicked.connect(self._on_primary_clicked)
        btn_row.addWidget(self._btn_primary)
        root.addLayout(btn_row)

    def _primary_button_text(self) -> str:
        if self._dist_channel == "installed" and self._asset is not None:
            return tr("update.btn_install_restart")
        if self._dist_channel in ("portable-sfx", "portable") and self._asset is not None:
            return tr("update.btn_download")
        return tr("update.btn_open_browser")

    def _on_primary_clicked(self) -> None:
        if self._downloaded_path is not None:
            if self._dist_channel == "portable-sfx":
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._downloaded_path)))
            else:
                _reveal_in_explorer(self._downloaded_path)
            self.accept()
            return

        if self._asset is None or self._dist_channel == "git":
            QDesktopServices.openUrl(QUrl(self._release.html_url))
            self.accept()
            return

        if self._dist_channel == "installed":
            if self._confirm_before_exit is not None and not self._confirm_before_exit():
                return
            dest = Path(tempfile.gettempdir()) / f"KorgSetBuilder-Setup-{self._release.version}.exe"
            self._start_download(dest)
            return

        # portable / portable-sfx: save to Downloads or user-selected path
        default_dir = Path.home() / "Downloads"
        if not default_dir.is_dir():
            default_dir = Path.home()
        default_path = str(default_dir / self._asset.name)
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            tr("update.save_dialog_title"),
            default_path,
            f"Release Package (*{Path(self._asset.name).suffix});;All Files (*.*)",
        )
        if not chosen:
            return
        self._start_download(Path(chosen))

    def _start_download(self, dest_path: Path) -> None:
        assert self._asset is not None
        self._btn_primary.setEnabled(False)
        self._btn_open_page.setEnabled(False)
        self._btn_cancel.setText(tr("update.btn_cancel_download"))
        self._status_lbl.setVisible(True)
        self._status_lbl.setText(rtl_text(tr("update.downloading_file", name=ltr_token(self._asset.name))))
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)  # indeterminate until Content-Length arrives

        worker = UpdateDownloadWorker(self._asset.download_url, dest_path, parent=self)
        worker.progress.connect(self._on_download_progress)
        worker.finished_ok.connect(self._on_download_finished)
        worker.failed.connect(self._on_download_failed)
        worker.cancelled.connect(self._on_download_cancelled)
        self._download_worker = worker
        worker.start()

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            if self._progress.maximum() == 0:
                self._progress.setRange(0, 100)
            pct = min(100, int((downloaded / total) * 100))
            self._progress.setValue(pct)
            prog = f"{_format_mb(downloaded)} / {_format_mb(total)} ({pct}%)"
            self._status_lbl.setText(rtl_text(tr("update.downloading_pct", progress=ltr_token(prog))))
        else:
            self._status_lbl.setText(rtl_text(tr("update.downloading_pct", progress=ltr_token(_format_mb(downloaded)))))

    def _on_download_finished(self, saved_path_str: str) -> None:
        self._download_worker = None
        saved_path = Path(saved_path_str)
        self._downloaded_path = saved_path
        self._progress.setRange(0, 100)
        self._progress.setValue(100)
        self._btn_cancel.setText(tr("common.close"))
        self._btn_open_page.setEnabled(True)

        if self._dist_channel == "installed":
            self._status_lbl.setText(tr("update.download_done_installing"))
            try:
                _launch_installer(saved_path)
            except Exception as exc:
                QMessageBox.critical(
                    self,
                    tr("update.install_error_title"),
                    tr("update.install_error_text", path=saved_path, exc=exc),
                )
                self._btn_reveal.setVisible(True)
                return
            self.accept()
            if self._on_request_quit is not None:
                self._on_request_quit()
            return

        self._status_lbl.setText(rtl_text(tr("update.download_done_file", name=ltr_token(saved_path.name))))
        self._btn_reveal.setVisible(True)
        self._btn_primary.setEnabled(True)
        self._btn_primary.setText(
            tr("update.btn_open_file") if self._dist_channel == "portable-sfx" else tr("update.btn_reveal")
        )

    def _on_download_failed(self, error_msg: str) -> None:
        self._download_worker = None
        self._progress.setVisible(False)
        self._status_lbl.setText(error_msg)
        self._btn_cancel.setText(tr("common.close"))
        self._btn_primary.setEnabled(True)
        self._btn_open_page.setEnabled(True)
        QMessageBox.warning(self, tr("update.download_error_title"), error_msg)

    def _on_download_cancelled(self) -> None:
        self._download_worker = None
        self._progress.setVisible(False)
        self._status_lbl.setText(tr("update.download_cancelled"))
        self._btn_cancel.setText(tr("common.close"))
        self._btn_primary.setEnabled(True)
        self._btn_open_page.setEnabled(True)

    def _on_reveal_clicked(self) -> None:
        if self._downloaded_path is not None:
            _reveal_in_explorer(self._downloaded_path)

    def _on_cancel_clicked(self) -> None:
        if self._download_worker is not None and self._download_worker.isRunning():
            self._download_worker.request_cancel()
            self._btn_cancel.setEnabled(False)
            self._status_lbl.setText(tr("update.cancelling"))
            return
        self.reject()

    def closeEvent(self, event) -> None:
        if self._download_worker is not None and self._download_worker.isRunning():
            self._download_worker.request_cancel()
            self._download_worker.wait(3000)
        super().closeEvent(event)
