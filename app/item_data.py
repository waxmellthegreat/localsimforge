"""Item facts that simc itself doesn't enforce: two-handers, armor types, shields.

The table comes from simc's own item data (scripts/extract_item_data.py, run in
the Docker build). If it's missing, these checks are skipped and Top Gear falls
back to treating every weapon as one-handed.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

# Inventory types (simc / WoW InventoryType)
INV_TWO_HAND = 17
INV_RANGED = 15        # bows, guns
INV_RANGED_RIGHT = 26  # crossbows, wands
INV_SHIELD = 14
TWO_HANDED_INV = {INV_TWO_HAND, INV_RANGED, INV_RANGED_RIGHT}
ARMOR_INV = {1, 3, 5, 6, 7, 8, 9, 10, 20}   # head, shoulder, chest, waist, legs, feet, wrist, hands, robe

ITEM_CLASS_ARMOR = 4
ARMOR_SUBCLASS = {1: "cloth", 2: "leather", 3: "mail", 4: "plate"}
SUBCLASS_SHIELD = 6

CLASS_ARMOR = {
    "mage": "cloth", "priest": "cloth", "warlock": "cloth",
    "druid": "leather", "monk": "leather", "rogue": "leather", "demonhunter": "leather",
    "hunter": "mail", "shaman": "mail", "evoker": "mail",
    "deathknight": "plate", "paladin": "plate", "warrior": "plate",
}
SHIELD_CLASSES = {"paladin", "shaman", "warrior"}

AGI, STR, INT = 1, 2, 4
CLASS_PRIMARY = {
    "mage": INT, "priest": INT, "warlock": INT, "evoker": INT,
    "rogue": AGI, "hunter": AGI, "demonhunter": AGI,
    "warrior": STR, "deathknight": STR,
}
SPEC_PRIMARY = {
    ("druid", "balance"): INT, ("druid", "restoration"): INT,
    ("druid", "feral"): AGI, ("druid", "guardian"): AGI,
    ("paladin", "holy"): INT, ("paladin", "protection"): STR, ("paladin", "retribution"): STR,
    ("shaman", "elemental"): INT, ("shaman", "restoration"): INT, ("shaman", "enhancement"): AGI,
    ("monk", "mistweaver"): INT, ("monk", "windwalker"): AGI, ("monk", "brewmaster"): AGI,
}
STAT_NAME = {AGI: "agility", STR: "strength", INT: "intellect"}


def spec_primary(class_key: str, spec: str | None) -> int | None:
    return SPEC_PRIMARY.get((class_key, spec or "")) or CLASS_PRIMARY.get(class_key)


def wrong_main_stat(item_id: int | None, class_key: str, spec: str | None) -> str | None:
    """Reason text if the item has main stats but none of them are this spec's, else None."""
    mask = primary_mask(item_id)
    want = spec_primary(class_key, spec)
    if not mask or not want or mask & want:
        return None
    names = "/".join(STAT_NAME[b] for b in (AGI, STR, INT) if mask & b)
    return f"{names} item (you use {STAT_NAME[want]})"


@lru_cache(maxsize=1)
def _table() -> dict[str, list[int]] | None:
    path = os.environ.get("SIMC_ITEM_DATA", "/opt/simc/item_data.json")
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def available() -> bool:
    return _table() is not None


def info(item_id: int | None) -> tuple[int, int, int] | None:
    t = _table()
    if t is None or item_id is None:
        return None
    row = t.get(str(item_id))
    return tuple(row[:3]) if row else None


def primary_mask(item_id: int | None) -> int | None:
    """Bit mask of the item's main stats (1 agi, 2 str, 4 int; 0 none), None if unknown."""
    t = _table()
    if t is None or item_id is None:
        return None
    row = t.get(str(item_id))
    if not row:
        return None
    return row[3] if len(row) > 3 else None


def is_two_handed(item_id: int | None, class_key: str = "", spec: str | None = None) -> bool | None:
    """True/False, or None when unknown. Fury warriors (Titan's Grip) can pair two-handers."""
    i = info(item_id)
    if i is None:
        return None
    if class_key == "warrior" and spec == "fury" and i[0] == INV_TWO_HAND:
        return False
    return i[0] in TWO_HANDED_INV


def unusable_reason(item_id: int | None, class_key: str) -> str | None:
    """Why this class can't wear the item, or None if it can (or we don't know)."""
    i = info(item_id)
    if i is None:
        return None
    inv, item_class, sub = i
    if item_class == ITEM_CLASS_ARMOR:
        if inv == INV_SHIELD or sub == SUBCLASS_SHIELD:
            if class_key not in SHIELD_CLASSES:
                return "can't use shields"
        elif inv in ARMOR_INV and sub in ARMOR_SUBCLASS:
            want = CLASS_ARMOR.get(class_key)
            if want and ARMOR_SUBCLASS[sub] != want:
                return f"{ARMOR_SUBCLASS[sub]} armor (you wear {want})"
    return None


# ---------------------------------------------------------------------------
# Tier sets (for catalyst conversions)
# ---------------------------------------------------------------------------
CLASS_ID = {"warrior": 1, "paladin": 2, "hunter": 3, "rogue": 4, "priest": 5, "deathknight": 6,
            "shaman": 7, "mage": 8, "warlock": 9, "monk": 10, "druid": 11, "demonhunter": 12, "evoker": 13}
TIER_SLOT = {1: "head", 3: "shoulder", 5: "chest", 20: "chest", 10: "hands", 7: "legs"}


@lru_cache(maxsize=1)
def _tier_table() -> dict | None:
    path = os.environ.get("SIMC_TIER_SETS", "/opt/simc/tier_sets.json")
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def tier_pieces(class_key: str, tier: str | None) -> dict[str, dict]:
    """{slot: {"id", "name"}} for this class's set in `tier` (e.g. "MID2"); {} if unknown."""
    t = _tier_table()
    if not t or not tier or tier not in t:
        return {}
    out = {}
    for piece in t[tier].get(str(CLASS_ID.get(class_key, 0)), []):
        slot = TIER_SLOT.get(piece["inv"])
        if slot:
            out[slot] = {"id": piece["id"], "name": piece["name"]}
    return out
