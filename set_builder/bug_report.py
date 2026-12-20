"""Local rotating logging, crash capture, path scrubbing, and Google Sheets bug-report sender."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import re
import sys
import threading
import traceback
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PyQt6.QtCore import QThread, pyqtSignal

from .i18n import get_language
from .updater import get_dist_channel
from .version import get_app_version

APP_MARKER = "korg-pa600-set-builder"
# Paste the deployed Google Apps Script Web App URL (ending in /exec) here.
# Can also be overridden at runtime via the KORG_BUG_REPORT_URL environment variable.
BUG_REPORT_ENDPOINT = "https://script.google.com/macros/s/AKfycbw0yt1Bx6Y9Cu_UjYT057KwPxnNA16wt3_cyjc-g53udBVla6p9qPw8pQOiPWPkOgQr/exec"
DEFAULT_LOG_PATH = Path.home() / ".korg_set_builder" / "logs" / "app.log"

MAX_DESCRIPTION_CHARS = 2000
MAX_CONTACT_CHARS = 200
MAX_TRACEBACK_CHARS = 6000
MAX_LOG_TAIL_CHARS = 8000

_USER_AGENT = "KorgPa600SetBuilder-BugReport"
_LOGGER_NAME = "korg_set_builder"

_WIN_USER_RE = re.compile(r"(?i)[a-z]:[\\/]+users[\\/]+[^\\/\s\"'<>|]+")
_POSIX_HOME_RE = re.compile(r"/(?:home|Users)/[^/\s\"'<>|]+")

_crash_in_progress = False
_configured_log_path: Optional[Path] = None


def _get_logger() -> logging.Logger:
    return logging.getLogger(_LOGGER_NAME)


def setup_file_logging(log_path: Optional[Path] = None) -> Path:
    """Configure a rotating UTF-8 log file under ~/.korg_set_builder/logs/app.log."""
    global _configured_log_path
    target = Path(log_path) if log_path is not None else DEFAULT_LOG_PATH
    logger = _get_logger()
    logger.setLevel(logging.INFO)
    logger.propagate = False

    resolved = target.resolve()
    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler) and Path(h.baseFilename).resolve() == resolved:
            _configured_log_path = resolved
            return resolved

    try:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            resolved,
            maxBytes=256 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(handler)
        _configured_log_path = resolved
    except OSError:
        pass
    return resolved


def log_message(level: str, message: str) -> None:
    """Write a line to the local app log if logging is initialized."""
    logger = _get_logger()
    if not logger.handlers:
        return
    clean = str(message).rstrip()
    if not clean:
        return
    lvl = getattr(logging, level.upper(), logging.INFO)
    logger.log(lvl, clean)


def scrub_paths(text: str) -> str:
    """Replace local user home paths and username prefixes with <USER>."""
    if not text:
        return ""
    result = text
    try:
        home = Path.home()
        for variant in {str(home), home.as_posix()}:
            if variant and len(variant) > 2:
                result = re.sub(re.escape(variant), "<USER>", result, flags=re.IGNORECASE)
    except (OSError, RuntimeError):
        pass
    result = _WIN_USER_RE.sub("<USER>", result)
    result = _POSIX_HOME_RE.sub("<USER>", result)
    return result


def read_log_tail(
    log_path: Optional[Path] = None,
    max_lines: int = 80,
    max_chars: int = MAX_LOG_TAIL_CHARS,
) -> str:
    """Read, scrub, and tail the local log file."""
    target = Path(log_path) if log_path is not None else (_configured_log_path or DEFAULT_LOG_PATH)
    if not target.is_file():
        return ""
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = text.splitlines()[-max_lines:]
    tail = scrub_paths("\n".join(lines))
    if len(tail) > max_chars:
        tail = tail[-max_chars:]
    return tail


def collect_diagnostics(
    extra_traceback: str = "",
    log_tail_lines: int = 80,
    log_path: Optional[Path] = None,
) -> Dict[str, str]:
    """Collect privacy-scrubbed runtime diagnostics (never includes .SET or audio files)."""
    cleaned_tb = scrub_paths(extra_traceback.strip())
    if len(cleaned_tb) > MAX_TRACEBACK_CHARS:
        cleaned_tb = cleaned_tb[-MAX_TRACEBACK_CHARS:]
    return {
        "version": get_app_version(),
        "channel": get_dist_channel(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "language": get_language(),
        "traceback": cleaned_tb,
        "log_tail": read_log_tail(log_path=log_path, max_lines=log_tail_lines),
    }


def build_payload(
    description: str = "",
    contact: str = "",
    report_type: str = "manual",
    diagnostics: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Build the size-capped JSON payload sent to the Google Apps Script endpoint."""
    diag = diagnostics if diagnostics is not None else collect_diagnostics()
    kind = "crash" if report_type == "crash" else "manual"
    return {
        "app": APP_MARKER,
        "type": kind,
        "version": str(diag.get("version", ""))[:40],
        "channel": str(diag.get("channel", ""))[:32],
        "os": str(diag.get("os", ""))[:120],
        "python": str(diag.get("python", ""))[:32],
        "language": str(diag.get("language", ""))[:16],
        "description": scrub_paths(description.strip())[:MAX_DESCRIPTION_CHARS],
        "contact": contact.strip()[:MAX_CONTACT_CHARS],
        "traceback": scrub_paths(str(diag.get("traceback", "")))[:MAX_TRACEBACK_CHARS],
        "log_tail": scrub_paths(str(diag.get("log_tail", "")))[:MAX_LOG_TAIL_CHARS],
    }


