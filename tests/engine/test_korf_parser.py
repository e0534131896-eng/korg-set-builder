"""Verification tests for KORF container parser and lossless re-serialization."""

from pathlib import Path
import pytest

from korg_pa.korf import (
    TOC_FIXED_TAG,
    TOC_VAR_TAG,
    parse_korf_bytes,
    parse_korf_file,
    serialize_korf,
)
from korg_pa.set_loader import PA600_PCM_LIMIT_BYTES, inspect_set

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"
FIXTURE_SETS = [SETS_ROOT / "34-1.SET", SETS_ROOT / "NEWNAME.SET"]


def _all_fixture_files():
    files = []
    for s in FIXTURE_SETS:
        if s.is_dir():
            files.extend(sorted(p for p in s.rglob("*") if p.is_file()))
    return files


ALL_FILES = _all_fixture_files()


def test_fixtures_present():
    assert len(ALL_FILES) == 289, f"Expected 289 fixture files, found {len(ALL_FILES)}"


@pytest.mark.parametrize("path", ALL_FILES, ids=lambda p: f"{p.parents[1].name if p.parent.name == 'SONGDB.SBD' else p.parent.parent.name}/{p.parent.name}/{p.name}")
def test_parse_and_roundtrip_all_korf_files(path: Path):
    raw = path.read_bytes()
    kf = parse_korf_bytes(raw, source_path=path)

    # Header magic
    assert kf.header.magic == b"KORF"
    # TOC tag must be one of the two verified formats
    assert kf.toc_tag in (TOC_FIXED_TAG, TOC_VAR_TAG)
    # 1:1 correspondence between TOC entries and data chunks
    assert len(kf.toc_entries) == len(kf.data_chunks)

    # Compression flag bit (tag[3] & 0x20) must strictly match OC31/OC32 payload magic
    for chunk in kf.data_chunks:
        if chunk.is_compressed:
            assert chunk.compression_magic in ("OC31", "OC32"), (
                f"Compressed flag set but magic={chunk.payload[:4]!r} in {path}"
            )
        else:
            assert chunk.compression_magic is None, (
                f"Unexpected OC3x magic without compressed flag in {path}"
            )

    # Lossless binary round-trip
    rebuilt = serialize_korf(kf)
    assert rebuilt == raw, f"Round-trip mismatch for {path}"


def test_inspect_set_summaries():
    s1 = inspect_set(SETS_ROOT / "34-1.SET")
    s2 = inspect_set(SETS_ROOT / "NEWNAME.SET")

    assert s1.style_count > 0
    assert s1.sound_count > 0
    assert s1.drumkit_count > 0
    assert s1.pcm_sample_count > 0
    assert s1.pcm_disk_bytes < PA600_PCM_LIMIT_BYTES

    assert s2.style_count > 0
    assert s2.pcm_sample_count > 0
    assert s2.pcm_disk_bytes < PA600_PCM_LIMIT_BYTES
