from pathlib import Path

import pytest

from app.addon_parser import AddonParseError, parse_addon_string
from app.profile_builder import (
    SimOptions,
    TooManyCombinations,
    build_profileset_sim,
    build_quick_sim,
    generate_combinations,
)

ADDON = (Path(__file__).parent / "fixtures" / "fire_mage_addon.txt").read_text()


def test_parses_character_and_gear():
    c = parse_addon_string(ADDON)
    assert (c.class_key, c.name, c.spec) == ("mage", "Andy", "fire")
    assert len(c.equipped) == 16
    assert len(c.bag_items) == 5 and len(c.vault_items) == 2
    helm = c.bag_items[0]
    assert (helm.slot, helm.name, helm.ilevel, helm.item_id) == ("head", "Venomkeeper's Horrific Cowl", 350, 271874)
    # Commented saved-loadout talents must not override the real talents line.
    assert sum(1 for l in c.lines if l.startswith("talents=")) == 1


@pytest.mark.parametrize("evil", [
    "output=/etc/passwd",
    "html=/srv/app/index.html",
    "json2=/tmp/x.json",
    "save=/tmp/x.simc",
    "input=/etc/shadow",
    "head=,id=1;rm -rf /",
    'mage="$(whoami)"',
])
def test_rejects_dangerous_lines(evil):
    with pytest.raises(AddonParseError):
        parse_addon_string(ADDON + "\n" + evil + "\n")


def test_requires_character():
    with pytest.raises(AddonParseError):
        parse_addon_string("head=,id=1\n")


def test_quick_sim_input_contains_only_safe_lines():
    text = build_quick_sim(parse_addon_string(ADDON), SimOptions())
    assert 'mage="Andy"' in text and "checksum" not in text
    assert "json2" not in text  # the runner adds output paths itself


def test_top_gear_combinations():
    c = parse_addon_string(ADDON)
    combos = generate_combinations(c)
    # head 2, back 3, rings C(4,2)=6, trinkets C(4,2)-1=5 (the two flasks share an id)
    # = 180; minus 24 sets holding both vault items; minus the equipped set.
    assert len(combos) == 2 * 3 * 6 * 5 - 2 * 1 * 6 * 2 - 1
    for combo in combos:
        assert sum(it.source == "vault" for it in combo.gear.values()) <= 1
        ids = [combo.gear[s].item_id for s in ("trinket1", "trinket2")]
        assert ids[0] != ids[1]
        assert combo.changes


def test_enchant_copied_to_bag_items():
    c = parse_addon_string(ADDON)
    combos = generate_combinations(c)
    ring_changes = [it for cb in combos for s, it in cb.changes.items() if s.startswith("finger")]
    assert ring_changes and all("enchant_id=7967" in it.spec for it in ring_changes)


def test_include_filter_and_limit():
    c = parse_addon_string(ADDON)
    helm_key = c.bag_items[0].key
    combos = generate_combinations(c, include_keys={helm_key})
    assert len(combos) == 1 and list(combos[0].changes) == ["head"]
    with pytest.raises(TooManyCombinations):
        generate_combinations(c, max_combinations=10)


def test_profileset_lines():
    c = parse_addon_string(ADDON)
    combos = generate_combinations(c)[:3]
    text = build_profileset_sim(c, SimOptions(), combos, 1.0)
    assert "target_error=1.0" in text
    assert text.count("profileset.tg00001+=") == len(combos[0].changes)


def test_profileset_sims_request_stats():
    c = parse_addon_string(ADDON)
    text = build_profileset_sim(c, SimOptions(), generate_combinations(c)[:1], 1.0)
    assert "profileset_output_data=stats" in text


def test_normalize_stats_converts_to_percent():
    from app.result_parser import normalize_stats
    st = normalize_stats({"intellect": 3843.0}, {"crit_rating": 186.0, "crit_pct": 0.11, "haste_pct": 0.3})
    assert st["primary"]["intellect"] == 3843.0
    assert st["secondary"]["crit"] == {"rating": 186.0, "pct": 11.0}
    assert round(st["secondary"]["haste"]["pct"], 6) == 30.0 and st["secondary"]["mastery"]["pct"] is None
