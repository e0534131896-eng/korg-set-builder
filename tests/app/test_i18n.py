"""Tests for multi-language (i18n) support, locale parity, directionality, and English UI."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from set_builder.help import AboutDialog, HelpDialog
from set_builder.help.catalog import get_help_topics, render_topic_html, search_topics
from set_builder.i18n import (
    LOCALES_DIR,
    available_languages,
    clear_cache,
    detect_system_language,
    get_direction,
    get_language,
    is_rtl,
    ltr_token,
    qt_direction,
    set_language,
    tr,
)
from set_builder.main_window import SetBuilderMvpWindow
from set_builder.settings import AppSettings, load_app_settings, save_app_settings
from set_builder.settings_dialog import SettingsDialog
from set_builder.theme import rtl_text
from set_builder.worker import translate_progress_message

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_TR_CALL_RE = re.compile(r"""\b_?tr\(\s*["']([a-zA-Z0-9_.]+)["']""")
_HEBREW_RE = re.compile(r"[\u0590-\u05ff]")


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(autouse=True)
def _restore_hebrew_after_test():
    prev = get_language()
    yield
    set_language(prev)


def _load_raw_locale(code: str) -> dict:
    return json.loads((LOCALES_DIR / f"{code}.json").read_text(encoding="utf-8"))


def test_available_languages_discovers_he_and_en():
    langs = available_languages()
    codes = [m.code for m in langs]
    assert "he" in codes
    assert "en" in codes
    by_code = {m.code: m for m in langs}
    assert by_code["he"].direction == "rtl"
    assert by_code["en"].direction == "ltr"


def test_locale_key_and_placeholder_parity():
    he = _load_raw_locale("he")
    en = _load_raw_locale("en")
    he_keys = {k for k in he if k != "_meta"}
    en_keys = {k for k in en if k != "_meta"}

    assert he_keys == en_keys, (
        f"Missing in en: {sorted(he_keys - en_keys)} | Missing in he: {sorted(en_keys - he_keys)}"
    )
    for key in sorted(he_keys):
        ph_he = set(_PLACEHOLDER_RE.findall(he[key]))
        ph_en = set(_PLACEHOLDER_RE.findall(en[key]))
        assert ph_he == ph_en, f"Placeholder mismatch for '{key}': he={ph_he}, en={ph_en}"


def test_all_tr_calls_exist_in_locales():
    en = _load_raw_locale("en")
    he = _load_raw_locale("he")
    missing = []
    for py_file in sorted(Path("set_builder").rglob("*.py")):
        txt = py_file.read_text(encoding="utf-8")
        for m in _TR_CALL_RE.finditer(txt):
            key = m.group(1)
            if key not in en or key not in he:
                missing.append((str(py_file), key))
    assert not missing, f"Missing locale keys referenced by tr(): {missing}"


def test_english_locale_has_no_hebrew_except_language_switcher():
    en = _load_raw_locale("en")
    bad = [k for k, v in en.items() if k != "_meta" and _HEBREW_RE.search(str(v))]
    assert not bad, f"Unexpected Hebrew text in en.json keys: {bad}"


def test_direction_and_bidi_helpers():
    set_language("he")
    assert is_rtl() is True
    assert get_direction() == "rtl"
    assert qt_direction() == Qt.LayoutDirection.RightToLeft
    assert rtl_text("שלום").startswith("\u2067")
    assert ltr_token(".SET").startswith("\u2066")

    set_language("en")
    assert is_rtl() is False
    assert get_direction() == "ltr"
    assert qt_direction() == Qt.LayoutDirection.LeftToRight
    assert rtl_text("Hello") == "Hello"
    assert ltr_token(".SET") == ".SET"


def test_missing_language_falls_back_cleanly(tmp_path: Path, monkeypatch):
    # Unknown language falls back to en/he
    code = set_language("xx_ZZ")
    assert code in ("en", "he")
    assert tr("common.nonexistent_key_123") == "common.nonexistent_key_123"


def test_settings_language_roundtrip_and_autodetect(tmp_path: Path):
    cfg = tmp_path / "settings.json"
    # Fresh file uses detected system language
    loaded_fresh = load_app_settings(cfg)
    assert loaded_fresh.language == detect_system_language()

    save_app_settings(AppSettings(language="en", auto_check_updates=False), cfg)
    loaded = load_app_settings(cfg)
    assert loaded.language == "en"
    assert loaded.auto_check_updates is False

    # Legacy file without "language" field still loads cleanly via auto-detect
    cfg.write_text(json.dumps({"auto_check_updates": True}), encoding="utf-8")
    assert load_app_settings(cfg).language == detect_system_language()


def test_translate_progress_messages_english():
    set_language("en")
    assert translate_progress_message("קורא RAM.KMP...") == "Reading RAM.KMP..."
    assert translate_progress_message("קורא PCM (3/10)...") == "Reading PCM (3/10)..."
    assert translate_progress_message("קורא מקצבים (12/40)...") == "Reading styles (12/40)..."
    assert translate_progress_message("custom unknown text") == "custom unknown text"


def test_help_topics_parity_and_ltr_render():
    he_ids = [str(t["id"]) for t in get_help_topics("he")]
    en_ids = [str(t["id"]) for t in get_help_topics("en")]
    assert he_ids == en_ids

    set_language("en")
    matches = search_topics("drag", lang="en")
    assert any(t["id"] == "copy_move_dnd" for t in matches)
    welcome = get_help_topics("en")[0]
    html_en = render_topic_html(welcome, standalone=False, lang="en")
    assert 'dir="ltr"' in html_en
    assert 'lang="en"' in html_en
    assert "direction: ltr;" in html_en
    assert not _HEBREW_RE.search(html_en)


def test_english_ui_smoke(tmp_path: Path):
    _get_qapp()
    cfg = tmp_path / "settings.json"
    save_app_settings(AppSettings(language="en"), cfg)

    win = SetBuilderMvpWindow(enable_autosave=False, settings_path=cfg, enable_update_check=False)
    try:
        assert get_language() == "en"
        assert win.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert win._btn_settings.text() == "Settings"
        assert win._btn_help.text() == "Help"
        assert win._btn_build.text() == "Build & Verify Set"
        assert win._tabs.tabText(0) == "Final Set"

        sdlg = SettingsDialog(win._settings, False, False, parent=win)
        assert sdlg.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert sdlg.windowTitle() == "Settings"
        assert sdlg._cb_language.count() >= 2

        hdlg = HelpDialog(parent=win)
        assert hdlg.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert hdlg._browser.layoutDirection() == Qt.LayoutDirection.LeftToRight

        adlg = AboutDialog(parent=win)
        assert adlg.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert "About" in adlg.windowTitle()
    finally:
        win.close()
