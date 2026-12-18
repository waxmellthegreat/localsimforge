#!/usr/bin/env python3
"""Build a small item-type table from simc's generated item data.

    python3 scripts/extract_item_data.py <simc source>/engine/dbc/generated/item_data.inc out.json

Writes {item_id: [inventory_type, item_class, item_subclass, primary_stats]} for
equippable items, so Top Gear knows e.g. which weapons are two-handed and the
droptimizer can skip gear with the wrong main stat. primary_stats is a bit mask:
1 = agility, 2 = strength, 4 = intellect, 0 = none (rings, necks, most trinkets). Runs during the Docker build,
so the table always matches the simc commit being compiled.
"""
import json
import re
import sys

# { "Name", id, flags1, flags2, type_flags, level, req_level, req_skill, req_skill_level,
#   quality, inventory_type, item_class, item_subclass, ...
ROW = re.compile(
    r'^\s*\{\s*"(?:[^"\\]|\\.)*",\s*(\d+),\s*0x[0-9a-fA-F]+,\s*0x[0-9a-fA-F]+,\s*0x[0-9a-fA-F]+,'
    r'\s*-?\d+,\s*-?\d+,\s*-?\d+,\s*-?\d+,\s*-?\d+,\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),'
)


STATS_REF = re.compile(r"&__item_stats_data\[(\d+)\],\s*(\d+)")
STAT_ROW = re.compile(r"^\s*\{\s*(-?\d+),")
# simc item_mod_type -> primary stat mask (dbc/data_enums.hh)
PRIMARY = {3: 1, 4: 2, 5: 4, 71: 7, 72: 3, 73: 5, 74: 6}


def main(src: str, dst: str) -> None:
    items = {}
    stat_types: list[int] = []
    in_stats = False
    with open(src, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "__item_stats_data[" in line and "static const" in line:
                in_stats = True
                continue
            if in_stats:
                m = STAT_ROW.match(line)
                if m:
                    stat_types.append(int(m.group(1)))
                    continue
                if line.strip().startswith("};"):
                    in_stats = False
                continue
            m = ROW.match(line)
            if m:
                item_id, inv_type, item_class, subclass = map(int, m.groups())
                if inv_type > 0:
                    mask = 0
                    if (ref := STATS_REF.search(line)):
                        start, count = int(ref.group(1)), int(ref.group(2))
                        for t in stat_types[start:start + count]:
                            mask |= PRIMARY.get(t, 0)
                    items[item_id] = [inv_type, item_class, subclass, mask]
    if len(items) < 1000:
        sys.exit(f"Only parsed {len(items)} items from {src}; has the file format changed?")
    with open(dst, "w") as f:
        json.dump(items, f, separators=(",", ":"))
    print(f"Wrote {len(items)} items to {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
