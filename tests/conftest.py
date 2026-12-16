"""Pytest configuration for local .SET fixture availability."""

from __future__ import annotations

from pathlib import Path
import pytest

SETS_ROOT = Path(__file__).resolve().parent.parent / "sets"
HAS_LOCAL_SETS = (SETS_ROOT / "34-1.SET").is_dir() and (SETS_ROOT / "NEWNAME.SET").is_dir()

_FIXTURE_TEST_FILES = {
    "test_set_builder_mvp.py",
    "test_backend_writer_and_merger.py",
    "test_kmp_and_pcm.py",
    "test_korf_parser.py",
    "test_oc31.py",
    "test_pcg.py",
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if HAS_LOCAL_SETS:
        return
    skip_marker = pytest.mark.skip(reason="Local .SET fixtures (sets/34-1.SET, sets/NEWNAME.SET) not present in CI")
    for item in items:
        if Path(str(item.fspath)).name in _FIXTURE_TEST_FILES:
            item.add_marker(skip_marker)
