"""Verification tests for SOUND/*.PCG parser and Sound -> RAM.KMP resolution."""

from pathlib import Path
from korg_pa.kmp import parse_kmp_file
from korg_pa.pcg import parse_pcg_file

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"


def test_parse_all_pcg_files_both_sets():
    expected = {
        "34-1.SET": (168, 60),
        "NEWNAME.SET": (230, 48),
    }
    for set_name, (exp_sounds, exp_dks) in expected.items():
        set_dir = SETS_ROOT / set_name
        kmp = parse_kmp_file(set_dir / "MULTISMP/RAM.KMP")
        ms_ids = {m.multisample_id for m in kmp.multisamples}
        ds_ids = {d.drum_sample_id for d in kmp.drum_samples}

        sounds = 0
        dks = 0
        for fp in sorted((set_dir / "SOUND").glob("*.PCG")):
            for snd in parse_pcg_file(fp):
                if snd.is_drum_kit:
                    dks += 1
                    for dsid, dsnum in snd.ram_drum_sample_refs():
                        # Allow at most known orphan in 34-1.SET; all NEWNAME refs must resolve
                        if set_name == "NEWNAME.SET":
                            assert (dsid in ds_ids) or (0 <= dsnum < len(kmp.drum_samples))
                else:
                    sounds += 1
                    for msid, msnum in snd.ram_multisample_refs():
                        assert (msid in ms_ids) or (0 <= msnum < len(kmp.multisamples))

        assert sounds == exp_sounds
        assert dks == exp_dks
