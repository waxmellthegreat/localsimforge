"""A real /simc export (12.1.7 addon) and the item rules that depend on simc's item data."""
from pathlib import Path

import pytest

from app import item_data
from app.addon_parser import parse_addon_string
from app.profile_builder import TooManyCombinations, build_profileset_sim, generate_combinations, SimOptions

FIX = Path(__file__).parent / "fixtures"
REAL = (FIX / "real_export_fire_mage.txt").read_text()


@pytest.fixture(autouse=True)
def item_table(monkeypatch):
    monkeypatch.setenv("SIMC_ITEM_DATA", str(FIX / "item_types_sample.json"))
    item_data._table.cache_clear()
    yield
    item_data._table.cache_clear()


def test_real_export_parses():
    c = parse_addon_string(REAL)
    assert (c.name, c.class_key, c.spec) == ("Icmage", "mage", "fire")
    assert any(l.startswith("omnium_talents=136821:1/") for l in c.lines)
    assert len(c.equipped) == 16 and len(c.bag_items) == 23 and not c.vault_items
    assert c.equipped["head"].name == "Crown of the Primal Leywarden" and c.equipped["head"].ilevel == 334
    assert sum(l.startswith("talents=") for l in c.lines) == 1   # saved loadouts stay commented


def test_unusable_items_are_skipped():
    c = parse_addon_string(REAL)
    reasons = {i.name: item_data.unusable_reason(i.item_id, "mage") for i in c.bag_items}
    assert reasons["Wailing Bulwark"] == "can't use shields"
    assert reasons["Chestwrap of Palpable Terror"].startswith("leather")
    assert reasons["Masterwork Sin'dorei Amulet"] is None
    skipped = {i.key for i in c.bag_items if reasons[i.name]}
    combos = generate_combinations(c, include_keys=skipped)
    assert combos == []   # only unusable items selected -> nothing to compare


def test_two_handers_empty_the_off_hand():
    c = parse_addon_string(REAL)
    weapons = {i.key for i in c.bag_items if i.group in ("main_hand", "off_hand")}
    combos = generate_combinations(c, include_keys=weapons)
    assert len(combos) == 18
    by_main = {}
    for cb in combos:
        off = cb.gear.get("off_hand")
        by_main.setdefault(cb.gear["main_hand"].name, set()).add(off and (off.name, off.ilevel))
    for two_hander in ("Harrowed Partisan", "Aln'hara Cane", "Spiritbound Focus"):
        assert by_main[two_hander] == {None}
    assert len(by_main["Spirit-Reaver"]) == 3   # one-hander: equipped lantern + two horns
    cane = next(cb for cb in combos if cb.gear["main_hand"].name == "Aln'hara Cane")
    text = build_profileset_sim(c, SimOptions(), [cane], 1.0)
    assert f"profileset.{cane.name}+=off_hand=\n" in text


def test_full_bag_needs_a_selection():
    with pytest.raises(TooManyCombinations):
        generate_combinations(parse_addon_string(REAL))


def test_without_item_data_falls_back(monkeypatch):
    monkeypatch.setenv("SIMC_ITEM_DATA", "/nonexistent")
    item_data._table.cache_clear()
    c = parse_addon_string(REAL)
    weapons = {i.key for i in c.bag_items if i.group in ("main_hand", "off_hand")}
    combos = generate_combinations(c, include_keys=weapons)
    assert all("off_hand" in cb.gear for cb in combos)   # old behaviour: pair everything
