"""Turn a parsed character plus sim options into simc input text."""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from pydantic import BaseModel, Field

from . import item_data
from .addon_parser import SLOTS, Character, Item

# Stand-in for "nothing in this slot" (e.g. no off-hand with a two-hander): writes "off_hand=".
EMPTY_SOURCE = "empty"


def _empty(slot: str) -> Item:
    return Item(slot, "", EMPTY_SOURCE, name="(nothing)")

FIGHT_STYLES = {
    "Patchwerk", "CastingPatchwerk", "LightMovement", "HeavyMovement",
    "DungeonSlice", "DungeonRoute", "HecticAddCleave", "CleaveAdd",
}


class SimOptions(BaseModel):
    fight_style: str = Field("Patchwerk")
    desired_targets: int = Field(1, ge=1, le=20)
    max_time: int = Field(300, ge=30, le=900)
    vary_combat_length: float = Field(0.2, ge=0, le=0.5)
    target_error: float = Field(0.1, ge=0.02, le=5.0)
    iterations: int | None = Field(None, ge=100, le=100_000)

    def model_post_init(self, _):
        if self.fight_style not in FIGHT_STYLES:
            raise ValueError(f"fight_style must be one of {sorted(FIGHT_STYLES)}")


def _option_lines(opts: SimOptions, target_error: float | None = None, details: bool = False) -> list[str]:
    lines = [
        f"fight_style={opts.fight_style}",
        f"desired_targets={opts.desired_targets}",
        f"max_time={opts.max_time}",
        f"vary_combat_length={opts.vary_combat_length}",
        f"target_error={target_error if target_error is not None else opts.target_error}",
        "optimal_raid=1",
        f"report_details={int(details)}",
    ]
    if opts.iterations:
        lines.append(f"iterations={opts.iterations}")
    else:
        lines.append("iterations=100000")  # upper bound; target_error stops it earlier
    return lines


def build_base_profile(char: Character, gear: dict[str, Item] | None = None) -> list[str]:
    gear = gear or char.equipped
    lines = list(char.lines)
    for slot in SLOTS:
        if slot in gear:
            lines.append(gear[slot].line(slot))
    return lines


def build_quick_sim(char: Character, opts: SimOptions) -> str:
    return "\n".join(_option_lines(opts, details=True) + [""] + build_base_profile(char)) + "\n"


# ---------------------------------------------------------------------------
# Top Gear
# ---------------------------------------------------------------------------

class TooManyCombinations(ValueError):
    def __init__(self, message: str, total: int = 0):
        super().__init__(message)
        self.total = total


@dataclass
class Combination:
    name: str
    gear: dict[str, Item]                 # slot -> item, full set
    changes: dict[str, Item]              # only the slots that differ from equipped
    lines: list[str] | None = None        # raw simc options instead of gear (stat surface)

    def describe(self) -> list[dict]:
        return [
            {"slot": slot, "name": it.name, "ilevel": it.ilevel, "source": it.source, "spec": it.spec}
            for slot, it in self.changes.items()
        ]


def _copy_enchant(candidate: Item, equipped: Item | None) -> Item:
    """Bag items usually have no enchant; borrow the one from the equipped item, like Raidbots."""
    if equipped is None or not candidate.spec or "enchant_id" in candidate.fields:
        return candidate
    enchant = equipped.fields.get("enchant_id")
    if not enchant:
        return candidate
    return candidate.with_spec(f"{candidate.spec},enchant_id={enchant}")


def _dedupe(items: list[Item]) -> list[Item]:
    seen, out = set(), []
    for it in items:
        if it.key not in seen:
            seen.add(it.key)
            out.append(it)
    return out


