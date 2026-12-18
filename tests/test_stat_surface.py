from pathlib import Path

import pytest

from app import stat_surface as S
from app.addon_parser import parse_addon_string
from app.profile_builder import SimOptions, build_profileset_sim

ADDON = (Path(__file__).parent / "fixtures" / "real_export_fire_mage.txt").read_text()


def test_gear_totals_from_saved_profile():
    saved = "# Gear Summary\n# gear_ilvl=334.75\n# gear_crit_rating=338\n# gear_haste_rating=1335\n" \
            "# gear_mastery_rating=1202\n# gear_versatility_rating=252\n# gear_avoidance_rating=167\n"
    assert S.parse_gear_totals(saved) == {"crit": 338, "haste": 1335, "mastery": 1202, "versatility": 252}


def test_grid_covers_every_split_and_keeps_budget():
    pts = S.grid(3127, "versatility", 0, 10)
    assert len(pts) == S.point_count(10) == 66
    for p in pts:
        assert sum(p["pct"].values()) == 100 and set(p["pct"]) == {"crit", "haste", "mastery"}
        assert p["ratings"]["versatility"] == 0
        assert abs(sum(p["ratings"].values()) - 3127) <= 2          # rounding
    corners = [p for p in pts if 100 in p["pct"].values()]
    assert len(corners) == 3


def test_grid_validation():
    with pytest.raises(S.StatSurfaceError):
        S.grid(3127, "agility", 0, 10)
    with pytest.raises(S.StatSurfaceError):
        S.grid(3127, "haste", 0, 7)
    with pytest.raises(S.StatSurfaceError):
        S.grid(3127, "haste", 3127, 10)


def test_profilesets_override_all_four_stats():
    char = parse_addon_string(ADDON)
    combos = S.combinations(S.grid(3127, "versatility", 100, 20))
    text = build_profileset_sim(char, SimOptions(), combos[:1], 1.0)
    for stat in S.STATS:
        assert f"profileset.{combos[0].name}+=gear_{stat}_rating=" in text
    assert f"profileset.{combos[0].name}+=gear_versatility_rating=100" in text
    assert "save_gear" not in S.measure_input(char)      # the runner adds output paths itself


def test_stats_api_validation(monkeypatch):
    import fakeredis
    from fastapi.testclient import TestClient
    from rq import Queue
    import app.main as main
    r = fakeredis.FakeRedis()
    monkeypatch.setattr(main, "redis", r)
    monkeypatch.setattr(main, "queue", Queue("sims", connection=r))
    c = TestClient(main.app)
    ok = c.post("/sims/stats", json={"addon": ADDON, "hold": "versatility", "hold_value": 0, "step": 10})
    assert ok.status_code == 202 and ok.json()["points"] == 66
    assert c.post("/sims/stats", json={"addon": ADDON, "hold": "speed", "step": 10}).status_code == 422
    assert c.post("/sims/stats", json={"addon": ADDON, "step": 3}).status_code == 422   # must divide 100
