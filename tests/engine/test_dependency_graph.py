"""Verification tests for Performance/STS parser and full Style-to-PCM dependency graph."""

from pathlib import Path
import pytest
from korg_pa.dependency_graph import SetDependencyGraph

SETS_ROOT = Path(__file__).resolve().parents[2] / "sets"


@pytest.mark.slow
def test_dependency_graph_both_sets():
    for set_name, exp_styles, exp_prfs in [
        ("34-1.SET", 514, 285),
        ("NEWNAME.SET", 580, 273),
    ]:
        g = SetDependencyGraph(SETS_ROOT / set_name)
        assert len(g.styles) == exp_styles
        assert len(g.performances) == exp_prfs

        # Verify we can trace all 3 categories of Styles in both SETs
        found_rom = False
        found_user_snd = False
        found_user_dk_pcm = False

        for st in g.styles:
            deps = g.resolve_performance_dependencies(st)
            if not deps.user_sounds and not deps.user_drumkits:
                found_rom = True
            if deps.user_sounds and deps.pcm_samples:
                found_user_snd = True
            if deps.user_drumkits and deps.pcm_samples:
                found_user_dk_pcm = True
            if found_rom and found_user_snd and found_user_dk_pcm:
                break

        assert found_rom, f"Expected at least one ROM-only style in {set_name}"
        assert found_user_snd, f"Expected at least one User Sound + PCM style in {set_name}"
        assert found_user_dk_pcm, f"Expected at least one User DrumKit + PCM style in {set_name}"