def generate_combinations(
    char: Character,
    include_keys: set[str] | None = None,
    copy_enchants: bool = True,
    max_combinations: int = 2000,
) -> list[Combination]:
    """Every valid gear set built from equipped + selected bag/vault items.

    Rules applied:
      * rings and trinkets are unordered pairs of two different item IDs
        (they are unique-equipped in practice)
      * at most one Great Vault item, since only one can be claimed
      * two-handed and ranged weapons (bows, guns, wands...) take both hands, so they're
        simmed with nothing in the off hand; Fury warriors may pair two-handers
      * bag items the class can't wear (wrong armor type, shields) are skipped

    The weapon and armor rules use simc's item data (app/item_data.py). Without it,
    every weapon is treated as one-handed.

    Not handled yet: unique-equipped categories (e.g. embellishment limits) and
    weapon-type proficiency (an agility polearm on a mage just sims badly).
    """
    extras = [
        it for it in char.bag_items + char.vault_items
        if (include_keys is None or it.key in include_keys)
        and not item_data.unusable_reason(it.item_id, char.class_key)
    ]

    def candidates(group: str) -> list[Item]:
        eq = [it for it in char.equipped.values() if it.group == group]
        return _dedupe(eq + [it for it in extras if it.group == group])

    def enchanted(item: Item, slot: str) -> Item:
        return _copy_enchant(item, char.equipped.get(slot)) if copy_enchants else item

    per_slot: list[list[dict[str, Item]]] = []
    for group in ["head", "neck", "shoulder", "back", "chest", "wrist", "hands",
                  "waist", "legs", "feet"]:
        opts = candidates(group)
        if opts:
            per_slot.append([{group: enchanted(c, group)} for c in opts])

    weapons = _weapon_choices(char, candidates("main_hand"), candidates("off_hand"), enchanted)
    if weapons:
        per_slot.append(weapons)

    for group, (s1, s2) in (("finger", ("finger1", "finger2")), ("trinket", ("trinket1", "trinket2"))):
        opts = candidates(group)
        eq1, eq2 = char.equipped.get(s1), char.equipped.get(s2)
        pairs = []
        for a, b in itertools.combinations(opts, 2):
            if a.item_id is not None and a.item_id == b.item_id:
                continue
            # Keep currently equipped items in their own slot to minimise diffs.
            if b is eq1 or a is eq2:
                a, b = b, a
            if copy_enchants:
                a, b = _copy_enchant(a, eq1), _copy_enchant(b, eq2)
            pairs.append({s1: a, s2: b})
        if not pairs and opts:  # only one ring/trinket known
            pairs = [{s1: opts[0]}]
        if pairs:
            per_slot.append(pairs)

    total = 1
    for choices in per_slot:
        total *= len(choices)
    if total > max_combinations:
        raise TooManyCombinations(
            f"{total:,} combinations; select fewer items (limit {max_combinations:,})", total
        )

    combos: list[Combination] = []
    for picks in itertools.product(*per_slot):
        gear: dict[str, Item] = {}
        for p in picks:
            gear.update(p)
        if sum(1 for it in gear.values() if it.source == "vault") > 1:
            continue
        changes = {
            slot: it for slot, it in gear.items()
            if slot not in char.equipped or it.spec != char.equipped[slot].spec
        }
        for slot in ("main_hand", "off_hand"):   # a two-hander emptied the off hand
            if slot in char.equipped and slot not in gear:
                changes[slot] = _empty(slot)
        # Rings/trinkets that only swapped slots are not a real change.
        if _is_equipped_set(char, gear):
            continue
        combos.append(Combination(f"tg{len(combos) + 1:05d}", gear, changes))
    return combos


def _weapon_choices(char: Character, mains: list[Item], offs: list[Item], enchanted) -> list[dict[str, Item]]:
    """Valid main-hand / off-hand pairs."""
    spec = char.spec

    def two_handed(it: Item) -> bool | None:
        return item_data.is_two_handed(it.item_id, char.class_key, spec)

    if not item_data.available():
        # No item data: old behaviour. Nothing in the off hand means a two-hander is
        # equipped, so only the main hand varies; otherwise pair everything.
        if "off_hand" not in char.equipped:
            return [{"main_hand": enchanted(m, "main_hand")} for m in mains]
        return [{"main_hand": enchanted(m, "main_hand"), "off_hand": enchanted(o, "off_hand")}
                for m in mains for o in offs] or [{"main_hand": enchanted(m, "main_hand")} for m in mains]

    offs = [o for o in offs if two_handed(o) is not True]   # a two-hander can't go in the off hand
    choices = []
    for m in mains:
        main = enchanted(m, "main_hand")
        if two_handed(m) or not offs:
            choices.append({"main_hand": main})
        else:
            choices.extend({"main_hand": main, "off_hand": enchanted(o, "off_hand")} for o in offs)
    return choices


def _is_equipped_set(char: Character, gear: dict[str, Item]) -> bool:
    """True when the set is the current gear, possibly with rings/trinkets swapped."""
    return sorted(it.key for it in gear.values()) == sorted(it.key for it in char.equipped.values())


def build_profileset_sim(
    char: Character, opts: SimOptions, combos: list[Combination], target_error: float
) -> str:
    # Ask simc to report each set's buffed stats (crit/haste/mastery/vers, primary, ...).
    lines = _option_lines(opts, target_error) + ["profileset_output_data=stats", ""]
    lines += build_base_profile(char) + [""]
    for c in combos:
        for slot, it in c.changes.items():
            lines.append(f"profileset.{c.name}+={it.line(slot)}")
        for raw in c.lines or []:
            lines.append(f"profileset.{c.name}+={raw}")
    return "\n".join(lines) + "\n"
