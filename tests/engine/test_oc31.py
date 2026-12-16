"""Verification tests for OC31 / OC32 decompression and compression."""

from pathlib import Path
import pytest

from korg_pa.korf import parse_korf_file
from korg_pa.oc31 import compress_oc31, decompress_oc3x

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"
FIXTURE_SETS = [SETS_ROOT / "34-1.SET", SETS_ROOT / "NEWNAME.SET"]


@pytest.mark.slow
def test_decompress_all_3782_oc3x_chunks():
    oc31_count = 0
    oc32_count = 0
    for set_dir in FIXTURE_SETS:
        for fp in sorted(p for p in set_dir.rglob("*") if p.is_file()):
            kf = parse_korf_file(fp)
            for idx, chunk in enumerate(kf.data_chunks):
                if chunk.is_compressed:
                    raw = decompress_oc3x(chunk.payload, verify_checksum=True)
                    assert len(raw) > 0, f"Empty decompressed chunk in {fp}[{idx}]"
                    if chunk.compression_magic == "OC31":
                        oc31_count += 1
                    elif chunk.compression_magic == "OC32":
                        oc32_count += 1

    assert oc31_count == 3832
    assert oc32_count == 31


@pytest.mark.parametrize(
    "rel_path,chunk_idx",
    [
        ("34-1.SET/GLOBAL/LIMITER.AUD", 0),
        ("34-1.SET/GLOBAL/SETUP.GBL", 0),
        ("34-1.SET/MULTISMP/RAM.KMP", 0),
        ("34-1.SET/SOUND/USER01.PCG", 0),
        ("34-1.SET/SOUND/USERDK.PCG", 0),
        ("34-1.SET/STYLE/USER01.STY", 0),
        ("34-1.SET/PAD/USER01.PAD", 1),
    ],
)
def test_compress_oc31_roundtrip(rel_path: str, chunk_idx: int):
    kf = parse_korf_file(SETS_ROOT / rel_path)
    original_raw = decompress_oc3x(kf.data_chunks[chunk_idx].payload)
    recompressed = compress_oc31(original_raw)
    roundtripped = decompress_oc3x(recompressed, verify_checksum=True)
    assert roundtripped == original_raw
