"""Lightweight JSON-backed i18n manager for Korg Pa600 Set Builder.

How to add a new language (e.g. Spanish 'es' or Arabic 'ar'):
1. Copy `set_builder/locales/en.json` to `set_builder/locales/<code>.json`.
2. Update `_meta` (`code`, `name`, `direction`: "ltr" or "rtl") and translate the values.
3. (Optional) Add translated help topics under `set_builder/help/<code>/`.
The new language is auto-discovered by the Settings dialog on next launch.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import locale
from pathlib import Path
from typing import Dict, List, Optional

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
DEFAULT_FALLBACK_ORDER = ("en", "he")
_LEGACY_LANG_ALIASES = {"iw": "he", "in": "id", "ji": "yi"}


@dataclass(frozen=True)
class LanguageMeta:
    code: str
    name: str
    direction: str  # "rtl" or "ltr"


_CACHE: Dict[str, Dict[str, str]] = {}
_META_CACHE: Dict[str, LanguageMeta] = {}
_ACTIVE_LANG: str = "he"
_ACTIVE_DIR: str = "rtl"


def _load_locale_file(code: str) -> tuple[Optional[LanguageMeta], Dict[str, str]]:
    if code in _CACHE and code in _META_CACHE:
        return _META_CACHE[code], _CACHE[code]
    path = LOCALES_DIR / f"{code}.json"
    if not path.is_file():
        return None, {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None, {}
    if not isinstance(raw, dict):
        return None, {}
    meta_raw = raw.get("_meta")
    direction = "ltr"
    name = code
    if isinstance(meta_raw, dict):
        name = str(meta_raw.get("name") or code)
        raw_dir = str(meta_raw.get("direction") or "ltr").lower()
        direction = "rtl" if raw_dir == "rtl" else "ltr"
    meta = LanguageMeta(code=code, name=name, direction=direction)
    strings = {str(k): str(v) for k, v in raw.items() if k != "_meta" and isinstance(v, str)}
    _META_CACHE[code] = meta
    _CACHE[code] = strings
    return meta, strings


def available_languages() -> List[LanguageMeta]:
    """Discover all valid locale JSON files under `set_builder/locales/`."""
    found: List[LanguageMeta] = []
    if not LOCALES_DIR.is_dir():
        return found
    for path in sorted(LOCALES_DIR.glob("*.json")):
        meta, _ = _load_locale_file(path.stem)
        if meta is not None:
            found.append(meta)
    priority = {"he": 0, "en": 1}
    found.sort(key=lambda m: (priority.get(m.code, 99), m.code))
    return found


def clear_cache() -> None:
    """Clear cached locale dictionaries (primarily for tests)."""
    _CACHE.clear()
    _META_CACHE.clear()


def _normalize_lang_code(raw: str) -> str:
    code = raw.strip().lower().replace("-", "_").split("_", 1)[0]
    return _LEGACY_LANG_ALIASES.get(code, code)


def detect_system_language(default: str = "en") -> str:
    """Detect the OS UI language and return a matching available locale code."""
    available = {m.code for m in available_languages()}
    if not available:
        return default

    candidates: List[str] = []
    try:
        from PyQt6.QtCore import QLocale

        sys_loc = QLocale.system()
        if sys_loc.name():
            candidates.append(sys_loc.name())
        ui_langs = sys_loc.uiLanguages()
        if ui_langs:
            candidates.extend(ui_langs)
    except Exception:
        pass

    try:
        loc_name, _ = locale.getlocale()
        if loc_name:
            candidates.append(loc_name)
    except Exception:
        pass

    for cand in candidates:
        norm = _normalize_lang_code(str(cand))
        if norm in available:
            return norm

    if default in available:
        return default
    for fb in DEFAULT_FALLBACK_ORDER:
        if fb in available:
            return fb
    return next(iter(sorted(available)))


def set_language(code: str) -> str:
    """Set the active application language and layout direction."""
    global _ACTIVE_LANG, _ACTIVE_DIR
    norm = _normalize_lang_code(code) if code else ""
    meta, _ = _load_locale_file(norm)
    if meta is None:
        for fb in ("en", "he"):
            meta, _ = _load_locale_file(fb)
            if meta is not None:
                norm = fb
                break
    if meta is None:
        _ACTIVE_LANG = "he"
        _ACTIVE_DIR = "rtl"
        return _ACTIVE_LANG
    _ACTIVE_LANG = meta.code
    _ACTIVE_DIR = meta.direction
    return _ACTIVE_LANG


def get_language() -> str:
    """Return the active locale code (e.g. 'he', 'en')."""
    return _ACTIVE_LANG


def get_direction() -> str:
    """Return the active layout direction ('rtl' or 'ltr')."""
    return _ACTIVE_DIR


def is_rtl() -> bool:
    """Return True if the active language is right-to-left."""
    return _ACTIVE_DIR == "rtl"


def qt_direction():
    """Return the matching PyQt6 `Qt.LayoutDirection` enum value."""
    from PyQt6.QtCore import Qt

    return Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight


def tr(key: str, **kwargs: object) -> str:
    """Translate `key` using active locale with fallback to en/he and optional formatting."""
    _, active = _load_locale_file(_ACTIVE_LANG)
    text = active.get(key)
    if text is None:
        for fb in DEFAULT_FALLBACK_ORDER:
            if fb == _ACTIVE_LANG:
                continue
            _, fb_map = _load_locale_file(fb)
            text = fb_map.get(key)
            if text is not None:
                break
    if text is None:
        text = key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError):
            return text
    return text


def bidi_text(text: str) -> str:
    """Wrap text in a Unicode RLI isolate only when active language is RTL."""
    return f"\u2067{text}\u2069" if is_rtl() else text


def ltr_token(text: str) -> str:
    """Wrap an LTR token in a Unicode LRI isolate only when active language is RTL."""
    return f"\u2066{text}\u2069" if is_rtl() else text
