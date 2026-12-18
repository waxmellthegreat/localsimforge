import json
from pathlib import Path

from app.bonus_roll import boss_item_levels, summarize

SEASON = json.loads((Path(__file__).parents[1] / "app" / "season.json").read_text())
CFG, TRACKS = SEASON["bonus_roll"], SEASON["track_item_levels"]


def test_item_levels_per_difficulty():
    assert boss_item_levels(CFG, TRACKS, "raid", "Sszorak") == [("Normal", 298), ("Heroic", 311), ("Mythic", 324)]
    assert boss_item_levels(CFG, TRACKS, "raid", "Ula'tek")[-1] == ("Mythic", 344)      # override
    assert boss_item_levels(CFG, TRACKS, "raid", "Someone New")[0] == ("Normal", 292)   # default rank 1
    assert boss_item_levels(CFG, TRACKS, "dungeon", "Zul'jan") == [("Mythic+ 10+", 311)]


def test_expected_value_counts_non_upgrades_as_zero():
    s = summarize({1: 1000.0, 2: -500.0, 3: 200.0, 4: None})     # 4 crashed: left out
    assert s["n"] == 3 and abs(s["mean"] - 400.0) < 1e-9 and abs(s["p_upgrade"] - 2 / 3) < 1e-9
    assert summarize({})["n"] == 0
