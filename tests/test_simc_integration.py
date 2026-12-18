"""Runs real sims. Skipped unless SIMC_PATH points at a simc binary."""
import os
from pathlib import Path

import pytest

from app.addon_parser import parse_addon_string
from app.profile_builder import SimOptions, build_quick_sim
from app.result_parser import parse_player_summary
from app.runner import LocalRunner, SimcError

SIMC = os.environ.get("SIMC_PATH")
pytestmark = pytest.mark.skipif(not SIMC or not Path(SIMC).exists(), reason="SIMC_PATH not set")
ADDON = (Path(__file__).parent / "fixtures" / "fire_mage_addon.txt").read_text()


def test_quick_sim_runs():
    char = parse_addon_string(ADDON)
    run = LocalRunner(SIMC, threads=2).run(build_quick_sim(char, SimOptions(target_error=1.0)))
    s = parse_player_summary(run.report)
    assert s["dps"]["mean"] > 0 and s["abilities"] and s["simc"]["version"]


def test_simc_failure_is_reported():
    with pytest.raises(SimcError):
        LocalRunner(SIMC, threads=1).run("not_a_real_option=1\n")
