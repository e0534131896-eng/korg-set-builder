"""Unit and UI smoke tests for set_builder.bug_report and BugReportDialog."""

from __future__ import annotations

import json
import os
from pathlib import Path
import urllib.error

import pytest
from PyQt6.QtWidgets import QApplication

from set_builder import bug_report
from set_builder.bug_report_dialog import BugReportDialog


class _FakeResponse:
    def __init__(self, body: str, status: int = 200) -> None:
        self._body = body.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        pass


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_scrub_paths_windows_and_posix() -> None:
    raw = (
        r"Error in C:\Users\Alice\Documents\my.SET and "
        "/home/bob/project/file.py and /Users/charlie/test.log"
    )
    scrubbed = bug_report.scrub_paths(raw)
    assert "Alice" not in scrubbed
    assert "bob" not in scrubbed
    assert "charlie" not in scrubbed
    assert scrubbed.count("<USER>") >= 3


def test_build_payload_truncates_and_marks_type() -> None:
    diag = {
        "version": "1.2.3",
        "channel": "installed",
        "os": "Windows-11",
        "python": "3.13.3",
        "language": "he",
        "traceback": "X" * 10000,
        "log_tail": "Y" * 12000,
    }
    payload = bug_report.build_payload(
        description="A" * 5000,
        contact="b" * 500,
        report_type="crash",
        diagnostics=diag,
    )
    assert payload["app"] == bug_report.APP_MARKER
    assert payload["type"] == "crash"
    assert len(payload["description"]) == bug_report.MAX_DESCRIPTION_CHARS
    assert len(payload["contact"]) == bug_report.MAX_CONTACT_CHARS
    assert len(payload["traceback"]) == bug_report.MAX_TRACEBACK_CHARS
    assert len(payload["log_tail"]) == bug_report.MAX_LOG_TAIL_CHARS


def test_collect_diagnostics_and_log_tail(tmp_path: Path) -> None:
    log_file = tmp_path / "app.log"
    bug_report.setup_file_logging(log_file)
    bug_report.log_message("INFO", r"Loaded C:\Users\SecretName\demo.SET")
    bug_report.log_message("WARNING", "Test warning")

    diag = bug_report.collect_diagnostics(
        extra_traceback=r'File "C:\Users\SecretName\app.py", line 1',
        log_path=log_file,
    )
    assert "SecretName" not in diag["log_tail"]
    assert "SecretName" not in diag["traceback"]
    assert "Test warning" in diag["log_tail"]

    text = bug_report.format_report_text(
        bug_report.build_payload(description="Bug!", diagnostics=diag)
    )
    assert "=== Korg Pa600 Set Builder Bug Report ===" in text
    assert "Bug!" in text


def test_submit_bug_report_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"app": bug_report.APP_MARKER, "type": "manual", "description": "hi"}

    monkeypatch.delenv("KORG_BUG_REPORT_URL", raising=False)
    monkeypatch.setattr(bug_report, "BUG_REPORT_ENDPOINT", "")
    ok, reason = bug_report.submit_bug_report(payload, endpoint="")
    assert (ok, reason) == (False, "not_configured")

    ok, reason = bug_report.submit_bug_report(payload, endpoint="ftp://bad")
    assert (ok, reason) == (False, "invalid_endpoint")

    monkeypatch.setattr(
        bug_report,
        "urlopen",
        lambda *_a, **_kw: _FakeResponse(json.dumps({"ok": True})),
    )
    assert bug_report.submit_bug_report(payload, endpoint="https://example.com/exec") == (True, "")

    monkeypatch.setattr(
        bug_report,
        "urlopen",
        lambda *_a, **_kw: _FakeResponse(json.dumps({"ok": False, "error": "rate_limited"})),
    )
    assert bug_report.submit_bug_report(payload, endpoint="https://example.com/exec") == (
        False,
        "rate_limited",
    )

    monkeypatch.setattr(
        bug_report,
        "urlopen",
        lambda *_a, **_kw: _FakeResponse("not-json"),
    )
    assert bug_report.submit_bug_report(payload, endpoint="https://example.com/exec") == (
        False,
        "invalid_response",
    )

    def _raise_http(*_a: object, **_kw: object) -> None:
        raise urllib.error.HTTPError("https://example.com", 500, "boom", {}, None)

    monkeypatch.setattr(bug_report, "urlopen", _raise_http)
    assert bug_report.submit_bug_report(payload, endpoint="https://example.com/exec") == (
        False,
        "HTTP 500",
    )

    def _raise_net(*_a: object, **_kw: object) -> None:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(bug_report, "urlopen", _raise_net)
    ok, reason = bug_report.submit_bug_report(payload, endpoint="https://example.com/exec")
    assert ok is False
    assert "offline" in reason


def test_bug_report_dialog_smoke() -> None:
    app = _ensure_qapp()
    dlg = BugReportDialog(crash_traceback=r"Traceback C:\Users\TestUser\x.py", endpoint="")
    assert dlg._btn_send.isEnabled() is False
    preview = dlg._preview.toPlainText()
    assert "TestUser" not in preview
    assert "Type: crash" in preview

    dlg._on_copy_clicked()
    cb = app.clipboard()
    assert cb is not None
    assert "=== Korg Pa600 Set Builder Bug Report ===" in cb.text()
    dlg.close()
