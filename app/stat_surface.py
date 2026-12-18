"""Secondary-stat surface: spread the character's secondary rating over different splits.

The budget is the character's total crit + haste + mastery + versatility rating from
gear (items, gems and enchants), as simc counts it. One stat is held at a chosen
rating; the rest of the budget is split between the other three in steps of `step`
percent. Each split is one profileset using simc's gear_<stat>_rating overrides,
which replace the gear totals while every item (and its special effects) stays on.
"""
from __future__ import annotations

import re

from .addon_parser import Character
from .profile_builder import Combination, build_base_profile

STATS = ("crit", "haste", "mastery", "versatility")
OPTION = {s: f"gear_{s}_rating" for s in STATS}


class StatSurfaceError(ValueError):
    pass


def measure_input(char: Character) -> str:
    """A one-iteration sim whose only purpose is to write the gear totals (save_gear)."""
    return "\n".join(["iterations=1", "fight_style=Patchwerk", "report_details=0", ""]
                     + build_base_profile(char)) + "\n"


def parse_gear_totals(saved_profile: str) -> dict[str, float]:
    """'# gear_crit_rating=338' lines from a save_gear file -> {'crit': 338, ...}."""
    out = {s: 0.0 for s in STATS}
    for s in STATS:
        m = re.search(rf"^# gear_{s}_rating=([\d.]+)", saved_profile, re.M)
        if m:
            out[s] = float(m.group(1))
    return out


def grid(budget: float, hold: str, hold_value: float, step: int) -> list[dict[str, float]]:
    """All splits of the remaining budget between the three free stats, in `step`% steps."""
    if hold not in STATS:
        raise StatSurfaceError(f"hold must be one of {STATS}")
    if step not in (2, 4, 5, 10, 20, 25):
        raise StatSurfaceError("step must divide 100 (2, 4, 5, 10, 20 or 25)")
    rest = budget - hold_value
    if rest <= 0:
        raise StatSurfaceError(f"Held value {hold_value:.0f} uses the whole budget ({budget:.0f})")
    free = [s for s in STATS if s != hold]
    n = 100 // step
    points = []
    for i in range(n + 1):
        for j in range(n + 1 - i):
            k = n - i - j
            pct = {free[0]: i * step, free[1]: j * step, free[2]: k * step}
            ratings = {s: round(rest * pct[s] / 100) for s in free}
            ratings[hold] = round(hold_value)
            points.append({"pct": pct, "ratings": ratings})
    return points


def point_count(step: int) -> int:
    n = 100 // step
    return (n + 1) * (n + 2) // 2


def combinations(points: list[dict]) -> list[Combination]:
    combos = []
    for i, p in enumerate(points, 1):
        lines = [f"{OPTION[s]}={p['ratings'][s]}" for s in STATS]
        combos.append(Combination(f"st{i:04d}", {}, {}, lines=lines))
    return combos
