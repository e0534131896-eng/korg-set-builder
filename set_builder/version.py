"""Application version resolution (packaged VERSION file, git tag, or fallback)."""

from __future__ import annotations

from pathlib import Path
import subprocess

_VERSION_FILE = Path(__file__).resolve().parent / "VERSION"
_REPO_ROOT = Path(__file__).resolve().parent.parent


def get_app_version() -> str:
    """Return the app version from packaged VERSION file, latest git tag, or 'dev'."""
    if _VERSION_FILE.is_file():
        text = _VERSION_FILE.read_text(encoding="utf-8-sig").strip()
        if text:
            return text.lstrip("v") if text.startswith("v") else text

    try:
        res = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        tag = res.stdout.strip()
        if res.returncode == 0 and tag:
            return tag.lstrip("v") if tag.startswith("v") else tag
    except (OSError, subprocess.SubprocessError):
        pass

    return "dev"