def format_report_text(payload: Dict[str, Any]) -> str:
    """Render a human-readable diagnostic report for preview, clipboard, or file export."""
    lines = [
        "=== Korg Pa600 Set Builder Bug Report ===",
        f"Type: {payload.get('type', 'manual')}",
        f"Version: {payload.get('version', '')}",
        f"Channel: {payload.get('channel', '')}",
        f"OS: {payload.get('os', '')}",
        f"Python: {payload.get('python', '')}",
        f"Language: {payload.get('language', '')}",
    ]
    contact = str(payload.get("contact", "")).strip()
    if contact:
        lines.append(f"Contact: {contact}")
    desc = str(payload.get("description", "")).strip()
    if desc:
        lines.extend(["", "--- Description ---", desc])
    tb = str(payload.get("traceback", "")).strip()
    if tb:
        lines.extend(["", "--- Traceback ---", tb])
    log_tail = str(payload.get("log_tail", "")).strip()
    if log_tail:
        lines.extend(["", "--- Log Tail ---", log_tail])
    return "\n".join(lines) + "\n"


def get_bug_report_endpoint() -> str:
    """Return the configured endpoint URL (env override wins over compiled constant)."""
    env_url = os.environ.get("KORG_BUG_REPORT_URL", "").strip()
    return env_url or BUG_REPORT_ENDPOINT.strip()


def submit_bug_report(
    payload: Dict[str, Any],
    endpoint: str = "",
    timeout: float = 12.0,
) -> Tuple[bool, str]:
    """POST the JSON bug report to the Google Apps Script Web App URL.

    Returns (True, "") on success or (False, error_reason) on failure.
    """
    url = (endpoint or get_bug_report_endpoint()).strip()
    if not url:
        return False, "not_configured"
    if not (url.startswith("https://") or url.startswith("http://")):
        return False, "invalid_endpoint"

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    try:
        # Google Apps Script returns 302 redirecting to script.googleusercontent.com;
        # urllib follows it and reads the final JSON body.
        with urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", errors="replace").strip()
    except HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (URLError, TimeoutError, OSError) as exc:
        return False, str(exc)

    if status >= 400:
        return False, f"HTTP {status}"
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        return False, "invalid_response"
    if isinstance(parsed, dict) and parsed.get("ok") is True:
        return True, ""
    err = parsed.get("error", "server_error") if isinstance(parsed, dict) else "server_error"
    return False, str(err)


class BugReportSubmitWorker(QThread):
    """Background worker to submit a bug report without blocking the UI thread."""

    succeeded = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, payload: Dict[str, Any], endpoint: str = "", parent=None) -> None:
        super().__init__(parent)
        self._payload = dict(payload)
        self._endpoint = endpoint

    def run(self) -> None:
        ok, reason = submit_bug_report(self._payload, endpoint=self._endpoint)
        if ok:
            self.succeeded.emit()
        else:
            self.failed.emit(reason)


def install_crash_handler(
    on_crash: Optional[Callable[[str], None]] = None,
    log_path: Optional[Path] = None,
) -> None:
    """Install sys.excepthook and threading.excepthook to log crashes and notify the UI."""
    setup_file_logging(log_path)
    prev_sys_hook = sys.excepthook
    prev_thread_hook = threading.excepthook

    def _handle_exception(exc_type: type, exc_value: BaseException, exc_tb: Any) -> None:
        global _crash_in_progress
        if issubclass(exc_type, KeyboardInterrupt):
            prev_sys_hook(exc_type, exc_value, exc_tb)
            return
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        log_message("ERROR", f"Unhandled exception:\n{tb_text}")
        if on_crash is not None and not _crash_in_progress:
            _crash_in_progress = True
            try:
                on_crash(scrub_paths(tb_text))
            finally:
                _crash_in_progress = False
        try:
            prev_sys_hook(exc_type, exc_value, exc_tb)
        except Exception:
            pass

    def _handle_thread_exception(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is not None and issubclass(args.exc_type, KeyboardInterrupt):
            prev_thread_hook(args)
            return
        tb_text = "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        tname = getattr(args.thread, "name", "unknown")
        log_message("ERROR", f"Unhandled thread exception ({tname}):\n{tb_text}")
        prev_thread_hook(args)

    sys.excepthook = _handle_exception
    threading.excepthook = _handle_thread_exception
