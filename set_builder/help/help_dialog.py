"""Offline commercial-style RTL Help viewer and About dialog for Korg Pa600 Set Builder."""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Dict, List, Optional
import webbrowser

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPalette, QShortcut, QTextOption
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QStyle,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import is_rtl, ltr_token, qt_direction, tr
from ..theme import STUDIO_QSS
from ..version import get_app_version
from .catalog import find_topic, get_help_topics, render_topic_html, search_topics


class HelpDialog(QDialog):
    """Dark-themed offline Help viewer with TOC tree, live search, and history."""

    def __init__(self, parent: Optional[QWidget] = None, initial_topic: str = "welcome") -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("help.window_title", app=ltr_token("Korg Pa600 Set Builder")))
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setLayoutDirection(qt_direction())
        self.setStyleSheet(STUDIO_QSS)
        self.resize(1040, 680)

        self._history: List[str] = []
        self._history_idx = -1
        self._current_topic_id: str = "welcome"
        self._item_by_id: Dict[str, QTreeWidgetItem] = {}

        self._build_ui()
        self._populate_tree(get_help_topics())
        self.show_topic(initial_topic if find_topic(initial_topic) else "welcome")

        esc_sc = QShortcut(QKeySequence("Esc"), self)
        esc_sc.activated.connect(self.close)

    def _build_ui(self) -> None:
        st = self.style()
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self._btn_home = QPushButton(tr("help.home"))
        self._btn_home.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DirHomeIcon))
        self._btn_home.clicked.connect(lambda: self.show_topic("welcome"))

        self._btn_back = QPushButton(tr("help.back"))
        self._btn_back.setIcon(
            st.standardIcon(QStyle.StandardPixmap.SP_ArrowRight if is_rtl() else QStyle.StandardPixmap.SP_ArrowLeft)
        )
        self._btn_back.clicked.connect(self._go_back)

        self._btn_forward = QPushButton(tr("help.forward"))
        self._btn_forward.setIcon(
            st.standardIcon(QStyle.StandardPixmap.SP_ArrowLeft if is_rtl() else QStyle.StandardPixmap.SP_ArrowRight)
        )
        self._btn_forward.clicked.connect(self._go_forward)

        self._btn_open_browser = QPushButton(tr("help.open_browser"))
        self._btn_open_browser.setToolTip(tr("help.open_browser_tooltip"))
        self._btn_open_browser.clicked.connect(self._open_in_browser)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(tr("help.search_placeholder"))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMinimumWidth(220)
        self._search_edit.textChanged.connect(self._on_search_changed)

        self._result_lbl = QLabel("")
        self._result_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")

        toolbar.addWidget(self._btn_home)
        toolbar.addWidget(self._btn_back)
        toolbar.addWidget(self._btn_forward)
        toolbar.addStretch(1)
        toolbar.addWidget(self._result_lbl)
        toolbar.addWidget(self._search_edit)
        toolbar.addWidget(self._btn_open_browser)
        root.addLayout(toolbar)

        # Main splitter: TOC tree + HTML viewer
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(2)
        splitter.setStyleSheet("QSplitter::handle { background-color: #3A3F47; }")
        self._tree = QTreeWidget()
        self._tree.setHeaderLabel(tr("help.toc_header"))
        self._tree.setMinimumWidth(230)
        self._tree.setStyleSheet(
            "QTreeWidget { background-color: #1E2126; border: 1px solid #3A3F47; border-radius: 4px; }"
            "QTreeWidget::item { padding: 4px 2px; }"
            "QTreeWidget::item:selected { background-color: #006E96; color: #FFFFFF; }"
            "QHeaderView::section { background-color: #2B2F36; color: #E5E7EB; border: none; padding: 6px; font-weight: 700; }"
        )
        self._tree.itemClicked.connect(self._on_tree_item_clicked)

        self._browser = QTextBrowser()
        self._browser.setLayoutDirection(qt_direction())
        text_opt = QTextOption()
        text_opt.setTextDirection(qt_direction())
        text_opt.setAlignment(
            (Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignAbsolute
        )
        self._browser.document().setDefaultTextOption(text_opt)
        self._browser.setOpenExternalLinks(False)
        self._browser.setOpenLinks(False)
        self._browser.anchorClicked.connect(self._on_anchor_clicked)
        self._browser.setStyleSheet(
            "QTextBrowser { background-color: #23262B; border: 1px solid #3A3F47; border-radius: 4px; }"
            "QScrollBar:vertical { background: #1E2126; width: 10px; margin: 0; }"
            "QScrollBar::handle:vertical { background: #454B57; border-radius: 4px; min-height: 24px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #1E2126; }"
        )
        pal = self._browser.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor("#23262B"))
        pal.setColor(QPalette.ColorRole.Window, QColor("#23262B"))
        self._browser.setPalette(pal)
        self._browser.viewport().setPalette(pal)
        self._browser.document().setDocumentMargin(16)
        self._browser.setFrameShape(QTextBrowser.Shape.NoFrame)

        splitter.addWidget(self._tree)
        splitter.addWidget(self._browser)
        splitter.setSizes([315, 705])
        root.addWidget(splitter, stretch=1)

        # Footer close button
        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton(tr("common.close"))
        btn_close.clicked.connect(self.close)
        footer.addWidget(btn_close)
        root.addLayout(footer)

        self._update_nav_buttons()

    def _populate_tree(self, topics: List[Dict[str, object]]) -> None:
        self._tree.clear()
        self._item_by_id.clear()
        categories: Dict[str, QTreeWidgetItem] = {}

        for topic in topics:
            cat_name = str(topic["category"])
            if cat_name not in categories:
                cat_item = QTreeWidgetItem(self._tree, [cat_name])
                font = cat_item.font(0)
                font.setBold(True)
                cat_item.setFont(0, font)
                cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                categories[cat_name] = cat_item
            leaf = QTreeWidgetItem(categories[cat_name], [str(topic["title"])])
            topic_id = str(topic["id"])
            leaf.setData(0, Qt.ItemDataRole.UserRole, topic_id)
            self._item_by_id[topic_id] = leaf

        self._tree.expandAll()
        if self._current_topic_id in self._item_by_id:
            self._tree.setCurrentItem(self._item_by_id[self._current_topic_id])

    def show_topic(self, topic_id: str, push_history: bool = True) -> None:
        """Display the topic with the given id and optionally record it in history."""
        topic = find_topic(topic_id)
        if topic is None:
            return
        self._current_topic_id = topic_id
        self._browser.setHtml(render_topic_html(topic, standalone=False))
        self._browser.document().setDocumentMargin(16)
        # Re-apply default text option after setHtml resets the document options
        text_opt = QTextOption()
        text_opt.setTextDirection(qt_direction())
        text_opt.setAlignment(
            (Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignAbsolute
        )
        self._browser.document().setDefaultTextOption(text_opt)

        if push_history:
            if self._history_idx < len(self._history) - 1:
                self._history = self._history[: self._history_idx + 1]
            if not self._history or self._history[-1] != topic_id:
                self._history.append(topic_id)
                self._history_idx = len(self._history) - 1

        item = self._item_by_id.get(topic_id)
        if item is not None:
            self._tree.setCurrentItem(item)
        self._update_nav_buttons()

    def _update_nav_buttons(self) -> None:
        self._btn_back.setEnabled(self._history_idx > 0)
        self._btn_forward.setEnabled(self._history_idx < len(self._history) - 1)

    def _go_back(self) -> None:
        if self._history_idx > 0:
            self._history_idx -= 1
            self.show_topic(self._history[self._history_idx], push_history=False)

    def _go_forward(self) -> None:
        if self._history_idx < len(self._history) - 1:
            self._history_idx += 1
            self.show_topic(self._history[self._history_idx], push_history=False)

    def _on_tree_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        topic_id = item.data(0, Qt.ItemDataRole.UserRole)
        if topic_id:
            self.show_topic(str(topic_id))

    def _on_anchor_clicked(self, url: QUrl) -> None:
        if url.scheme() == "help":
            target_id = url.host() or url.path().lstrip("/")
            if target_id:
                self.show_topic(target_id)
        else:
            webbrowser.open(url.toString())

    def _on_search_changed(self, text: str) -> None:
        matches = search_topics(text)
        self._populate_tree(matches)
        if text.strip():
            self._result_lbl.setText(tr("help.search_results", count=len(matches)))
            if matches:
                self.show_topic(str(matches[0]["id"]))
        else:
            self._result_lbl.setText("")

    def _open_in_browser(self) -> None:
        topic = find_topic(self._current_topic_id)
        if topic is None:
            return
        html_text = render_topic_html(topic, standalone=True)
        out = Path(tempfile.gettempdir()) / f"korg_set_builder_help_{self._current_topic_id}.html"
        out.write_text(html_text, encoding="utf-8")
        webbrowser.open(out.as_uri())


class AboutDialog(QDialog):
    """Simple dark RTL About dialog showing the version resolved from git tag / VERSION file."""

    def __init__(self, parent: Optional[QWidget] = None, on_open_help=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("help.about_title", app=ltr_token("Korg Pa600 Set Builder")))
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setLayoutDirection(qt_direction())
        self.setStyleSheet(STUDIO_QSS)
        self.setFixedWidth(460)

        ver = get_app_version()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        title = QLabel("Korg Pa600 Set Builder")
        title.setStyleSheet("font-size: 19px; font-weight: 700; color: #FFFFFF;")
        lay.addWidget(title)

        ver_lbl = QLabel(tr("help.about_version", ver=ver))
        ver_lbl.setStyleSheet("font-size: 13px; color: #38BDF8; font-weight: 600;")
        lay.addWidget(ver_lbl)

        desc = QLabel(tr("help.about_desc"))
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #D1D5DB; font-size: 12px;")
        lay.addWidget(desc)

        note = QLabel(tr("help.about_note"))
        note.setStyleSheet("color: #F59E0B; font-size: 11px;")
        lay.addWidget(note)

        btns = QHBoxLayout()
        if on_open_help is not None:
            btn_help = QPushButton(tr("help.open_guide"))
            btn_help.clicked.connect(lambda: (self.close(), on_open_help("welcome")))
            btns.addWidget(btn_help)
        btns.addStretch()
        btn_ok = QPushButton(tr("common.close"))
        btn_ok.setObjectName("accentBtn")
        btn_ok.clicked.connect(self.close)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)
