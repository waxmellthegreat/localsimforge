"""Expected DPS from one bonus roll on a boss.

A roll gives one random item from the boss's loot for your loot spec. Its value is
the average over that pool of max(0, DPS gain): an item that isn't an upgrade is
worth nothing because you keep what you wear. Each item counts at its best slot
(and, if asked, its catalyzed version, or the tier piece for a token).
"""
from __future__ import annotations


def boss_item_levels(cfg: dict, tracks: dict, kind: str, boss: str) -> list[tuple[str, int]]:
    """[(difficulty label, item level)] for a raid boss or a dungeon boss."""
    if kind == "dungeon":
        dz = cfg.get("dungeon") or {}
        levels = tracks.get(dz.get("track", ""), [])
        rank = int(dz.get("rank", 1))
        return [(dz.get("label", "Mythic+"), levels[rank - 1])] if 0 < rank <= len(levels) else []
    out = []
    rank = int((cfg.get("boss_rank") or {}).get(boss, cfg.get("default_rank", 1)))
    for label, track in (cfg.get("raid_difficulties") or {}).items():
        override = ((cfg.get("item_level_overrides") or {}).get(label) or {}).get(boss)
        levels = tracks.get(track, [])
        if override:
            out.append((label, int(override)))
        elif levels:
            out.append((label, levels[min(rank, len(levels)) - 1]))
    return out


def summarize(pool_results: dict) -> dict:
    """pool_results: {item key: best delta (DPS) or None if it crashed}, plus base DPS via caller.
    Returns mean gain, upgrade chance and pool size (crashed items left out)."""
    gains = [max(0.0, d) for d in pool_results.values() if d is not None]
    n = len(gains)
    if not n:
        return {"n": 0, "mean": 0.0, "p_upgrade": 0.0}
    return {"n": n, "mean": sum(gains) / n, "p_upgrade": sum(1 for g in gains if g > 0) / n}
