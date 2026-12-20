"""GitHub Releases update checker, distribution channel detection, and downloader."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from typing import Callable, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PyQt6.QtCore import QThread, pyqtSignal

from .version import get_app_version

GITHUB_REPO = "e0534131896-eng/korg-set-builder"
_DIST_CHANNEL_FILE = Path(__file__).resolve().parent / "DIST_CHANNEL"
_REPO_ROOT = Path(__file__).resolve().parent.parent
_VALID_CHANNELS = {"installed", "portable-sfx", "portable", "git"}

_CHANNEL_ASSETS: Dict[str, str] = {
    "installed": "KorgSetBuilder-Setup.exe",
    "portable-sfx": "KorgSetBuilder-Portable.exe",
    "portable": "KorgSetBuilder-Portable.tar.zst",
}

from .i18n import tr

_CHANNEL_LABELS: Dict[str, str] = {
    "installed": "update.channel.installed",
    "portable-sfx": "Portable EXE",
    "portable": "update.channel.portable",
    "git": "update.channel.git",
}

_USER_AGENT = "KorgPa600SetBuilder-Updater"
_VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+)*)")


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    download_url: str
    size: int = 0


@dataclass(frozen=True)
class ReleaseInfo:
    tag_name: str
    version: str
    html_url: str
    body: str = ""
    assets: List[ReleaseAsset] = field(default_factory=list)


def get_dist_channel(
    channel_file: Optional[Path] = None,
    repo_root: Optional[Path] = None,
) -> str:
    """Detect how the app is distributed: installed, portable-sfx, portable, or git."""
    cf = channel_file if channel_file is not None else _DIST_CHANNEL_FILE
    rr = repo_root if repo_root is not None else _REPO_ROOT

    if cf.is_file():
        try:
            text = cf.read_text(encoding="utf-8-sig").strip().lower()
            if text in _VALID_CHANNELS:
                return text
        except OSError:
            pass

    if (rr / ".git").exists():
        return "git"

    if (rr / "unins000.exe").is_file():
        return "installed"

    return "portable"


def dist_channel_label(channel: str) -> str:
    val = _CHANNEL_LABELS.get(channel, channel)
    return tr(val) if val.startswith("update.channel.") else val


def normalize_version(version: str) -> str:
    text = version.strip()
    if text.startswith(("v", "V")):
        text = text[1:]
    return text


def parse_version_tuple(version: str) -> Optional[Tuple[int, ...]]:
    m = _VERSION_RE.match(version.strip())
    if not m:
        return None
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_newer_version(current: str, latest: str) -> bool:
    """Return True if latest is strictly newer than current."""
    cur_t = parse_version_tuple(current)
    lat_t = parse_version_tuple(latest)
    if lat_t is None:
        return False
    if cur_t is None:
        return False
    return lat_t > cur_t


def pick_release_asset(assets: List[ReleaseAsset], dist_channel: str) -> Optional[ReleaseAsset]:
    """Return the matching release asset for the given distribution channel."""
    wanted = _CHANNEL_ASSETS.get(dist_channel)
    if not wanted:
        return None
    wanted_low = wanted.lower()
    for asset in assets:
        if asset.name.lower() == wanted_low:
            return asset
    return None


def parse_release_payload(data: dict) -> ReleaseInfo:
    tag = str(data.get("tag_name") or "").strip()
    version = normalize_version(tag)
    html_url = str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases").strip()
    body = str(data.get("body") or "").strip()
    assets: List[ReleaseAsset] = []
    for raw in data.get("assets") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        url = str(raw.get("browser_download_url") or "").strip()
        if not name or not url:
            continue
        try:
            size = int(raw.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        assets.append(ReleaseAsset(name=name, download_url=url, size=size))
    return ReleaseInfo(tag_name=tag, version=version, html_url=html_url, body=body, assets=assets)


def fetch_latest_release(repo: str = GITHUB_REPO, timeout: float = 8.0) -> ReleaseInfo:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": _USER_AGENT,
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(tr("update.err_invalid_response"))
    return parse_release_payload(data)


def download_file_chunked(
    url: str,
    dest_path: Path,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout: float = 30.0,
    chunk_size: int = 65536,
) -> Path:
    """Download URL to dest_path atomically via a .part file."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    req = Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urlopen(req, timeout=timeout) as resp, part_path.open("wb") as fh:
            total_hdr = resp.headers.get("Content-Length")
            total = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
            downloaded = 0
            while True:
                if cancel_check is not None and cancel_check():
                    raise InterruptedError(tr("update.err_cancelled"))
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                fh.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)
        os.replace(part_path, dest_path)
        return dest_path
    except Exception:
        try:
            if part_path.is_file():
                part_path.unlink()
        except OSError:
            pass
        raise


class UpdateCheckWorker(QThread):
    """Background worker checking GitHub Releases for a newer version."""

    update_available = pyqtSignal(object, str, str)  # ReleaseInfo, current_ver, dist_channel
    up_to_date = pyqtSignal(str, str)  # current_ver, latest_ver
    check_failed = pyqtSignal(str)

    def __init__(
        self,
        repo: str = GITHUB_REPO,
        current_version: Optional[str] = None,
        dist_channel: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo
        self._current_version = current_version
        self._dist_channel = dist_channel

    def run(self) -> None:
        current = self._current_version if self._current_version is not None else get_app_version()
        channel = self._dist_channel if self._dist_channel is not None else get_dist_channel()
        try:
            info = fetch_latest_release(self._repo)
        except HTTPError as exc:
            self.check_failed.emit(tr("update.err_check_http", code=exc.code))
            return
        except URLError:
            self.check_failed.emit(tr("update.err_check_network"))
            return
        except Exception as exc:
            self.check_failed.emit(tr("update.err_check_generic", exc=exc))
            return

        if is_newer_version(current, info.version):
            self.update_available.emit(info, current, channel)
        else:
            self.up_to_date.emit(current, info.version)


class UpdateDownloadWorker(QThread):
    """Background worker downloading a release asset with progress and cancellation."""

    progress = pyqtSignal(int, int)  # downloaded_bytes, total_bytes
    finished_ok = pyqtSignal(str)  # saved file path
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, url: str, dest_path: Path, parent=None) -> None:
        super().__init__(parent)
        self._url = url
        self._dest_path = dest_path
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def run(self) -> None:
        try:
            saved = download_file_chunked(
                url=self._url,
                dest_path=self._dest_path,
                progress_cb=lambda d, t: self.progress.emit(d, t),
                cancel_check=lambda: self._cancel_requested,
            )
            self.finished_ok.emit(str(saved))
        except InterruptedError:
            self.cancelled.emit()
        except HTTPError as exc:
            self.failed.emit(tr("update.err_dl_http", code=exc.code))
        except URLError:
            self.failed.emit(tr("update.err_dl_network"))
        except Exception as exc:
            self.failed.emit(tr("update.err_dl_generic", exc=exc))
