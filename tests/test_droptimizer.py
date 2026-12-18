"""Droptimizer: Blizzard API client (faked) and which drops get simmed where."""
import json
from pathlib import Path

import pytest

from app import blizzard, item_data
from app.addon_parser import parse_addon_string
from app.droptimizer import build_combinations, collect_drops
from app.profile_builder import SimOptions, build_profileset_sim

FIX = Path(__file__).parent / "fixtures"
REAL = (FIX / "real_export_fire_mage.txt").read_text()

# Shaped like the Game Data API's journal responses; item ids are real ones from the fixture table.
FAKE = {
    "/data/wow/journal-instance/index": {"instances": [
        {"id": 900, "name": "The Venomous Abyss"},          # an older namesake
        {"id": 1310, "name": "The Venomous Abyss"},
        {"id": 1320, "name": "Altar of Fangs"},
        {"id": 500, "name": "King’s Rest"},                  # curly apostrophe
    ]},
    "/data/wow/journal-instance/1310": {"id": 1310, "name": "The Venomous Abyss",
        "encounters": [{"id": 1, "name": "Nek'zali the Soulcoiler"}, {"id": 2, "name": "Ula'tek"}]},
    "/data/wow/journal-instance/1320": {"id": 1320, "name": "Altar of Fangs",
        "encounters": [{"id": 3, "name": "Zul'jan"}, {"id": 4, "name": "Fang Keeper"}]},
    "/data/wow/journal-instance/500": {"id": 500, "name": "King's Rest", "encounters": []},
    "/data/wow/journal-encounter/1": {"items": [
        {"id": 1, "item": {"id": 271092, "name": "Jan'thrazet, the Soul Fang"}},   # 1H int dagger
        {"id": 2, "item": {"id": 272272, "name": "Harrowed Partisan"}},            # agi polearm
        {"id": 3, "item": {"id": 281236, "name": "Chestwrap of Palpable Terror"}}, # leather
    ]},
    "/data/wow/journal-encounter/2": {"items": [
        {"id": 4, "item": {"id": 245770, "name": "Aln'hara Cane"}},                # 2H int staff
        {"id": 5, "item": {"id": 281215, "name": "Twisted Horror's Tendril"}},     # trinket
        {"id": 6, "item": {"id": 99999999, "name": "Tier Token"}},                 # not gear
        {"id": 12, "item": {"id": 270910, "name": "Venomwoven Idol"}},             # cloth tier token
    ]},
    "/data/wow/item/270910": {"id": 270910, "name": "Venomwoven Idol", "preview_item": {
        "spells": [{"description": "Create a soulbound Head item appropriate for your class."}]}},
    "/data/wow/journal-encounter/3": {"items": [
        {"id": 7, "item": {"id": 272276, "name": "Wailing Bulwark"}},              # shield
        {"id": 8, "item": {"id": 272275, "name": "Soulsinger's Horn"}},            # off-hand
        {"id": 9, "item": {"id": 281029, "name": "Band of the Swarmcaller"}},      # ring, already worn in finger1
    ]},
    "/data/wow/journal-encounter/4": {"items": [
        {"id": 10, "item": {"id": 268243, "name": "Grasps of the Eternal Shadow"}},  # cloth hands
        {"id": 11, "item": {"id": 271564, "name": "Crown of the Primal Leywarden"}}, # already a tier piece
    ]},
}


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SIMC_ITEM_DATA", str(FIX / "item_types_sample.json"))
    monkeypatch.setenv("SIMC_TIER_SETS", str(FIX / "tier_sets_sample.json"))
    item_data._tier_table.cache_clear()
    monkeypatch.setenv("BLIZZARD_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("BLIZZARD_CLIENT_ID", "id")
    monkeypatch.setenv("BLIZZARD_CLIENT_SECRET", "secret")
    item_data._table.cache_clear()
    calls = []

    def fake_http(req):
        calls.append(req.full_url)
        if req.full_url == blizzard.TOKEN_URL:
            assert req.get_header("Authorization").startswith("Basic ")
            return {"access_token": "tok", "expires_in": 86399}
        assert req.get_header("Authorization") == "Bearer tok"
        path = req.full_url.split(".com", 1)[1].split("?")[0]
        assert "namespace=static-us" in req.full_url
        if path not in FAKE:
            raise blizzard.BlizzardError(f"Blizzard API returned HTTP 404 for {path}", 404)
        return FAKE[path]

    monkeypatch.setattr(blizzard, "_http", fake_http)
    blizzard._token.clear()
    yield calls
    item_data._table.cache_clear()


def test_season_sources_matches_names_and_caches(env):
    data = blizzard.season_sources("us")
    names = [s["name"] for s in data["sources"]]
    assert names == ["The Venomous Abyss", "Altar of Fangs", "King's Rest"]
    assert data["sources"][0]["id"] == 1310            # newest namesake wins
    assert "Murder Row" in data["missing"]
    assert data["item_levels"] and data["default_item_level"]
    assert data["tier"] == "MID2"                      # needed for catalyst conversions
    n = len(env)
    blizzard.season_sources("us")
    assert len(env) == n                               # second call served from cache


def drops_by_name(encounters=None):
    char = parse_addon_string(REAL)
    data = blizzard.season_sources("us")
    pieces = item_data.tier_pieces(char.class_key, data["tier"])
    return char, {d.name: d for d in collect_drops(char, data["sources"], encounters, pieces)}


def test_which_drops_are_simmed():
    _, d = drops_by_name()
    assert d["Jan'thrazet, the Soul Fang"].slots == ["main_hand"]
    assert d["Aln'hara Cane"].slots == ["main_hand"]
    assert d["Twisted Horror's Tendril"].slots == ["trinket1", "trinket2"]
    assert d["Soulsinger's Horn"].slots == ["off_hand"]
    assert "agility" in d["Harrowed Partisan"].skip
    assert d["Chestwrap of Palpable Terror"].skip.startswith("leather")
    assert d["Wailing Bulwark"].skip == "can't use shields"
    assert d["Tier Token"].skip.startswith("not equippable")


def test_boss_filter():
    _, d = drops_by_name({2})
    assert set(d) == {"Aln'hara Cane", "Twisted Horror's Tendril", "Tier Token", "Venomwoven Idol"}


def test_combinations_and_profilesets():
    char, d = drops_by_name()
    combos, meta = build_combinations(char, list(d.values()), 318)
    by = {(meta[c.name][0].name, meta[c.name][1]): c for c in combos}
    # ring already worn in finger1 is only tried in finger1
    assert ("Band of the Swarmcaller", "finger1") in by and ("Band of the Swarmcaller", "finger2") not in by
    cane = by[("Aln'hara Cane", "main_hand")]
    assert cane.changes["off_hand"].spec == ""                 # two-hander empties the off hand
    jan = by[("Jan'thrazet, the Soul Fang", "main_hand")]
    assert jan.changes["main_hand"].spec.startswith(",id=271092,ilevel=318")
    assert "enchant_id=8039" in jan.changes["main_hand"].spec   # borrowed from equipped weapon
    text = build_profileset_sim(char, SimOptions(), [cane], 1.0)
    assert f"profileset.{cane.name}+=main_hand=,id=245770,ilevel=318" in text
    assert f"profileset.{cane.name}+=off_hand=\n" in text


def test_missing_credentials(monkeypatch):
    monkeypatch.delenv("BLIZZARD_CLIENT_SECRET")
    blizzard._token.clear()
    with pytest.raises(blizzard.BlizzardError, match="credentials"):
        blizzard.season_sources("us", refresh=True)


def test_tier_pieces_for_mage():
    pieces = item_data.tier_pieces("mage", "MID2")
    assert {s: p["id"] for s, p in pieces.items()} == {
        "head": 271564, "shoulder": 271562, "chest": 271567, "hands": 271565, "legs": 271563}
    assert item_data.tier_pieces("mage", "OLD1") == {} and item_data.tier_pieces("rogue", "MID2") == {}


def test_catalyzed_versions():
    char, d = drops_by_name({4, 1})
    pieces = item_data.tier_pieces("mage", "MID2")
    plain, _ = build_combinations(char, list(d.values()), 318)
    combos, meta = build_combinations(char, list(d.values()), 318, pieces)
    cat = [(c, meta[c.name]) for c in combos if meta[c.name][2]]
    # only the gloves get a catalyzed twin: the crown already is tier, Jan'thrazet isn't a tier slot
    assert len(combos) == len(plain) + 1 and len(cat) == 1
    c, (drop, slot, piece) = cat[0]
    assert drop.name == "Grasps of the Eternal Shadow" and slot == "hands"
    assert c.changes["hands"].spec.startswith(",id=271565,ilevel=318,redirected_base_stats=268243")
    assert "catalyzed Grasps" in c.changes["hands"].name


def test_catalyst_through_the_real_loader():
    """Same path the job takes: season_sources() -> tier -> tier pieces -> catalyzed combos."""
    char = parse_addon_string(REAL)
    season = blizzard.season_sources("us")
    pieces = item_data.tier_pieces(char.class_key, season.get("tier"))
    drops = collect_drops(char, season["sources"], {4})
    combos, meta = build_combinations(char, drops, 334, pieces)
    assert any(m[2] for m in meta.values()), "no catalyzed versions were built"


def test_tier_token_becomes_tier_piece():
    data = blizzard.season_sources("us")
    assert data["tokens"] == 1
    char, d = drops_by_name({2})
    idol = d["Venomwoven Idol"]
    assert idol.skip is None and idol.slots == ["head"] and idol.as_item == 271564
    combos, meta = build_combinations(char, [idol], 334, item_data.tier_pieces("mage", "MID2"))
    assert len(combos) == 1                                  # no catalyzed twin: it is tier already
    assert combos[0].changes["head"].spec.startswith(",id=271564,ilevel=334")
    assert "Venomwoven Idol → Crown of the Primal Leywarden" == combos[0].changes["head"].name


def test_token_for_other_armor_is_skipped():
    from app.blizzard import parse_token
    from app.droptimizer import classify
    char = parse_addon_string(REAL)
    tok = parse_token({"name": "Venomforged Icon", "description": "Create a soulbound Chest item appropriate for your class"})
    d = classify(char, 270929, "Venomforged Icon", "Raid", "Boss", tok, item_data.tier_pieces("mage", "MID2"))
    assert d.skip == "tier token for other classes"


def test_bonus_roll_plan():
    from app import jobs
    char = parse_addon_string(REAL)
    season = blizzard.season_sources("us")
    season = {**season, **{k: blizzard.load_season()[k] for k in ("bonus_roll", "track_item_levels")}}
    combos, meta, pools = jobs.plan_bonus_rolls(char, season, {2}, catalyst=False)
    assert [p["difficulty"] for p in pools] == ["Normal", "Heroic", "Mythic"]
    names = {p["items"][k].name for p in pools for k in p["items"]}
    assert "Venomwoven Idol" in names and "Tier Token" not in names         # token counts, junk doesn't
    assert {c.changes[s].ilevel for c in combos for s in c.changes} - {None} == {p["ilevel"] for p in pools}
    assert len({c.name for c in combos}) == len(combos)                       # unique profileset names
