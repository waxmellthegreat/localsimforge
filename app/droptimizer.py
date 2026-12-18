"""Turn a loot table into profilesets: each drop simmed in the slot(s) it can go in.

Drops are simmed at a chosen item level with simc's `ilevel=` override. Real drops
also carry bonus IDs (sockets, some effects) that the journal doesn't give us, so a
socketed drop is simmed without its socket.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import item_data
from .addon_parser import Character, Item
from .profile_builder import Combination, _copy_enchant

# Inventory type -> slots to try
INV_SLOTS = {
    1: ["head"], 2: ["neck"], 3: ["shoulder"], 16: ["back"], 5: ["chest"], 20: ["chest"],
    9: ["wrist"], 10: ["hands"], 6: ["waist"], 7: ["legs"], 8: ["feet"],
    11: ["finger1", "finger2"], 12: ["trinket1", "trinket2"],
    13: ["main_hand"],              # one-hand (dual wielders also try the off hand, below)
    21: ["main_hand"], 22: ["off_hand"], 23: ["off_hand"], 14: ["off_hand"],
    17: ["main_hand"], 15: ["main_hand"], 26: ["main_hand"],
}


@dataclass
class Drop:
    item_id: int
    name: str
    source: str          # instance name
    boss: str
    slots: list[str] = field(default_factory=list)
    skip: str | None = None
    as_item: int | None = None      # tier token: the tier piece it turns into
    as_name: str | None = None

    @property
    def sim_id(self) -> int:
        return self.as_item or self.item_id

    @property
    def key(self) -> str:
        return f"{self.item_id}"


def _equipped_off_hand_is_weapon(char: Character) -> bool:
    oh = char.equipped.get("off_hand")
    info = item_data.info(oh.item_id) if oh else None
    return bool(info and info[1] == 2)   # item class 2 = weapon


def classify(char: Character, item_id: int, name: str, source: str, boss: str,
             token: dict | None = None, pieces: dict[str, dict] | None = None) -> Drop:
    d = Drop(item_id, name, source, boss)
    if token:
        if item_data.CLASS_ID.get(char.class_key) not in token.get("classes", []):
            d.skip = "tier token for other classes"
        elif not pieces or token["slot"] not in pieces:
            d.skip = "tier token (no tier set data for your class this season)"
        else:
            piece = pieces[token["slot"]]
            d.as_item, d.as_name, d.slots = piece["id"], piece["name"], [token["slot"]]
        return d
    info = item_data.info(item_id)
    if info is None:
        d.skip = "not equippable gear (or unknown to this simc build)"
        return d
    inv = info[0]
    slots = INV_SLOTS.get(inv)
    if not slots:
        d.skip = "not a gear slot Top Gear handles"
        return d
    if (why := item_data.unusable_reason(item_id, char.class_key)):
        d.skip = why
        return d
    if (why := item_data.wrong_main_stat(item_id, char.class_key, char.spec)):
        d.skip = why
        return d
    main = char.equipped.get("main_hand")
    if slots == ["off_hand"] and main and item_data.is_two_handed(main.item_id, char.class_key, char.spec):
        d.skip = "you use a two-handed weapon"
        return d
    if inv == 13 and _equipped_off_hand_is_weapon(char):
        slots = ["main_hand", "off_hand"]
    d.slots = list(slots)
    return d


def collect_drops(char: Character, sources: list[dict], encounter_ids: set[int] | None,
                  pieces: dict[str, dict] | None = None) -> list[Drop]:
    drops, seen = [], set()
    for src in sources:
        for enc in src["encounters"]:
            if encounter_ids is not None and enc["id"] not in encounter_ids:
                continue
            for it in enc["items"]:
                if it["id"] in seen:
                    continue
                seen.add(it["id"])
                drops.append(classify(char, it["id"], it.get("name") or str(it["id"]), src["name"], enc["name"],
                                      it.get("token"), pieces))
    return drops


def build_combinations(char: Character, drops: list[Drop], ilevel: int,
                       catalyst: dict[str, dict] | None = None) -> tuple[list[Combination], dict]:
    """One Combination per (drop, slot), plus a catalyzed one per tier-slot drop when
    `catalyst` ({slot: tier piece}) is given. Returns combos and
    name -> (drop, slot, catalyzed tier piece or None)."""
    combos, meta = [], {}
    tier_ids = {p["id"] for p in (catalyst or {}).values()}
    for d in drops:
        if d.skip:
            continue
        if catalyst and d.sim_id not in tier_ids and not d.as_item:
            for slot in d.slots:
                piece = catalyst.get(slot)
                if not piece:
                    continue
                # The tier piece for this slot, keeping the drop's secondary stats
                # (how the 12.1 catalyst works; the addon exports it the same way).
                item = Item(slot, f",id={piece['id']},ilevel={ilevel},redirected_base_stats={d.item_id}",
                            "catalyst", name=f"{piece['name']} (catalyzed {d.name})", ilevel=ilevel)
                item = _copy_enchant(item, char.equipped.get(slot))
                gear = dict(char.equipped)
                gear[slot] = item
                name = f"dr{len(combos) + 1:05d}"
                combos.append(Combination(name, gear, {slot: item}))
                meta[name] = (d, slot, piece)
        for slot in d.slots:
            pair = {"finger1": "finger2", "finger2": "finger1",
                    "trinket1": "trinket2", "trinket2": "trinket1"}.get(slot)
            if pair and char.equipped.get(pair) and char.equipped[pair].item_id == d.item_id:
                continue   # unique-equipped: you already wear this one in the other slot
            label = f"{d.name} → {d.as_name}" if d.as_item else d.name
            item = Item(slot, f",id={d.sim_id},ilevel={ilevel}", "drop", name=label, ilevel=ilevel)
            item = _copy_enchant(item, char.equipped.get(slot))
            changes = {slot: item}
            if slot == "main_hand" and item_data.is_two_handed(d.sim_id, char.class_key, char.spec) \
                    and "off_hand" in char.equipped:
                changes["off_hand"] = Item("off_hand", "", "empty", name="(nothing)")
            gear = dict(char.equipped)
            gear.update({s: it for s, it in changes.items() if it.spec})
            for s, it in changes.items():
                if not it.spec:
                    gear.pop(s, None)
            name = f"dr{len(combos) + 1:05d}"
            combos.append(Combination(name, gear, changes))
            meta[name] = (d, slot, None)
    return combos, meta
