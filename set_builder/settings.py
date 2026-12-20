"""Persistent application settings stored under ~/.korg_set_builder/settings.json."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Optional

DEFAULT_SETTINGS_PATH = Path.home() / ".korg_set_builder" / "settings.json"


@dataclass
class AppSettings:
    auto_check_updates: bool = True
    auto_relocate_perfs: bool = False
    auto_relocate_pads: bool = False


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
    return AppSettings(
        auto_check_updates=bool(raw.get("auto_check_updates", True)),
        auto_relocate_perfs=bool(raw.get("auto_relocate_perfs", False)),
        auto_relocate_pads=bool(raw.get("auto_relocate_pads", False)),
    )


def save_app_settings(settings: AppSettings, path: Optional[Path] = None) -> None:
    target = path or DEFAULT_SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "auto_check_updates": bool(settings.auto_check_updates),
        "auto_relocate_perfs": bool(settings.auto_relocate_perfs),
        "auto_relocate_pads": bool(settings.auto_relocate_pads),
    }
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)
