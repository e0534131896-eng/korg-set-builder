"""Unit and Qt tests for updater helpers, dist channel detection, and Settings."""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import patch

import pytest
from PyQt6.QtWidgets import QApplication

from set_builder.main_window import SetBuilderMvpWindow
from set_builder.settings import AppSettings, load_app_settings, save_app_settings
from set_builder.settings_dialog import SettingsDialog
from set_builder.update_dialog import UpdateDialog
from set_builder.updater import (
    ReleaseAsset,
    ReleaseInfo,
    get_dist_channel,
    is_newer_version,
    parse_release_payload,
    parse_version_tuple,
    pick_release_asset,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_version_parsing_and_comparison() -> None:
    assert parse_version_tuple("v0.2.0") == (0, 2)
    assert parse_version_tuple("0.2") == (0, 2)
    assert parse_version_tuple("1.2.3") == (1, 2, 3)
    assert parse_version_tuple("dev") is None

    assert is_newer_version("0.2.0", "0.2.1") is True
    assert is_newer_version("v0.2.0", "v0.3.0") is True
    assert is_newer_version("0.2.0", "0.2") is False
    assert is_newer_version("0.3.0", "0.2.9") is False
    assert is_newer_version("dev", "1.0.0") is False
    assert is_newer_version("0.2.0", "invalid") is False


def test_get_dist_channel_marker_and_fallbacks(tmp_path: Path) -> None:
    marker = tmp_path / "DIST_CHANNEL"
    root = tmp_path / "app"
    root.mkdir()

    # Explicit marker wins
    for ch in ("installed", "portable-sfx", "portable", "git"):
        marker.write_text(ch, encoding="utf-8")
        assert get_dist_channel(channel_file=marker, repo_root=root) == ch

    # Invalid marker falls through to .git / unins000.exe / portable
    marker.write_text("unknown_value", encoding="utf-8")
    assert get_dist_channel(channel_file=marker, repo_root=root) == "portable"

    (root / ".git").mkdir()
    assert get_dist_channel(channel_file=marker, repo_root=root) == "git"
    (root / ".git").rmdir()

    (root / "unins000.exe").write_bytes(b"stub")
    assert get_dist_channel(channel_file=marker, repo_root=root) == "installed"


def test_parse_release_and_pick_asset() -> None:
    payload = {
        "tag_name": "v0.3.0",
        "html_url": "https://github.com/example/repo/releases/tag/v0.3.0",
        "body": "Bug fixes and improvements.",
        "assets": [
            {"name": "KorgSetBuilder-Setup.exe", "browser_download_url": "https://example.com/setup.exe", "size": 1024},
            {"name": "KorgSetBuilder-Portable.exe", "browser_download_url": "https://example.com/port.exe", "size": 2048},
            {"name": "KorgSetBuilder-Portable.tar.zst", "browser_download_url": "https://example.com/port.tar.zst", "size": 512},
        ],
    }
    info = parse_release_payload(payload)
    assert info.version == "0.3.0"
    assert len(info.assets) == 3

    assert pick_release_asset(info.assets, "installed").name == "KorgSetBuilder-Setup.exe"
    assert pick_release_asset(info.assets, "portable-sfx").name == "KorgSetBuilder-Portable.exe"
    assert pick_release_asset(info.assets, "portable").name == "KorgSetBuilder-Portable.tar.zst"
    assert pick_release_asset(info.assets, "git") is None


def test_settings_persistence_and_corrupt_fallback(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    # Missing file -> defaults
    assert load_app_settings(path) == AppSettings()

    # Save and reload
    custom = AppSettings(
        auto_check_updates=False,
        auto_relocate_perfs=True,
        auto_relocate_pads=True,
        default_sets_dir=r"D:\Korg\Sets",
        default_export_dir=r"D:\Korg\Out",
        enable_autosave=False,
    )
    save_app_settings(custom, path)
    assert load_app_settings(path) == custom

    # Legacy JSON missing new fields -> safe defaults
    path.write_text('{"auto_check_updates": false}', encoding="utf-8")
    legacy = load_app_settings(path)
    assert legacy.auto_check_updates is False
    assert legacy.default_sets_dir == ""
    assert legacy.default_export_dir == ""
    assert legacy.enable_autosave is True

    # Corrupt file -> safe defaults
    path.write_text("{not valid json", encoding="utf-8")
    assert load_app_settings(path) == AppSettings()


def test_settings_dialog_and_main_window_integration(qapp, tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    save_app_settings(
        AppSettings(auto_check_updates=True, auto_relocate_perfs=False, auto_relocate_pads=True),
        settings_path,
    )
    win = SetBuilderMvpWindow(
        autosave_path=tmp_path / "autosave.korgproj",
        enable_autosave=False,
        settings_path=settings_path,
        enable_update_check=False,
    )
    try:
        assert win._btn_settings.text() == "הגדרות"
        assert win._auto_relocate_perfs is False
        assert win._auto_relocate_pads is True

        bug_called: list[bool] = []
        dlg = SettingsDialog(
            settings=win._settings,
            active_relocate_perfs=win._auto_relocate_perfs,
            active_relocate_pads=win._auto_relocate_pads,
            on_report_bug=lambda: bug_called.append(True),
            parent=win,
        )
        assert dlg._sidebar.count() == 3
        dlg._sidebar.setCurrentRow(2)
        assert dlg._stack.currentIndex() == 2
        dlg._btn_report_bug.click()
        assert bug_called == [True]

        dlg._chk_auto_updates.setChecked(False)
        dlg._chk_relocate_perfs.setChecked(True)
        dlg._chk_autosave.setChecked(False)
        dlg._edit_sets_dir.setText(str(tmp_path))
        dlg._edit_export_dir.setText(str(tmp_path))
        dlg.accept()
        with patch.object(SettingsDialog, "exec", return_value=dlg.DialogCode.Accepted), patch(
            "set_builder.main_window.SettingsDialog", return_value=dlg
        ):
            win._on_open_settings()

        reloaded = load_app_settings(settings_path)
        assert reloaded.auto_check_updates is False
        assert reloaded.auto_relocate_perfs is True
        assert reloaded.auto_relocate_pads is True
        assert reloaded.enable_autosave is False
        assert reloaded.default_sets_dir == str(tmp_path)
        assert reloaded.default_export_dir == str(tmp_path)
        assert win._auto_relocate_perfs is True
    finally:
        win._dirty = False
        win.close()


def test_update_dialog_primary_button_per_channel(qapp) -> None:
    release = ReleaseInfo(
        tag_name="v0.3.0",
        version="0.3.0",
        html_url="https://github.com/example/repo/releases/tag/v0.3.0",
        body="New features",
        assets=[
            ReleaseAsset("KorgSetBuilder-Setup.exe", "https://example.com/setup.exe", 1024),
            ReleaseAsset("KorgSetBuilder-Portable.exe", "https://example.com/port.exe", 2048),
            ReleaseAsset("KorgSetBuilder-Portable.tar.zst", "https://example.com/port.tar.zst", 512),
        ],
    )
    assert UpdateDialog(release, "0.2.0", "installed")._btn_primary.text() == "עדכן והפעל מחדש"
    assert UpdateDialog(release, "0.2.0", "portable-sfx")._btn_primary.text() == "הורד גרסה חדשה"
    assert UpdateDialog(release, "0.2.0", "portable")._btn_primary.text() == "הורד גרסה חדשה"
    assert UpdateDialog(release, "0.2.0", "git")._btn_primary.text() == "פתח דף הורדה בדפדפן"
