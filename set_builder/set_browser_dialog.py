"""Unified RTL Hebrew dark-themed dialog for importing and exporting .SET folders."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import QDir, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)


from .i18n import qt_direction, tr
from .theme import ltr_token, rtl_text


def _is_set_dir(path: Path) -> bool:
    return path.is_dir() and path.name.upper().endswith(".SET")


class SetBrowserDialog(QDialog):
    """Unified RTL Hebrew folder browser for importing .SETs and exporting with inline progress."""

    export_requested = pyqtSignal(Path)

    def __init__(
        self,
        mode: str = "import",
        start_dir: Optional[Path] = None,
        default_export_name: str = "OUTPUT_PA600.SET",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mode = mode
        self._building = False
        self._build_succeeded = False
        self._selected_sets: List[Path] = []

        if start_dir is not None and start_dir.is_dir():
            self._cur_dir = start_dir.resolve()
        else:
            self._cur_dir = Path.home().resolve()

        self.setLayoutDirection(qt_direction())
        self.setModal(True)
        self.resize(780, 540)
        self.setWindowTitle(
            tr("browser.title_import") if mode == "import" else tr("browser.title_export")
        )

        self._init_ui(default_export_name)
        self._populate_shortcuts()
        self._navigate_to(self._cur_dir)

        help_topic = "projects_sets" if mode == "import" else "build_export"
        help_sc = QShortcut(QKeySequence("F1"), self)
        help_sc.activated.connect(lambda: self._open_context_help(help_topic))

    def _open_context_help(self, topic_id: str) -> None:
        from .help import HelpDialog

        HelpDialog(self, initial_topic=topic_id).exec()

    def _init_ui(self, default_export_name: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # Header / Navigation bar
        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        self._btn_up = QPushButton(tr("browser.btn_up"))
        self._btn_up.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogToParent))
        self._btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_up.clicked.connect(self._on_up_clicked)

        lbl_path = QLabel(tr("browser.path_label"))
        lbl_path.setStyleSheet("color: #9CA3AF; font-weight: 700;")

        self._path_edit = QLineEdit()
        self._path_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._path_edit.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._path_edit.returnPressed.connect(self._on_path_entered)

        self._btn_go = QPushButton(tr("browser.btn_go"))
        self._btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_go.clicked.connect(self._on_path_entered)

        nav_row.addWidget(self._btn_up)
        nav_row.addWidget(lbl_path)
        nav_row.addWidget(self._path_edit, stretch=1)
        nav_row.addWidget(self._btn_go)
        root.addLayout(nav_row)

        # Body: Shortcuts sidebar + folder list
        body = QHBoxLayout()
        body.setSpacing(10)

        side_frame = QFrame()
        side_frame.setFixedWidth(180)
        side_frame.setStyleSheet(
            "QFrame { background-color: #1E2126; border: 1px solid #3A3F47; border-radius: 6px; }"
        )
        side_lay = QVBoxLayout(side_frame)
        side_lay.setContentsMargins(8, 8, 8, 8)
        side_lay.setSpacing(6)
        side_hdr = QLabel(tr("browser.quick_access"))
        side_hdr.setStyleSheet("color: #9CA3AF; font-size: 12px; font-weight: 700; border: none;")
        side_lay.addWidget(side_hdr)

        self._shortcuts_list = QListWidget()
        self._shortcuts_list.setStyleSheet(
            """
            QListWidget {
                background-color: #1E2126;
                color: #E5E7EB;
                border: none;
                outline: none;
            }
            QListWidget::item {
                padding: 6px 8px;
                border-radius: 4px;
                color: #E5E7EB;
            }
            QListWidget::item:hover {
                background-color: #2B2F36;
            }
            QListWidget::item:selected {
                background-color: #006E96;
                color: #FFFFFF;
            }
            """
        )
        self._shortcuts_list.itemClicked.connect(self._on_shortcut_clicked)
        side_lay.addWidget(self._shortcuts_list, stretch=1)
        body.addWidget(side_frame)

        list_frame = QFrame()
        list_frame.setStyleSheet(
            "QFrame { background-color: #1E2126; border: 1px solid #3A3F47; border-radius: 6px; }"
        )
        list_lay = QVBoxLayout(list_frame)
        list_lay.setContentsMargins(8, 8, 8, 8)
        list_lay.setSpacing(6)

        hint_row = QHBoxLayout()
        self._hint_lbl = QLabel(
            rtl_text(
                tr("browser.hint_import", ext=ltr_token(".SET"), keys=ltr_token("Ctrl/Shift"))
            )
            if self._mode == "import"
            else rtl_text(tr("browser.hint_export"))
        )
        self._hint_lbl.setStyleSheet("color: #9CA3AF; font-size: 12px; border: none;")
        self._hint_lbl.setWordWrap(True)
        hint_row.addWidget(self._hint_lbl, stretch=1)

        if self._mode == "import":
            self._btn_select_all_sets = QPushButton(tr("browser.btn_select_all"))
            self._btn_select_all_sets.setCursor(Qt.CursorShape.PointingHandCursor)
            self._btn_select_all_sets.clicked.connect(self._on_select_all_sets)
            hint_row.addWidget(self._btn_select_all_sets)

        list_lay.addLayout(hint_row)

        self._dir_list = QListWidget()
        self._dir_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
            if self._mode == "import"
            else QAbstractItemView.SelectionMode.SingleSelection
        )
        self._dir_list.setStyleSheet(
            """
            QListWidget {
                background-color: #1E2126;
                color: #E5E7EB;
                border: 1px solid #2F343C;
                border-radius: 4px;
                font-size: 13px;
                outline: none;
            }
            QListWidget::item {
                padding: 7px 10px;
                border-radius: 4px;
                color: #E5E7EB;
            }
            QListWidget::item:hover {
                background-color: #2B2F36;
            }
            QListWidget::item:selected {
                background-color: #0F766E;
                color: #FFFFFF;
                font-weight: 700;
            }
            """
        )
        self._dir_list.itemDoubleClicked.connect(self._on_item_double_clicked)
        self._dir_list.itemSelectionChanged.connect(self._on_selection_changed)
        list_lay.addWidget(self._dir_list, stretch=1)
        body.addWidget(list_frame, stretch=1)
        root.addLayout(body, stretch=1)

        # Export name & inline progress area (visible in export mode)
        if self._mode == "export":
            export_card = QFrame()
            export_card.setStyleSheet(
                "QFrame { background-color: #2B2F36; border: 1px solid #3A3F47; border-radius: 6px; }"
            )
            exp_lay = QVBoxLayout(export_card)
            exp_lay.setContentsMargins(10, 10, 10, 10)
            exp_lay.setSpacing(8)

            name_row = QHBoxLayout()
            name_row.setSpacing(8)
            lbl_name = QLabel(rtl_text(tr("browser.export_name_label", ext=ltr_token(".SET"))))
            lbl_name.setStyleSheet("color: #E5E7EB; font-weight: 700; border: none;")
            self._export_name_edit = QLineEdit(default_export_name)
            self._export_name_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            self._export_name_edit.setAlignment(Qt.AlignmentFlag.AlignLeft)
            self._export_name_edit.setPlaceholderText("OUTPUT_PA600.SET")
            name_row.addWidget(lbl_name)
            name_row.addWidget(self._export_name_edit, stretch=1)
            exp_lay.addLayout(name_row)

            self._progress_lbl = QLabel("")
            self._progress_lbl.setStyleSheet("color: #9CA3AF; font-size: 12px; border: none;")
            self._progress_lbl.setVisible(False)
            exp_lay.addWidget(self._progress_lbl)

            self._progress_bar = QProgressBar()
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(0)
            self._progress_bar.setFixedHeight(22)
            self._progress_bar.setVisible(False)
            exp_lay.addWidget(self._progress_bar)

            root.addWidget(export_card)

        # Footer action buttons
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._status_lbl = QLabel("")
        self._status_lbl.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        footer.addWidget(self._status_lbl, stretch=1)

        self._btn_cancel = QPushButton(tr("common.cancel"))
        self._btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_cancel.clicked.connect(self.reject)

        self._btn_primary = QPushButton(
            tr("browser.btn_import") if self._mode == "import" else tr("browser.btn_export")
        )
        self._btn_primary.setObjectName("primaryBuildBtn")
        self._btn_primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_primary.clicked.connect(self._on_primary_clicked)

        footer.addWidget(self._btn_cancel)
        footer.addWidget(self._btn_primary)
        root.addLayout(footer)
        self._update_primary_state()

    def _populate_shortcuts(self) -> None:
        self._shortcuts_list.clear()
        folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        drive_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DriveHDIcon)

        candidates = [
            (tr("browser.place_sets"), self._cur_dir, folder_icon),
            (tr("browser.place_desktop"), Path.home() / "Desktop", folder_icon),
            (tr("browser.place_downloads"), Path.home() / "Downloads", folder_icon),
            (tr("browser.place_documents"), Path.home() / "Documents", folder_icon),
        ]
        seen: set[Path] = set()
        for label, path, icon in candidates:
            if path.is_dir():
                rp = path.resolve()
                if rp not in seen:
                    seen.add(rp)
                    it = QListWidgetItem(icon, label)
                    it.setData(Qt.ItemDataRole.UserRole, str(rp))
                    self._shortcuts_list.addItem(it)

        for drive in QDir.drives():
            dp = Path(drive.absoluteFilePath())
            it = QListWidgetItem(drive_icon, str(dp))
            it.setData(Qt.ItemDataRole.UserRole, str(dp))
            self._shortcuts_list.addItem(it)

    def _navigate_to(self, target_dir: Path) -> None:
        if not target_dir.is_dir():
            return
        self._cur_dir = target_dir.resolve()
        self._path_edit.setText(str(self._cur_dir))
        self._dir_list.clear()

        dir_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        set_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DriveHDIcon)
        try:
            subdirs = sorted(
                (p for p in self._cur_dir.iterdir() if p.is_dir()),
                key=lambda p: (not _is_set_dir(p), p.name.lower()),
            )
        except OSError:
            subdirs = []

        for sub in subdirs:
            is_set = _is_set_dir(sub)
            label = tr("browser.set_tag", name=sub.name) if is_set else sub.name
            item = QListWidgetItem(set_icon if is_set else dir_icon, label)
            item.setData(Qt.ItemDataRole.UserRole, str(sub))
            item.setData(Qt.ItemDataRole.UserRole + 1, is_set)
            if is_set:
                item.setForeground(QColor("#34D399"))
            self._dir_list.addItem(item)

        if self._mode == "import" and hasattr(self, "_btn_select_all_sets"):
            has_sets = any(_is_set_dir(p) for p in subdirs)
            self._btn_select_all_sets.setEnabled(has_sets)
        self._update_primary_state()

    def _on_up_clicked(self) -> None:
        parent = self._cur_dir.parent
        if parent != self._cur_dir:
            self._navigate_to(parent)

    def _on_path_entered(self) -> None:
        p = Path(self._path_edit.text().strip())
        if p.is_dir():
            self._navigate_to(p)
        else:
            QMessageBox.warning(self, tr("browser.bad_path_title"), tr("browser.bad_path_text"))
            self._path_edit.setText(str(self._cur_dir))

    def _on_shortcut_clicked(self, item: QListWidgetItem) -> None:
        p = Path(str(item.data(Qt.ItemDataRole.UserRole) or ""))
        if p.is_dir():
            self._navigate_to(p)

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        if self._building:
            return
        p = Path(str(item.data(Qt.ItemDataRole.UserRole) or ""))
        is_set = bool(item.data(Qt.ItemDataRole.UserRole + 1))
        if self._mode == "import" and is_set:
            self._selected_sets = [p]
            self.accept()
            return
        if self._mode == "export" and is_set:
            self._export_name_edit.setText(p.name)
            return
        if p.is_dir():
            self._navigate_to(p)

    def _on_select_all_sets(self) -> None:
        self._dir_list.clearSelection()
        for i in range(self._dir_list.count()):
            it = self._dir_list.item(i)
            if it is not None and bool(it.data(Qt.ItemDataRole.UserRole + 1)):
                it.setSelected(True)

    def _on_selection_changed(self) -> None:
        self._update_primary_state()

    def _update_primary_state(self) -> None:
        if self._building:
            return
        if self._mode == "import":
            chosen = self.selected_sets()
            if chosen:
                self._status_lbl.setText(tr("browser.status_selected", count=len(chosen)))
                self._btn_primary.setEnabled(True)
            else:
                self._status_lbl.setText(tr("browser.status_select_one"))
                self._btn_primary.setEnabled(False)
        else:
            self._status_lbl.setText(tr("browser.status_save_in", dir=self._cur_dir))
            self._btn_primary.setEnabled(True)

    def selected_sets(self) -> List[Path]:
        if self._selected_sets:
            return list(self._selected_sets)
        out: List[Path] = []
        for it in self._dir_list.selectedItems():
            p = Path(str(it.data(Qt.ItemDataRole.UserRole) or ""))
            if _is_set_dir(p):
                out.append(p)
        if not out and _is_set_dir(self._cur_dir):
            out.append(self._cur_dir)
        return out

    def export_target_path(self) -> Path:
        raw_name = self._export_name_edit.text().strip() or "OUTPUT_PA600.SET"
        if not raw_name.upper().endswith(".SET"):
            raw_name += ".SET"
        base_dir = self._cur_dir
        sel = self._dir_list.selectedItems()
        if sel:
            cand = Path(str(sel[0].data(Qt.ItemDataRole.UserRole) or ""))
            if cand.is_dir() and not _is_set_dir(cand):
                base_dir = cand
        return base_dir / raw_name

    def _on_primary_clicked(self) -> None:
        if self._mode == "import":
            chosen = self.selected_sets()
            if chosen:
                self._selected_sets = chosen
                self.accept()
            return

        if self._build_succeeded:
            self.accept()
            return

        out_dir = self.export_target_path()
        if out_dir.exists():
            res = QMessageBox.question(
                self,
                tr("browser.overwrite_title"),
                tr("browser.overwrite_text", name=out_dir.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if res != QMessageBox.StandardButton.Yes:
                return

        self._building = True
        self._btn_up.setEnabled(False)
        self._btn_go.setEnabled(False)
        self._path_edit.setEnabled(False)
        self._shortcuts_list.setEnabled(False)
        self._dir_list.setEnabled(False)
        self._export_name_edit.setEnabled(False)
        self._btn_primary.setEnabled(False)
        self._btn_primary.setText(rtl_text(tr("header.building")))
        self._btn_cancel.setEnabled(False)

        self._progress_lbl.setVisible(True)
        self._progress_lbl.setText(rtl_text(tr("browser.starting_build")))
        self._progress_bar.setVisible(True)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat(rtl_text(tr("browser.starting_build")))

        self.export_requested.emit(out_dir)

    def set_build_progress(self, cur: int, total: int, msg: str) -> None:
        if self._mode != "export":
            return
        self._progress_bar.setRange(0, max(1, total))
        self._progress_bar.setValue(cur)
        self._progress_bar.setFormat(f"%p% — {msg}")
        self._progress_lbl.setText(msg)

    def set_build_finished(self, ok: bool, report_text: str) -> None:
        if self._mode != "export":
            return
        self._building = False
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(100 if ok else 0)
        self._progress_bar.setFormat(tr("browser.done_ok") if ok else tr("browser.done_fail"))
        self._progress_lbl.setText(tr("browser.status_ok") if ok else tr("browser.status_fail"))

        if ok:
            self._build_succeeded = True
            self._btn_primary.setEnabled(True)
            self._btn_primary.setText(tr("common.close"))
            self._btn_cancel.setVisible(False)
            QMessageBox.information(self, tr("dialog.export.success_title"), report_text.strip())
            self.accept()
        else:
            self._btn_up.setEnabled(True)
            self._btn_go.setEnabled(True)
            self._path_edit.setEnabled(True)
            self._shortcuts_list.setEnabled(True)
            self._dir_list.setEnabled(True)
            self._export_name_edit.setEnabled(True)
            self._btn_primary.setEnabled(True)
            self._btn_primary.setText(tr("common.retry"))
            self._btn_cancel.setEnabled(True)
            QMessageBox.critical(self, tr("dialog.export.error_title"), report_text.strip())

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._building:
            event.ignore()
            return
        super().closeEvent(event)
