"""If simc crashes on one item, the run drops that item and finishes."""
import re
from pathlib import Path

import pytest

from app import jobs
from app.addon_parser import parse_addon_string
from app.profile_builder import SimOptions, generate_combinations
from app.runner import SimcError, SimcRun

ADDON = (Path(__file__).parent / "fixtures" / "fire_mage_addon.txt").read_text()


class FakeRunner:
    """Pretends to be simc: crashes if the poison item is in the input, else returns fake DPS."""
    def __init__(self, poison: str):
        self.poison, self.calls = poison, 0

    def run(self, text):
        self.calls += 1
        if self.poison in text:
            raise SimcError("simc crashed (segmentation fault)", "SimulationCraft ...")
        names = sorted(set(re.findall(r"^profileset\.(\w+)\+=", text, re.M)))
        report = {"sim": {"options": {}, "statistics": {}, "players": [
            {"name": "Andy", "specialization": "Fire Mage", "collected_data": {"dps": {"mean": 1000.0}}}],
            "profilesets": {"results": [{"name": n, "mean": 1000.0 + i, "mean_error": 1.0} for i, n in enumerate(names)]}}}
        return SimcRun(report, 0.1, "")


def test_crashing_item_is_left_out():
    char = parse_addon_string(ADDON)
    combos = generate_combinations(char)
    poison = "id=271874,bonus_id=13335/13668/13846/13848,ilevel=350"   # the 350 bag helm
    runner = FakeRunner(poison)
    crashed = set()
    baseline, latest, _, _ = jobs._staged_run(char, SimOptions(), combos, [(1.0, None)], runner, crashed)
    bad = {c.name for c in combos if any(poison in it.spec for it in c.changes.values())}
    assert crashed == bad and bad
    assert set(latest) == {c.name for c in combos} - bad
    assert runner.calls < 2 * len(bad) * 10   # found by halving, not one sim per set


def test_crash_without_a_culprit_is_reported():
    char = parse_addon_string(ADDON)
    runner = FakeRunner("mage=")      # the baseline itself crashes
    with pytest.raises(SimcError):
        jobs._staged_run(char, SimOptions(), generate_combinations(char)[:4], [(1.0, None)], runner, set())
