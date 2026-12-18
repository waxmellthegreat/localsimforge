"""simc update check (gui/updates.py); GitHub's compare reply is a saved sample of real commits."""
import json
from pathlib import Path

from gui import updates as U

SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "github_compare_sample.json").read_text())


def test_relevance():
    assert U.relevance("[Mage] Fix last tick of OPM Missiles", "mage") == "class"
    assert U.relevance("[Fire] Combustion tweak", "mage") == "class"                  # spec tag
    assert U.relevance("[Death Knight] Fix tier value", "deathknight") == "class"     # two-word class
    assert U.relevance("[Outlaw] Blade Flurry", "rogue") == "class"
    assert U.relevance("[Outlaw] Blade Flurry", "mage") == ""
    assert U.relevance("[live] Game data update (Build 71423)", "mage") == "general"
    assert U.relevance("[test] Game data update (Build 71509)", "mage") == ""         # PTR only
    assert U.relevance("Unify MACOS compilation", "mage") == ""


def test_summary_and_status_line():
    s = U.summarize(SAMPLE, "mage")
    assert s["behind"] == 34 and s["class_commits"] == 1 and s["general_commits"] == 3
    assert s["head"] == SAMPLE["commits"][-1]["sha"]               # newest first
    line = U.describe({"pinned": True, "base": SAMPLE["base_commit"]["sha"], **s}, "Mage")
    assert "34 new commits (1 Mage, 3 game data)" in line


def test_up_to_date_and_unpinned():
    s = U.summarize({"ahead_by": 0, "commits": [], "base_commit": {}}, "mage")
    assert U.describe({"pinned": True, "base": "a" * 40, **s}, "Mage").endswith("up to date")
    assert U.check("midnight", "mage") == {"pinned": False}            # branch name: no fixed commit
    assert "unknown" in U.describe({"pinned": False})
