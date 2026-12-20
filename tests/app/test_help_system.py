"""Tests for the offline Hebrew Help system, About dialog, and version resolver."""

from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from set_builder.help import (
    HELP_TOPICS,
    AboutDialog,
    HelpDialog,
    find_topic,
    render_topic_html,
    search_topics,
)
from set_builder.main_window import SetBuilderMvpWindow
from set_builder.version import get_app_version


def _ensure_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_help_topics_integrity_and_links() -> None:
    ids = [str(t["id"]) for t in HELP_TOPICS]
    assert len(ids) >= 12
    assert len(ids) == len(set(ids)), "Duplicate topic IDs found"

    link_re = re.compile(r'href="help://([^"]+)"')
    for topic in HELP_TOPICS:
        assert topic["title"]
        assert topic["category"]
        html_doc = render_topic_html(topic)
        assert 'dir="rtl"' in html_doc
        for target_id in link_re.findall(str(topic["body"])):
            assert find_topic(target_id) is not None, f"Broken help link: {target_id}"


def test_help_search_matches_hebrew_and_english() -> None:
    assert len(search_topics("")) == len(HELP_TOPICS)
    assert any(t["id"] == "hardware_limits" for t in search_topics("96"))
    assert any(t["id"] == "sts_editing" for t in search_topics("STS"))
    assert any(t["id"] == "copy_move_dnd" for t in search_topics("גרירה"))
    assert search_topics("zzznomatchzzz") == []


def test_version_resolver_returns_non_empty() -> None:
    ver = get_app_version()
    assert isinstance(ver, str) and len(ver) > 0
    assert not ver.startswith("v")


def test_help_and_about_dialogs_smoke() -> None:
    app = _ensure_app()
    assert app is not None
    dlg = HelpDialog(initial_topic="welcome")
    assert dlg._current_topic_id == "welcome"
    dlg.show_topic("shortcuts")
    assert dlg._current_topic_id == "shortcuts"
    assert dlg._btn_back.isEnabled()
    dlg._go_back()
    assert dlg._current_topic_id == "welcome"
    dlg._on_search_changed("Tempo")
    assert dlg._current_topic_id == "properties_panel"
    dlg.close()

    about = AboutDialog()
    ver = get_app_version()
    lbl_texts = [about.layout().itemAt(i).widget().text() for i in range(about.layout().count()) if hasattr(about.layout().itemAt(i).widget(), "text")]
    assert any(ver in t for t in lbl_texts)
    about.close()


def test_main_window_has_help_button() -> None:
    app = _ensure_app()
    assert app is not None
    win = SetBuilderMvpWindow(enable_autosave=False)
    assert win._btn_help.text() == "עזרה"
    assert win._btn_help.menu() is not None
    actions = [a.text() for a in win._btn_help.menu().actions() if not a.isSeparator()]
    assert any("מדריך" in a for a in actions)
    assert any("אודות" in a for a in actions)
    win.close()
