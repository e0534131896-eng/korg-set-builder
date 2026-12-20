"""Fast, self-contained synthetic regression tests for Wave 1 engine audit fixes."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
import struct
from typing import Dict, List, Optional, Sequence, Tuple
import pytest

from korg_pa.dependency_graph import SetDependencyGraph
from korg_pa.editor import RenamePerfOp, RenameStyleOp, commit_edit_session
from korg_pa.kmp import (
    DrumSampleEntry,
    KeyboardZone,
    MultiSampleEntry,
    MultiSamplesData,
    SampleEntry,
    serialize_kmp_bytes,
)
from korg_pa.korf import KorfBuildItem, build_korf_bytes, parse_korf_file
from korg_pa.merger import _merge_core, clean_unused_pcm
from korg_pa.oc31 import Oc31Error, compress_oc31, decompress_oc3x
from korg_pa.pcm import PA600_MAX_PCM_BANKS, PA600_MAX_PCM_SAMPLES_PER_BANK, PcmLimitExceededError, PcmSample, pack_pcm_banks
from korg_pa.performance import ProgramChangeSeq
from korg_pa.set_loader import inspect_set
from korg_pa.validator import verify_built_set

KMP_TAG = b"\x11\x03\x00\x38"
SOUND_FMT3_TAG = b"\x10\x03\x00\x08"
PERF_V1_TAG = b"\x09\x01\x00\x08"
STYLE_MIDI_TAG = b"\x02\x00\x00\x08"

ROM_PCS = ProgramChangeSeq(msb=121, lsb=0, sound_set=0, pc=0)


def _tlv(cid: int, payload: bytes) -> bytes:
    return struct.pack(">II", cid, len(payload)) + payload


def _make_pcm(sample_id: int, name: str = "SMP", audio: bytes = b"\x00\x01\x00\x02", rate: int = 44100) -> PcmSample:
    hdr = bytearray(66)
    struct.pack_into(">Q", hdr, 0, sample_id)
    hdr[8] = 1
    hdr[9] = 16
    struct.pack_into(">H", hdr, 12, rate)
    struct.pack_into(">I", hdr, 14, len(audio) // 2)
    return PcmSample(
        name=name,
        source_file="RAM01.PCM",
        slot_index=0,
        sample_id=sample_id,
        channels=1,
        bits_per_sample=16,
        sample_rate=rate,
        n_samples=len(audio) // 2,
        loop_start=0,
        raw_header=bytes(hdr),
        audio_s16be=audio,
    )


def _make_sample_entry(sample_id: int, name: str = "SMP") -> SampleEntry:
    return SampleEntry(
        unknown1=0,
        unknown2=0,
        packed_data=0,
        bank_number=1,
        unknown8=0,
        unknown9=(0,) * 8,
        unknown5=0,
        unknown10=0,
        unknown11=0,
        unknown12=0,
        unknown13=0,
        compression_coeffs=(0, 0),
        unknown14=0,
        name=name,
        sample_id=sample_id,
        unknown15=0,
        unknown16=0,
        unknown17=0,
        original_note=60,
    )


def _make_drum_sample(ds_id: int, left: int, right: int = -1, name: str = "DS") -> DrumSampleEntry:
    return DrumSampleEntry(
        sample_index_left=left,
        sample_index_right=right,
        unknown3=0,
        unknown4=0,
        bank_number=1,
        family=0,
        unknown7=0,
        unknown8=0,
        name=name,
        unknown9=0,
        unknown10=0,
        unknown11=0,
        unknown12=0,
        drum_sample_id=ds_id,
    )


def _make_kzone(sample_number: int) -> KeyboardZone:
    return KeyboardZone(
        sample_number=sample_number,
        unknown1=0,
        to_note=127,
        original_note=60,
        unknown3=0,
        pitch=0,
        level=127,
        unknown4=0,
        unknown5=0,
    )


def _make_multisample(ms_id: int, kz_base: int = 0, n_kz: int = 1, name: str = "MS") -> MultiSampleEntry:
    return MultiSampleEntry(
        unknown1=0,
        name=name,
        key_zone_base_index=kz_base,
        key_zone_index=(0,) * 128,
        n_key_zones=n_kz,
        unknown3=0,
        multisample_id=ms_id,
    )


def _build_sound_fmt3_payload(ms_id: int, ms_num: int) -> bytes:
    buf = bytearray()
    buf.extend(struct.pack(">H", 1))  # ms_map
    buf.append(0x00)  # voice_flags (not drumkit)
    buf.extend(b"\x00" * 7)  # unknown1(5) + transposeRange(2)
    buf.extend(b"\x00" * (4 * 67))  # 4 FX
    buf.extend(b"\x00" * 6)  # unknown21(3) + unknowns1(3)
    buf.append(1)  # n_osc = 1
    buf.extend(b"\x00" * (1 + 6 + 14 + 3))
    # Osc 0 high (RAM) + low (ROM)
    buf.extend(struct.pack(">QHBBBB", ms_id, ms_num, 1, 127, 0, 0))
    buf.extend(struct.pack(">QHBBBB", 0, 0, 0, 0, 0, 0))
    buf.extend(b"\x00" * 163)  # 4 + 159 osc tail
    return bytes(buf)


def _build_drumkit_fmt3_payload(ds_id: int, ds_num: int) -> bytes:
    buf = bytearray()
    buf.extend(struct.pack(">H", 1))  # ms_map
    buf.append(0x02)  # FLAG_IS_DRUM_KIT
    buf.extend(b"\x00" * 7)
    buf.extend(b"\x00" * (4 * 67))
    buf.extend(b"\x00" * 6)
    buf.append(0)  # n_osc = 0
    buf.extend(b"\x00" * (1 + 6 + 14 + 3))
    buf.extend(b"\x00" * (128 * 18))  # keyTable
    buf.extend(struct.pack(">H", 0x8000 | 1))  # has_id=1, n_layers=1
    buf.extend(struct.pack(">BBHb", 1, 0, ds_num, 127))
    buf.extend(b"\x00" * (6 + 11))
    buf.extend(struct.pack(">Q", ds_id))
    return bytes(buf)


def _build_perf_v1_payload(
    *,
    is_style: bool,
    accompany_pcs: Sequence[ProgramChangeSeq] = (),
    kbd_sections: Sequence[Sequence[ProgramChangeSeq]] = ((),),
    tempo: int = 120,
) -> bytes:
    out = bytearray()
    if is_style:
        out.extend(_tlv(0x04000108, b"\x00" * 7 + bytes([tempo])))
    acc_inner = bytearray()
    for t_idx, pcs in enumerate(accompany_pcs):
        acc_inner.extend(_tlv(0x09000008, struct.pack(">i", t_idx) + b"\x00" * 8 + struct.pack(">I", pcs.to_uint32())))
    out.extend(_tlv(0x02000000, bytes(acc_inner)))
    for k_idx, sec_tracks in enumerate(kbd_sections):
        sec_inner = bytearray()
        sec_inner.extend(_tlv(0x0F000008, struct.pack(">I", k_idx) + f"K{k_idx + 1}\x00".encode("latin-1")))
        for t_idx, pcs in enumerate(sec_tracks):
            sec_inner.extend(_tlv(0x09000008, struct.pack(">i", t_idx) + b"\x00" * 8 + struct.pack(">I", pcs.to_uint32())))
        out.extend(_tlv(0x03000000, bytes(sec_inner)))
    return bytes(out)


def _write_synthetic_set(
    root: Path,
    *,
    kmp: Optional[MultiSamplesData] = None,
    pcm_samples: Sequence[PcmSample] = (),
    sounds: Dict[str, List[KorfBuildItem]] = (),  # type: ignore[assignment]
    styles: Dict[str, List[Tuple[str, int, bytes]]] = (),  # type: ignore[assignment]
    perfs: Dict[str, List[KorfBuildItem]] = (),  # type: ignore[assignment]
    style_dir_name: str = "STYLE",
) -> Path:
    for sub in ("GLOBAL", "PAD", "PERFORM", "SONGBOOK", "SOUND", style_dir_name):
        (root / sub).mkdir(parents=True, exist_ok=True)
    if kmp is not None:
        (root / "MULTISMP").mkdir(parents=True, exist_ok=True)
        (root / "MULTISMP" / "RAM.KMP").write_bytes(
            build_korf_bytes([
                KorfBuildItem(
                    name="RAM",
                    resource_type=0x05,
                    bank_id=0x01,
                    slot_index=0,
                    extra_meta=b"\x03\x00\x00",
                    chunk_tag=KMP_TAG,
                    payload=compress_oc31(serialize_kmp_bytes(kmp)),
                )
            ])
        )
    if pcm_samples:
        (root / "PCM").mkdir(parents=True, exist_ok=True)
        for fname, data in pack_pcm_banks(list(pcm_samples)):
            (root / "PCM" / fname).write_bytes(data)
    for fname, items in (sounds or {}).items():
        (root / "SOUND" / fname).write_bytes(build_korf_bytes(items))
    for fname, entries in (styles or {}).items():
        items: List[KorfBuildItem] = []
        bank_id = 0x11
        for sname, slot, sts_payload in entries:
            items.append(KorfBuildItem(sname, 0x02, bank_id, slot, b"\x00\x00\x00", STYLE_MIDI_TAG, b""))
            items.append(KorfBuildItem(sname, 0x07, bank_id, slot, b"\x00\x00\x00", PERF_V1_TAG, sts_payload))
        (root / style_dir_name / fname).write_bytes(build_korf_bytes(items))
    for fname, items in (perfs or {}).items():
        (root / "PERFORM" / fname).write_bytes(build_korf_bytes(items))
    return root


def _sound_item(name: str, bank_id: int, slot: int, payload: bytes) -> KorfBuildItem:
    return KorfBuildItem(name, 0x04, bank_id, slot, b"\x00\x00\x00", SOUND_FMT3_TAG, payload)


def _perf_item(name: str, bank_id: int, slot: int, payload: bytes) -> KorfBuildItem:
    return KorfBuildItem(name, 0x01, bank_id, slot, b"\x00\x00\x00", PERF_V1_TAG, payload)


# ---------------------------------------------------------------------------
# #2: _merge_core sample ID collision -> _alloc_unique_id + struct.pack(">Q")
# ---------------------------------------------------------------------------
def test_merge_core_sample_id_collision_reallocates_without_nameerror(tmp_path: Path) -> None:
    colliding_sid = 0x1122334455667788
    base_dir = _write_synthetic_set(
        tmp_path / "BASE.SET",
        kmp=MultiSamplesData(
            version=3,
            samples=[_make_sample_entry(colliding_sid, "BaseS")],
            drum_samples=[],
            keyboard_zones=[_make_kzone(0)],
            multisamples=[_make_multisample(1001, 0, 1, "BaseMS")],
        ),
        pcm_samples=[_make_pcm(colliding_sid, "BaseS", b"\x00\x01\x00\x02")],
        sounds={"USER01.PCG": [_sound_item("BaseSnd", 0x09, 0, _build_sound_fmt3_payload(1001, 0))]},
        styles={
            "USER01.STY": [
                (
                    "BaseSty",
                    0,
                    _build_perf_v1_payload(
                        is_style=True,
                        accompany_pcs=[ProgramChangeSeq(121, 64, 0, 0)],
                        kbd_sections=[(ROM_PCS,)] * 4,
                    ),
                )
            ]
        },
    )
    donor_dir = _write_synthetic_set(
        tmp_path / "DONOR.SET",
        kmp=MultiSamplesData(
            version=3,
            samples=[_make_sample_entry(colliding_sid, "DonorS")],
            drum_samples=[],
            keyboard_zones=[_make_kzone(0)],
            multisamples=[_make_multisample(2002, 0, 1, "DonorMS")],
        ),
        pcm_samples=[_make_pcm(colliding_sid, "DonorS", b"\x00\x03\x00\x04")],  # distinct audio -> no dedup
        sounds={"USER01.PCG": [_sound_item("DonorSnd", 0x09, 0, _build_sound_fmt3_payload(2002, 0))]},
        styles={
            "USER01.STY": [
                (
                    "DonorSty",
                    0,
                    _build_perf_v1_payload(
                        is_style=True,
                        accompany_pcs=[ProgramChangeSeq(121, 64, 0, 0)],
                        kbd_sections=[(ROM_PCS,)] * 4,
                    ),
                )
            ]
        },
    )

    out_dir = tmp_path / "OUT.SET"
    rep = _merge_core(base_dir, donor_dir, [("USER01.STY", 0)], out_dir)
    assert rep.pcm_samples_added == 1

    g_out = SetDependencyGraph(out_dir)
    ids = [s.sample_id for s in g_out.kmp.samples]
    assert len(ids) == 2
    assert len(set(ids)) == 2
    for sid in ids:
        assert sid in g_out.pcm_by_id
        assert struct.unpack_from(">Q", g_out.pcm_by_id[sid].raw_header, 0)[0] == sid


# ---------------------------------------------------------------------------
# #3: clean_unused_pcm with DrumSampleEntry and KeyboardZone
# ---------------------------------------------------------------------------
def test_clean_unused_pcm_reindexes_drum_sample_and_keyboard_zone(tmp_path: Path) -> None:
    src_dir = _write_synthetic_set(
        tmp_path / "SRC.SET",
        kmp=MultiSamplesData(
            version=3,
            samples=[_make_sample_entry(101, "Unused"), _make_sample_entry(202, "Used")],
            drum_samples=[_make_drum_sample(5001, left=1, right=-1, name="Kick")],
            keyboard_zones=[_make_kzone(1)],
            multisamples=[_make_multisample(6001, 0, 1, "PianoMS")],
        ),
        pcm_samples=[
            _make_pcm(101, "Unused", b"\x00\x01\x00\x01"),
            _make_pcm(202, "Used", b"\x00\x02\x00\x02"),
        ],
        sounds={
            "USER01.PCG": [_sound_item("Piano", 0x09, 0, _build_sound_fmt3_payload(6001, 0))],
            "USERDK.PCG": [_sound_item("Kit1", 0x0B, 0, _build_drumkit_fmt3_payload(5001, 0))],
        },
    )

    out_dir = tmp_path / "CLEAN.SET"
    rep = clean_unused_pcm(src_dir, out_dir)
    assert rep.pcm_samples_removed == 1
    assert rep.final_pcm_count == 1

    g_out = SetDependencyGraph(out_dir)
    assert [s.sample_id for s in g_out.kmp.samples] == [202]
    assert g_out.kmp.drum_samples[0].sample_index_left == 0
    assert g_out.kmp.drum_samples[0].sample_index_right == -1
    assert g_out.kmp.keyboard_zones[0].sample_number == 0


# ---------------------------------------------------------------------------
# #4: _merge_core with sts_overrides writes imported User Sound/DK to SOUND/*.PCG
# ---------------------------------------------------------------------------
def test_merge_core_sts_overrides_persists_user_sounds_and_drumkits(tmp_path: Path) -> None:
    donor_dir = _write_synthetic_set(
        tmp_path / "DONOR_OV.SET",
        kmp=MultiSamplesData(
            version=3,
            samples=[_make_sample_entry(301, "LeadS"), _make_sample_entry(302, "SnareS")],
            drum_samples=[_make_drum_sample(7001, left=1, name="SnareDS")],
            keyboard_zones=[_make_kzone(0)],
            multisamples=[_make_multisample(8001, 0, 1, "LeadMS")],
        ),
        pcm_samples=[
            _make_pcm(301, "LeadS", b"\x00\x11\x00\x12"),
            _make_pcm(302, "SnareS", b"\x00\x21\x00\x22"),
        ],
        sounds={
            "USER01.PCG": [_sound_item("LeadSnd", 0x09, 0, _build_sound_fmt3_payload(8001, 0))],
            "USERDK.PCG": [_sound_item("OvKit", 0x0B, 0, _build_drumkit_fmt3_payload(7001, 0))],
        },
        styles={
            "USER01.STY": [
                ("Sty1", 0, _build_perf_v1_payload(is_style=True, kbd_sections=[(ROM_PCS,)] * 4))
            ]
        },
        perfs={
            "BANK01.PRF": [
                _perf_item(
                    "OvPerf",
                    0,
                    0,
                    _build_perf_v1_payload(
                        is_style=False,
                        kbd_sections=[(ProgramChangeSeq(121, 64, 0, 0), ProgramChangeSeq(120, 64, 0, 0))],
                    ),
                )
            ]
        },
    )

    out_dir = tmp_path / "OUT_OV.SET"
    _merge_core(
        base_dir=None,
        donor_dir=donor_dir,
        style_refs=[("USER01.STY", 0)],
        out_dir=out_dir,
        sts_overrides=[("USER01.STY", 0, "STS1", "BANK01.PRF", 0)],
    )

    assert (out_dir / "SOUND" / "USER01.PCG").is_file()
    assert (out_dir / "SOUND" / "USERDK.PCG").is_file()
    g_out = SetDependencyGraph(out_dir)
    assert ("USER01.PCG", 0) in g_out.sounds_by_key
    assert ("USERDK.PCG", 0) in g_out.sounds_by_key
    deps = g_out.resolve_performance_dependencies(g_out.styles[0])
    assert deps.missing_refs == []
    assert {p.sample_id for p in deps.pcm_samples} == {301, 302}


# ---------------------------------------------------------------------------
# #5: _merge_core perf_refs + perf_target_slots placement
# ---------------------------------------------------------------------------
def test_merge_core_perf_target_slots_places_at_requested_bank_and_slot(tmp_path: Path) -> None:
    donor_dir = _write_synthetic_set(
        tmp_path / "DONOR_PRF.SET",
        perfs={
            "BANK01.PRF": [
                _perf_item("PerfA", 0, 0, _build_perf_v1_payload(is_style=False, kbd_sections=[(ROM_PCS,)])),
            ]
        },
    )
    out_dir = tmp_path / "OUT_PRF.SET"
    rep = _merge_core(
        base_dir=None,
        donor_dir=donor_dir,
        style_refs=(),
        out_dir=out_dir,
        perf_refs=[("BANK01.PRF", 0)],
        perf_target_slots=[("BANK03.PRF", 17)],
    )
    assert rep.performances_copied == 1
    assert (out_dir / "PERFORM" / "BANK03.PRF").is_file()
    g_out = SetDependencyGraph(out_dir)
    keys = [(p.source_file.upper(), p.slot_index, p.name) for p in g_out.performances]
    assert keys == [("BANK03.PRF", 17, "PerfA")]


# ---------------------------------------------------------------------------
# #6: verify_built_set expected_style_names, expected_perf_names, sts_override_sections
# ---------------------------------------------------------------------------
def test_verify_built_set_with_renames_and_sts_override_sections(tmp_path: Path) -> None:
    donor_dir = _write_synthetic_set(
        tmp_path / "DONOR_V.SET",
        kmp=MultiSamplesData(
            version=3,
            samples=[_make_sample_entry(401, "S_Ov"), _make_sample_entry(402, "S_Prf")],
            drum_samples=[],
            keyboard_zones=[_make_kzone(0), _make_kzone(1)],
            multisamples=[_make_multisample(9001, 0, 1, "MS_Ov"), _make_multisample(9002, 1, 1, "MS_Prf")],
        ),
        pcm_samples=[
            _make_pcm(401, "S_Ov", b"\x00\x31\x00\x32"),
            _make_pcm(402, "S_Prf", b"\x00\x41\x00\x42"),
        ],
        sounds={
            "USER01.PCG": [
                _sound_item("OvSnd", 0x09, 0, _build_sound_fmt3_payload(9001, 0)),
                _sound_item("PrfSnd", 0x09, 1, _build_sound_fmt3_payload(9002, 1)),
            ]
        },
        styles={
            "USER01.STY": [
                (
                    "OrigSty",
                    0,
                    _build_perf_v1_payload(
                        is_style=True,
                        kbd_sections=[(ROM_PCS,), (ROM_PCS,), (ROM_PCS,), (ROM_PCS,)],
                    ),
                )
            ]
        },
        perfs={
            "BANK01.PRF": [
                _perf_item(
                    "OrigPrf",
                    0,
                    0,
                    _build_perf_v1_payload(is_style=False, kbd_sections=[(ProgramChangeSeq(121, 64, 0, 1),)]),
                ),
                _perf_item(
                    "OvPrf",
                    0,
                    1,
                    _build_perf_v1_payload(is_style=False, kbd_sections=[(ProgramChangeSeq(121, 64, 0, 0),)]),
                ),
            ]
        },
    )

    staged = tmp_path / "STAGED.SET"
    _merge_core(
        base_dir=None,
        donor_dir=donor_dir,
        style_refs=[("USER01.STY", 0)],
        style_target_slots=[("USER01.STY", 0)],
        style_sts_masks=[("STS1",)],
        perf_refs=[("BANK01.PRF", 0)],
        perf_target_slots=[("BANK01.PRF", 0)],
        sts_overrides=[("USER01.STY", 0, "STS2", "BANK01.PRF", 1)],
        out_dir=staged,
    )
    out_set = tmp_path / "FINAL.SET"
    commit_edit_session(
        staged,
        [RenameStyleOp("USER01.STY", 0, "RenamedSty"), RenamePerfOp("BANK01.PRF", 0, "RenamedPrf")],
        out_set,
    )

    common = dict(
        out_set=out_set,
        source_map={"DONOR": donor_dir},
        sets_root=tmp_path,
        style_ops={"DONOR": ([("USER01.STY", 0)], [("USER01.STY", 0)])},
        pad_ops={},
        style_sts_masks={"DONOR": [("STS1",)]},
        perf_ops={"DONOR": ([("BANK01.PRF", 0)], [("BANK01.PRF", 0)])},
    )
    assert verify_built_set(
        **common,
        expected_style_names={("USER01.STY", 0): "RenamedSty"},
        expected_perf_names={("BANK01.PRF", 0): "RenamedPrf"},
        sts_override_sections={("USER01.STY", 0): {"STS2"}},
    )
    # Without sts_override_sections, STS2 user ref is flagged as sts_leak_refs
    assert not verify_built_set(
        **common,
        expected_style_names={("USER01.STY", 0): "RenamedSty"},
        expected_perf_names={("BANK01.PRF", 0): "RenamedPrf"},
        sts_override_sections=None,
    )
    # Mismatched style or perf name fails
    assert not verify_built_set(
        **common,
        expected_style_names={("USER01.STY", 0): "WrongSty"},
        expected_perf_names={("BANK01.PRF", 0): "RenamedPrf"},
        sts_override_sections={("USER01.STY", 0): {"STS2"}},
    )
    assert not verify_built_set(
        **common,
        expected_style_names={("USER01.STY", 0): "RenamedSty"},
        expected_perf_names={("BANK01.PRF", 0): "WrongPrf"},
        sts_override_sections={("USER01.STY", 0): {"STS2"}},
    )


# ---------------------------------------------------------------------------
# #7: commit_edit_session safe replacement rollback + same-second backups
# ---------------------------------------------------------------------------
def test_commit_edit_session_preserves_out_path_on_move_failure_and_unique_backups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_dir = _write_synthetic_set(
        tmp_path / "BASE_EDIT.SET",
        styles={"USER01.STY": [("InitSty", 0, _build_perf_v1_payload(is_style=True))]},
    )

    # A. Existing out_path is restored if moving current_dir -> out_path fails
    existing_out = tmp_path / "EXISTING.SET"
    existing_out.mkdir()
    sentinel = existing_out / "keep.txt"
    sentinel.write_text("do-not-lose", encoding="utf-8")

    real_move = shutil.move

    def _failing_move(src: str, dst: str) -> str:
        if Path(dst) == existing_out:
            raise OSError("simulated move failure")
        return real_move(src, dst)

    monkeypatch.setattr("korg_pa.editor.shutil.move", _failing_move)
    with pytest.raises(OSError, match="simulated move failure"):
        commit_edit_session(base_dir, [RenameStyleOp("USER01.STY", 0, "NewSty")], existing_out)
    assert sentinel.read_text(encoding="utf-8") == "do-not-lose"
    assert list(tmp_path.glob(".korg_old_*")) == []

    # B. Consecutive in-place commits within the same second create distinct backups
    monkeypatch.undo()
    stamps = iter([datetime(2026, 1, 1, 12, 0, 0, 100), datetime(2026, 1, 1, 12, 0, 0, 200)])

    class _FakeDateTime:
        @staticmethod
        def now() -> datetime:
            return next(stamps)

    monkeypatch.setattr("korg_pa.editor.datetime", _FakeDateTime)
    commit_edit_session(base_dir, [RenameStyleOp("USER01.STY", 0, "FirstEdit")], base_dir)
    commit_edit_session(base_dir, [RenameStyleOp("USER01.STY", 0, "SecondEdit")], base_dir)

    backups = sorted(p.name for p in tmp_path.glob("BASE_EDIT.SET.backup_*"))
    assert len(backups) == 2
    assert backups[0] != backups[1]
    assert SetDependencyGraph(base_dir).styles[0].name == "SecondEdit"


# ---------------------------------------------------------------------------
# #8: pack_pcm_banks 256-sample bank split and 99*256 limit
# ---------------------------------------------------------------------------
def test_pack_pcm_banks_splits_over_256_samples_and_enforces_max_cap() -> None:
    tiny = _make_pcm(1, "T", b"\x00\x01")
    banks = pack_pcm_banks([tiny] * 257)
    assert [name for name, _ in banks] == ["RAM01.PCM", "RAM02.PCM"]

    kf1 = parse_korf_file_bytes(banks[0][1])
    kf2 = parse_korf_file_bytes(banks[1][1])
    assert len(kf1.toc_entries) == 256
    assert kf1.toc_entries[-1].slot_index == 255
    assert len(kf2.toc_entries) == 1
    assert kf2.toc_entries[0].slot_index == 0

    max_allowed = PA600_MAX_PCM_BANKS * PA600_MAX_PCM_SAMPLES_PER_BANK
    with pytest.raises(PcmLimitExceededError):
        pack_pcm_banks([tiny] * (max_allowed + 1))


def parse_korf_file_bytes(raw: bytes):
    from korg_pa.korf import parse_korf_bytes

    return parse_korf_bytes(raw)


# ---------------------------------------------------------------------------
# #11: inspect_set ignores non-Korg files & lowercase folders; ROM-only graph
# ---------------------------------------------------------------------------
def test_inspect_set_ignores_non_korg_files_and_loads_rom_only_graph(tmp_path: Path) -> None:
    set_dir = _write_synthetic_set(
        tmp_path / "ROM_ONLY.SET",
        kmp=None,  # No MULTISMP/RAM.KMP
        styles={"user01.sty": [("RomSty", 0, _build_perf_v1_payload(is_style=True))]},
        style_dir_name="style",  # Lowercase folder name
    )
    (set_dir / "notes.txt").write_text("not a korf file", encoding="utf-8")
    (set_dir / "style" / "readme.txt").write_text("also not korf", encoding="utf-8")
    (set_dir / "extra").mkdir()
    (set_dir / "extra" / "junk.bin").write_bytes(b"\x00\x01\x02\x03")

    summary = inspect_set(set_dir)
    assert summary.style_count == 1
    assert "STYLE" in summary.files_by_folder

    g = SetDependencyGraph(set_dir)
    assert g.kmp.samples == []
    assert len(g.styles) == 1
    assert g.styles[0].name == "RomSty"


# ---------------------------------------------------------------------------
# Minor (oc31): truncated trailing literals in M2 / M3 / M4 raise Oc31Error
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["M2_short", "M2_checksum", "M3_short", "M3_checksum", "M4_short", "M4_checksum"])
def test_decompress_oc3x_rejects_truncated_trailing_literals(mode: str) -> None:
    # Initial 1-byte literal 'A' via opcode 0x01 len=1
    base = bytearray(b"OC31" + struct.pack("<I", 4) + b"\x01\x00\x01A")
    if mode == "M2_short":
        # M2 (0x40): mlen=3, b1=0x03 -> dist=1, tlit=3, but only 1 literal byte before checksum
        payload = bytes(base + b"\x40\x03X\x00")
    elif mode == "M2_checksum":
        # M2 (0x40): mlen=3, b1=0x01 -> dist=1, tlit=1, 0 literal bytes before checksum byte
        payload = bytes(base + b"\x40\x01\x00")
    elif mode == "M3_short":
        # M3 (0x22): mlen=4, b1=0x00, b2=0x03 -> dist=1, tlit=3, only 1 literal byte before checksum
        payload = bytes(base + b"\x22\x00\x03X\x00")
    elif mode == "M3_checksum":
        # M3 (0x22): mlen=4, b1=0x00, b2=0x01 -> dist=1, tlit=1, 0 literal bytes before checksum
        payload = bytes(base + b"\x22\x00\x01\x00")
    elif mode == "M4_short":
        # Expand output to 16385 bytes via M3 (m=1 -> uint16 BE 16384 = 0x4000, dist=1, tlit=0)
        base.extend(b"\x21\x40\x00\x00\x00")
        # M4 (0x12): mlen=4, b1=0x00, b2=0x03 -> dist=16385, tlit=3, only 1 literal byte before checksum
        payload = bytes(base + b"\x12\x00\x03X\x00")
    else:
        base.extend(b"\x21\x40\x00\x00\x00")
        # M4 (0x12): mlen=4, b1=0x00, b2=0x01 -> dist=16385, tlit=1, 0 literal bytes before checksum
        payload = bytes(base + b"\x12\x00\x01\x00")

    with pytest.raises(Oc31Error):
        decompress_oc3x(payload)
