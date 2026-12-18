#!/usr/bin/env python3
"""Build the tier-set table from simc's generated set bonus and item data.

    python3 scripts/extract_tier_sets.py <gen>/item_set_bonus.inc <gen>/item_data.inc out.json

Writes {tier: {class_id: [{"id", "name", "inv"}...]}} with each class's set pieces per
tier (e.g. "MID2"), used to sim catalyzed versions of drops. Runs in the Docker build,
so it always matches the simc commit being compiled.
"""
import json
import re
import sys

# { "Set Name", "opt_name", "TIER", enum, set_id, bonus, class, spec, tree, spell, { ids... } },
SET_ROW = re.compile(r'^\s*\{\s*"(?:[^"\\]|\\.)*"\s*,\s*"[^"]*"\s*,\s*"([A-Z]+\d+)"\s*,'
                     r'\s*\d+,\s*\d+,\s*\d+,\s*(-?\d+),\s*-?\d+,\s*-?\d+,\s*\d+,\s*\{([^}]*)\}')
ITEM_ROW = re.compile(r'^\s*\{\s*"((?:[^"\\]|\\.)*)",\s*(\d+),\s*0x[0-9a-fA-F]+,\s*0x[0-9a-fA-F]+,\s*0x[0-9a-fA-F]+,'
                      r'\s*-?\d+,\s*-?\d+,\s*-?\d+,\s*-?\d+,\s*-?\d+,\s*(-?\d+),')


def main(set_src: str, item_src: str, dst: str) -> None:
    tiers: dict[str, dict[str, set[int]]] = {}
    with open(set_src, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = SET_ROW.match(line)
            if not m:
                continue
            tier, cls, ids = m.group(1), m.group(2), m.group(3)
            if int(cls) <= 0:
                continue
            item_ids = {int(x) for x in ids.split(",") if x.strip() and int(x) > 0}
            tiers.setdefault(tier, {}).setdefault(cls, set()).update(item_ids)

    wanted = {i for t in tiers.values() for ids in t.values() for i in ids}
    items = {}
    with open(item_src, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = ITEM_ROW.match(line)
            if m and int(m.group(2)) in wanted:
                items[int(m.group(2))] = {"id": int(m.group(2)), "name": m.group(1).replace('\\"', '"'),
                                          "inv": int(m.group(3))}
    out = {tier: {cls: sorted((items[i] for i in ids if i in items), key=lambda x: x["inv"])
                  for cls, ids in classes.items()}
           for tier, classes in tiers.items()}
    if not out:
        sys.exit(f"No tier sets parsed from {set_src}; has the file format changed?")
    with open(dst, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"Wrote {len(out)} tiers to {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
