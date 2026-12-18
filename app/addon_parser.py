"""Parse the text exported by the SimulationCraft in-game addon (/simc).

The export looks roughly like:

    # Andy - Fire - 2026-12-16 23:00 - US/Illidan
    mage="Andy"
    level=90
    race=human
    spec=fire
    talents=CAEAAAAAAAAAAAAAAAAAAAAAAA...

    head=,id=212345,bonus_id=1/2/3,enchant_id=7000
    ...

    ### Gear from Bags
    #
    # Some Helm (639)
    # head=,id=212999,bonus_id=4/5/6
    #
    ### Weekly Reward Choices
    #
    # Some Ring (645)
    # finger1=,id=213000,bonus_id=7/8

The export is user-supplied text that ends up in a simc input file, so every
line is validated against an allowlist. simc has options that write files
(output=, html=, save=, json2= ...), and those must never get through.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CLASS_KEYS = {
    "deathknight", "demonhunter", "druid", "evoker", "hunter", "mage", "monk",
    "paladin", "priest", "rogue", "shaman", "warlock", "warrior",
}

# Character-level keys the addon emits that are safe to pass through.
CHARACTER_KEYS = {"level", "race", "region", "server", "role", "professions", "spec", "talents",
                  "zandalari_loa"}
# Talent systems: talents=, plus extra trait trees the addon exports as <name>_talents=
# (omnium_talents since 12.0.7). These only carry trait IDs, so any *_talents key is safe.
_TALENT_KEY_RE = re.compile(r"^[a-z]+(_[a-z]+)*_talents$")

SLOTS = [
    "head", "neck", "shoulder", "back", "chest", "wrist", "hands", "waist",
    "legs", "feet", "finger1", "finger2", "trinket1", "trinket2", "main_hand", "off_hand",
]
IGNORED_SLOTS = {"shirt", "tabard"}
# simc accepts both spellings; normalise to the singular the addon uses.
SLOT_ALIASES = {"shoulders": "shoulder", "wrists": "wrist", "wrist": "wrist"}

# finger1/finger2 and trinket1/trinket2 are interchangeable pairs.
SLOT_GROUP = {s: s for s in SLOTS}
SLOT_GROUP.update(finger1="finger", finger2="finger", trinket1="trinket", trinket2="trinket")

_VALUE_RE = re.compile(r"^[A-Za-z0-9_,=/:.\-+ ]*$")
_NAME_RE = re.compile(r'^"[^"\r\n$]{1,40}"$|^[A-Za-z0-9_\-]{1,40}$')
_ITEM_COMMENT_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<ilvl>\d+)\)\s*$")


class AddonParseError(ValueError):
    pass


@dataclass
class Item:
    slot: str            # slot as written in the export (finger1, head, ...)
    spec: str            # everything after "slot=", e.g. ",id=1,bonus_id=2/3"
    source: str          # "equipped" | "bag" | "vault"
    name: str | None = None
    ilevel: int | None = None

    @property
    def group(self) -> str:
        return SLOT_GROUP[self.slot]

    @property
    def fields(self) -> dict[str, str]:
        out = {}
        for part in self.spec.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k] = v
        return out

    @property
    def item_id(self) -> int | None:
        v = self.fields.get("id")
        return int(v) if v and v.isdigit() else None

    @property
    def key(self) -> str:
        """Stable identifier for an item choice (same item + bonuses + gems)."""
        f = self.fields
        return "|".join(f.get(k, "") for k in ("id", "bonus_id", "gem_id", "ilevel", "crafted_stats"))

    def with_spec(self, spec: str) -> "Item":
        return Item(self.slot, spec, self.source, self.name, self.ilevel)

    def line(self, slot: str | None = None) -> str:
        return f"{slot or self.slot}={self.spec}"


@dataclass
class Character:
    class_key: str
    name: str
    lines: list[str] = field(default_factory=list)   # validated character lines, in order
    equipped: dict[str, Item] = field(default_factory=dict)
    bag_items: list[Item] = field(default_factory=list)
    vault_items: list[Item] = field(default_factory=list)

    @property
    def spec(self) -> str | None:
        for line in self.lines:
            if line.startswith("spec="):
                return line.split("=", 1)[1]
        return None

    def all_items(self) -> list[Item]:
        return list(self.equipped.values()) + self.bag_items + self.vault_items


def _check_value(key: str, value: str) -> None:
    if not _VALUE_RE.match(value):
        raise AddonParseError(f"Unexpected characters in '{key}' value")


def parse_addon_string(text: str) -> Character:
    if len(text) > 200_000:
        raise AddonParseError("Addon string is too large")

    class_key = name = None
    lines: list[str] = []
    equipped: dict[str, Item] = {}
    bags: list[Item] = []
    vault: list[Item] = []

    section = None            # None | "bags" | "vault" | "other"
    pending_comment = None    # "# Item Name (639)" line preceding a commented item

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue

        if line.startswith("###"):
            title = line.lstrip("#").strip().lower()
            if "bags" in title:
                section = "bags"
            elif "weekly reward" in title or "vault" in title:
                section = "vault"
            else:
                section = "other"
            pending_comment = None
            continue

        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if section in ("bags", "vault") and "=" in body:
                slot, spec = body.split("=", 1)
                slot = SLOT_ALIASES.get(slot.strip(), slot.strip())
                if slot in SLOT_GROUP:
                    _check_value(slot, spec)
                    item = Item(slot, spec, "bag" if section == "bags" else "vault")
                    if pending_comment and (m := _ITEM_COMMENT_RE.match(pending_comment)):
                        item.name, item.ilevel = m["name"], int(m["ilvl"])
                    (bags if section == "bags" else vault).append(item)
            pending_comment = body or None
            continue

        item_comment, pending_comment = pending_comment, None
        if "=" not in line:
            raise AddonParseError(f"Unrecognised line: {line[:60]!r}")
        key, value = line.split("=", 1)
        key = SLOT_ALIASES.get(key.strip(), key.strip())

        if key in CLASS_KEYS:
            if class_key:
                raise AddonParseError("More than one character in the export")
            if not _NAME_RE.match(value):
                raise AddonParseError("Character name contains unsupported characters")
            class_key, name = key, value.strip('"')
            lines.append(f'{key}="{name}"')
        elif key in CHARACTER_KEYS or _TALENT_KEY_RE.match(key):
            _check_value(key, value)
            lines.append(f"{key}={value}")
        elif key in SLOT_GROUP:
            _check_value(key, value)
            item = Item(key, value, "equipped")
            if item_comment and (m := _ITEM_COMMENT_RE.match(item_comment)):
                item.name, item.ilevel = m["name"], int(m["ilvl"])
            equipped[key] = item
        elif key in IGNORED_SLOTS or key == "checksum":
            continue
        else:
            # Anything else (output=, html=, save=, json2=, input= ...) is refused.
            raise AddonParseError(f"Option '{key}' is not allowed in an addon string")

    if not class_key:
        raise AddonParseError("No character found (expected a line like mage=\"Name\")")
    if not equipped:
        raise AddonParseError("No equipped gear found")

    return Character(class_key, name, lines, equipped, bags, vault)
