"""Verification tests for RAM.KMP, PCM/RAM*.PCM, and .WAV export."""

from pathlib import Path
import wave

from korg_pa.kmp import parse_kmp_file
from korg_pa.pcm import parse_pcm_file

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"


def test_parse_kmp_both_sets():
    kmp1 = parse_kmp_file(SETS_ROOT / "34-1.SET/MULTISMP/RAM.KMP")
    assert kmp1.version == 3
    assert len(kmp1.samples) == 720
    assert len(kmp1.drum_samples) == 394
    assert len(kmp1.keyboard_zones) == 421
    assert len(kmp1.multisamples) == 75

    kmp2 = parse_kmp_file(SETS_ROOT / "NEWNAME.SET/MULTISMP/RAM.KMP")
    assert kmp2.version == 3
    assert len(kmp2.samples) == 741
    assert len(kmp2.drum_samples) == 191
    assert len(kmp2.keyboard_zones) == 634
    assert len(kmp2.multisamples) == 102


def test_parse_all_pcm_files_and_link_to_kmp():
    for set_name, expected_pcm_count in [("34-1.SET", 720), ("NEWNAME.SET", 702)]:
        set_dir = SETS_ROOT / set_name
        kmp = parse_kmp_file(set_dir / "MULTISMP/RAM.KMP")
        kmp_ids = {s.sample_id for s in kmp.samples}

        pcm_samples = []
        for fp in sorted((set_dir / "PCM").glob("*.PCM")):
            pcm_samples.extend(parse_pcm_file(fp))

        assert len(pcm_samples) == expected_pcm_count
        for sample in pcm_samples:
            assert sample.channels == 1
            assert sample.bits_per_sample == 16
            assert sample.sample_rate > 0
            assert sample.sample_id in kmp_ids


def test_export_wav_roundtrip(tmp_path: Path):
    samples = parse_pcm_file(SETS_ROOT / "34-1.SET/PCM/RAM01.PCM")
    s0 = samples[0]
    wav_path = s0.export_wav(tmp_path / "ride_bell.wav")
    assert wav_path.exists()

    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == s0.sample_rate
        assert wf.getnframes() == s0.n_samples
        frames = wf.readframes(s0.n_samples)
        assert len(frames) == s0.n_samples * 2
