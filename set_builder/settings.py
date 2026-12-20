"""Persistent application settings stored under ~/.korg_set_builder/settings.json."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Optional

from .i18n import detect_system_language

DEFAULT_SETTINGS_PATH = Path.home() / ".korg_set_builder" / "settings.json"


@dataclass
class AppSettings:
    auto_check_updates: bool = True
    auto_relocate_perfs: bool = False
    auto_relocate_pads: bool = False
    language: str = field(default_factory=detect_system_language)
    default_sets_dir: str = ""
    default_export_dir: str = ""
    enable_autosave: bool = True


def _clean_dir_str(value: object) -> str:
    return str(value).strip() if isinstance(value, str) else ""


def load_app_settings(path: Optional[Path] = None) -> AppSettings:
    target = path or DEFAULT_SETTINGS_PATH
    if not target.is_file():
        return AppSettings()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return AppSettings()
    if not isinstance(raw, dict):
        return AppSettings()
    raw_lang = raw.get("language")
    lang = str(raw_lang).strip().lower() if isinstance(raw_lang, str) and raw_lang.strip() else detect_system_language()
    return AppSettings(
        auto_check_updates=bool(raw.get("auto_check_updates", True)),
        auto_relocate_perfs=bool(raw.get("auto_relocate_perfs", False)),
        auto_relocate_pads=bool(raw.get("auto_relocate_pads", False)),
        language=lang,
        default_sets_dir=_clean_dir_str(raw.get("default_sets_dir")),
        default_export_dir=_clean_dir_str(raw.get("default_export_dir")),
        enable_autosave=bool(raw.get("enable_autosave", True)),
    )


def save_app_settings(settings: AppSettings, path: Optional[Path] = None) -> None:
    target = path or DEFAULT_SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "auto_check_updates": bool(settings.auto_check_updates),
        "auto_relocate_perfs": bool(settings.auto_relocate_perfs),
        "auto_relocate_pads": bool(settings.auto_relocate_pads),
        "language": str(settings.language or detect_system_language()),
        "default_sets_dir": _clean_dir_str(settings.default_sets_dir),
        "default_export_dir": _clean_dir_str(settings.default_export_dir),
        "enable_autosave": bool(settings.enable_autosave),
    }
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)
