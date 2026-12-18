"""Work that runs on the queue workers (RQ)."""

from __future__ import annotations

from rq import get_current_job

from . import item_data
from .addon_parser import parse_addon_string
from .profile_builder import (
    SimOptions,
    build_profileset_sim,
    build_quick_sim,
    generate_combinations,
)
from .result_parser import parse_player_summary, parse_profilesets
from .runner import SimcError, runner_from_env

# Smart-sim stages for Top Gear: (target_error %, how many sets survive to the next stage).
# A loose first pass over everything, then tighter passes on the leaders only.
DEFAULT_STAGES: list[tuple[float, int | None]] = [(1.0, 40), (0.3, 10), (0.1, None)]


def _progress(message: str, done: int = 0, total: int = 0) -> None:
    job = get_current_job()
    if job:
        job.meta["progress"] = {"message": message, "done": done, "total": total}
        job.save_meta()


def run_quick_sim(addon: str, options: dict) -> dict:
    opts = SimOptions(**options)
    char = parse_addon_string(addon)
    _progress("Simulating", 0, 1)
    run = runner_from_env().run(build_quick_sim(char, opts))
    _progress("Done", 1, 1)
    return {"type": "quick", "elapsed": run.elapsed, "result": parse_player_summary(run.report)}


def _is_crash(e: SimcError) -> bool:
    return str(e).startswith("simc crashed")


def _find_crashers(char, opts, combos, runner) -> set[str]:
    """Names of the sets that make simc crash, found by splitting the batch in halves."""
    def crashes(group) -> bool:
        try:
            runner.run(build_profileset_sim(char, opts, group, 5.0))
            return False
        except SimcError as e:
            if _is_crash(e):
                return True
            raise

    bad: set[str] = set()

    def search(group):
        if not crashes(group):
            return
        if len(group) == 1:
            bad.add(group[0].name)
            return
        mid = len(group) // 2
        search(group[:mid])
        search(group[mid:])

    search(list(combos))
    return bad


def _run_stage(char, opts, alive, target_error, runner, crashed: set[str]):
    """One profileset run; if simc crashes on some sets, drop them (into `crashed`) and retry."""
    try:
        return runner.run(build_profileset_sim(char, opts, alive, target_error)), alive
    except SimcError as e:
        if not _is_crash(e):
            raise
        _progress("simc crashed; finding the item that causes it")
        bad = _find_crashers(char, opts, alive, runner)
        if not bad:
            raise   # the crash isn't tied to a particular set (e.g. the baseline itself)
        crashed |= bad
        alive = [c for c in alive if c.name not in bad]
        if not alive:
            return runner.run(build_quick_sim(char, opts)), alive
        return runner.run(build_profileset_sim(char, opts, alive, target_error)), alive


def _staged_run(char, opts, combos, stages, runner, crashed: set[str] | None = None):
    """Sim all sets loosely, then re-sim the leaders more precisely (Raidbots' Smart Sim).

    Returns (baseline summary, {set name: its most precise result incl. "stage"},
    seconds of simulation, number of stages run). Sets that crash simc are left out
    and their names added to `crashed`.
    """
    crashed = crashed if crashed is not None else set()
    # Skip the early, loose stages when there are few enough sets anyway.
    first = next((i for i, (_, keep) in enumerate(stages) if keep is None or len(combos) > keep),
                 len(stages) - 1)
    stages = stages[first:]
    by_name = {c.name: c for c in combos}
    alive = list(combos)
    baseline, latest, elapsed = None, {}, 0.0
    for i, (target_error, keep) in enumerate(stages, 1):
        _progress(f"Stage {i}/{len(stages)}: {len(alive)} sets at {target_error}% error", i - 1, len(stages))
        run, alive = _run_stage(char, opts, alive, target_error, runner, crashed)
        elapsed += run.elapsed
        baseline = parse_player_summary(run.report)
        results = sorted(parse_profilesets(run.report), key=lambda r: r["mean"] or 0, reverse=True)
        for r in results:
            latest[r["name"]] = {**r, "stage": i}
        if keep is not None and i < len(stages):
            alive = [by_name[r["name"]] for r in results[:keep]]
    return baseline, latest, elapsed, len(stages)


def run_top_gear(
    addon: str,
    options: dict,
    include_keys: list[str] | None = None,
    copy_enchants: bool = True,
    max_combinations: int = 2000,
    stages: list[tuple[float, int | None]] | None = None,
) -> dict:
    opts = SimOptions(**options)
    char = parse_addon_string(addon)
    combos = generate_combinations(
        char, set(include_keys) if include_keys is not None else None, copy_enchants, max_combinations
    )
    stages = stages or DEFAULT_STAGES
    runner = runner_from_env()

    if not combos:
        run = runner.run(build_quick_sim(char, opts))
        return {"type": "top_gear", "baseline": parse_player_summary(run.report), "sets": [],
                "message": "No alternative gear to compare"}

    crashed: set[str] = set()
    baseline, latest, elapsed, stages_run = _staged_run(char, opts, combos, stages, runner, crashed)
    final_stage = stages_run
    results = sorted((r for r in latest.values() if r["stage"] == final_stage),
                     key=lambda r: r["mean"] or 0, reverse=True)
    by_name = {c.name: c for c in combos}

    base_dps = baseline["dps"]["mean"] or 0
    sets = []
    for r in results:
        c = by_name[r["name"]]
        sets.append({
            "name": r["name"],
            "dps": r["mean"],
            "dps_error": r["mean_error"],
            "delta": r["mean"] - base_dps,
            "delta_pct": (r["mean"] - base_dps) / base_dps * 100 if base_dps else None,
            "changes": c.describe(),
            "stats": r["stats"],
        })
    _progress("Done", stages_run, stages_run)
    return {
        "type": "top_gear",
        "combinations": len(combos),
        "stages_run": stages_run,
        "elapsed": elapsed,
        "baseline": baseline,
        "sets": sets,
        "crashed": [c.describe() for c in combos if c.name in crashed],
    }


def run_droptimizer(
    addon: str,
    options: dict,
    encounter_ids: list[int] | None = None,
    ilevel: int | None = None,
    region: str | None = None,
    stages: list[tuple[float, int | None]] | None = None,
    catalyst: bool = False,
) -> dict:
    """Sim every current-season drop from the chosen bosses at one item level.

    With catalyst=True, drops for tier slots are also simmed as your class's tier
    piece with the drop's stats (what the Catalyst would turn them into)."""
    from . import blizzard
    from .droptimizer import build_combinations, collect_drops

    opts = SimOptions(**options)
    char = parse_addon_string(addon)
    region = region or _region_of(char) or "us"
    _progress("Loading loot tables", 0, 1)
    season = blizzard.season_sources(region)
    ilevel = ilevel or season.get("default_item_level") or 0
    tier = item_data.tier_pieces(char.class_key, season.get("tier"))
    drops = collect_drops(char, season["sources"], set(encounter_ids) if encounter_ids is not None else None, tier)
    pieces = tier if catalyst else None
    combos, meta = build_combinations(char, drops, ilevel, pieces)
    skipped = [{"name": d.name, "boss": d.boss, "source": d.source, "reason": d.skip}
               for d in drops if d.skip]
    runner = runner_from_env()

    if not combos:
        run = runner.run(build_quick_sim(char, opts))
        return {"type": "droptimizer", "ilevel": ilevel, "baseline": parse_player_summary(run.report),
                "drops": [], "skipped": skipped, "message": "No usable drops from the selected bosses."}

    # Keep more sets alive between stages than Top Gear: every drop gets a result anyway,
    # the tighter stages just make the top of the list precise.
    crashed: set[str] = set()
    baseline, latest, elapsed, stages_run = _staged_run(
        char, opts, combos, stages or [(1.0, 60), (0.3, 15), (0.1, None)], runner, crashed)
    crashed_ids = {(meta[n][0].item_id, meta[n][2] is not None) for n in crashed}
    for name in crashed:
        d, _, piece = meta[name]
        entry = {"name": d.name + (" (catalyzed)" if piece else ""), "boss": d.boss, "source": d.source,
                 "reason": "simc crashed on this item (a simc bug); left out"}
        if entry not in skipped:
            skipped.append(entry)
    base_dps = baseline["dps"]["mean"] or 0

    best: dict[tuple[int, bool], dict] = {}
    for name, r in latest.items():
        drop, slot, piece = meta[name]
        key = (drop.item_id, piece is not None)
        if key in crashed_ids:
            continue   # crashed in one slot; don't show a result from the other
        row = {
            "item_id": drop.item_id, "boss": drop.boss, "source": drop.source,
            "name": f"{drop.name} → {drop.as_name}" if drop.as_item else drop.name,
            "catalyzed": piece["name"] if piece else None,
            "slot": slot, "dps": r["mean"], "dps_error": r["mean_error"],
            "delta": r["mean"] - base_dps,
            "delta_pct": (r["mean"] - base_dps) / base_dps * 100 if base_dps else None,
            "precise": r["stage"] == stages_run,
            "stats": r["stats"],
            "changes": next(c for c in combos if c.name == name).describe(),
        }
        # A ring or trinket is simmed in both slots; keep the better one.
        if key not in best or row["dps"] > best[key]["dps"]:
            best[key] = row
    rows = sorted(best.values(), key=lambda r: r["dps"], reverse=True)

    by_boss: dict[tuple[str, str], dict] = {}
    for r in rows:
        k = (r["source"], r["boss"])
        b = by_boss.setdefault(k, {"source": r["source"], "boss": r["boss"], "best": r, "upgrades": 0})
        if r["delta"] > 0:
            b["upgrades"] += 1
    _progress("Done", stages_run, stages_run)
    return {
        "type": "droptimizer",
        "ilevel": ilevel,
        "combinations": len(combos),
        "stages_run": stages_run,
        "elapsed": elapsed,
        "baseline": baseline,
        "drops": rows,
        "catalyst": bool(pieces),
        "bosses": sorted(by_boss.values(), key=lambda b: b["best"]["delta"], reverse=True),
        "skipped": skipped,
    }


def _region_of(char) -> str | None:
    for line in char.lines:
        if line.startswith("region="):
            return line.split("=", 1)[1].strip().lower()
    return None


def measure_stat_budget(char) -> dict:
    """Current crit/haste/mastery/vers rating from gear (items, gems, enchants)."""
    from . import stat_surface as S
    run = runner_from_env().run(S.measure_input(char), save_gear=True)
    totals = S.parse_gear_totals(run.saved_gear)
    return {"ratings": totals, "total": sum(totals.values())}


def run_stat_surface(addon: str, options: dict, hold: str, hold_value: float | None = None,
                     step: int = 10, stages: list[tuple[float, int | None]] | None = None) -> dict:
    """DPS over every split of the secondary-stat budget, with one stat held fixed."""
    from . import stat_surface as S

    opts = SimOptions(**options)
    char = parse_addon_string(addon)
    _progress("Measuring your secondary stats", 0, 1)
    budget = measure_stat_budget(char)
    current = budget["ratings"]
    if hold_value is None:
        hold_value = current[hold]
    points = S.grid(budget["total"], hold, hold_value, step)
    combos = S.combinations(points)
    by_name = {c.name: p for c, p in zip(combos, points)}

    runner = runner_from_env()
    crashed: set[str] = set()
    baseline, latest, elapsed, stages_run = _staged_run(
        char, opts, combos, stages or [(0.5, 15), (0.1, None)], runner, crashed)
    base_dps = baseline["dps"]["mean"] or 0

    out_points = []
    for name, r in latest.items():
        p = by_name[name]
        out_points.append({
            **p, "dps": r["mean"], "dps_error": r["mean_error"], "precise": r["stage"] == stages_run,
            "delta": r["mean"] - base_dps,
            "delta_pct": (r["mean"] - base_dps) / base_dps * 100 if base_dps else None,
            "stat_pct": {k: v["pct"] for k, v in (r["stats"] or {}).get("secondary", {}).items()},
        })
    out_points.sort(key=lambda p: p["dps"], reverse=True)

    free = [s for s in S.STATS if s != hold]
    free_total = sum(current[s] for s in free) or 1
    current_split = {s: current[s] / free_total * 100 for s in free}
    _progress("Done", stages_run, stages_run)
    return {
        "type": "stat_surface",
        "hold": hold, "hold_value": round(hold_value), "step": step,
        "free": free,
        "budget": budget,
        "current_split": current_split,          # your gear's split of the free stats, in %
        "holds_current": abs(hold_value - current[hold]) < 0.5,
        "baseline": baseline,
        "points": out_points,
        "stages_run": stages_run, "elapsed": elapsed,
    }


def plan_bonus_rolls(char, season: dict, encounter_ids: set[int] | None, catalyst: bool):
    """Build the sims for every (boss, difficulty) pool. Returns (combos, meta, pools)."""
    from .bonus_roll import boss_item_levels
    from .droptimizer import build_combinations, collect_drops

    tier = item_data.tier_pieces(char.class_key, season.get("tier"))
    pieces = tier if catalyst else None
    cfg, tracks = season.get("bonus_roll") or {}, season.get("track_item_levels") or {}
    combos, meta, pools = [], {}, []
    for src in season["sources"]:
        for enc in src["encounters"]:
            if encounter_ids is not None and enc["id"] not in encounter_ids:
                continue
            drops = collect_drops(char, [{**src, "encounters": [enc]}], None, tier)
            usable = [d for d in drops if not d.skip]
            for label, ilvl in boss_item_levels(cfg, tracks, src["kind"], enc["name"]):
                pool = {"source": src["name"], "kind": src["kind"], "boss": enc["name"], "difficulty": label,
                        "ilevel": ilvl, "items": {d.item_id: d for d in usable},
                        "unusable": len(drops) - len(usable)}
                pools.append(pool)
                cs, m = build_combinations(char, usable, ilvl, pieces)
                for c in cs:
                    drop, slot, piece = m[c.name]
                    c.name = f"br{len(combos) + 1:05d}"
                    combos.append(c)
                    meta[c.name] = (len(pools) - 1, drop, slot, piece)
    return combos, meta, pools


def run_bonus_rolls(addon: str, options: dict, encounter_ids: list[int] | None = None,
                    catalyst: bool = False, region: str | None = None, target_error: float = 0.3) -> dict:
    """Expected DPS gain of one bonus roll, per boss and difficulty (see app/bonus_roll.py)."""
    from . import blizzard
    from .bonus_roll import summarize

    opts = SimOptions(**options)
    char = parse_addon_string(addon)
    _progress("Loading loot tables", 0, 1)
    season = blizzard.season_sources(region or _region_of(char) or "us")
    combos, meta, pools = plan_bonus_rolls(char, season, set(encounter_ids) if encounter_ids is not None else None,
                                           catalyst)
    runner = runner_from_env()
    if not combos:
        run = runner.run(build_quick_sim(char, opts))
        return {"type": "bonus_roll", "baseline": parse_player_summary(run.report), "pools": [],
                "message": "No usable drops from the selected bosses."}

    # One precision for every sim: each one feeds an average, so all should be equally reliable.
    crashed: set[str] = set()
    baseline, latest, elapsed, _ = _staged_run(char, opts, combos, [(target_error, None)], runner, crashed)
    base = baseline["dps"]["mean"] or 0

    best: list[dict] = [{} for _ in pools]        # per pool: item id -> best delta (None if crashed)
    best_row: list[dict] = [{} for _ in pools]
    for name, (pi, drop, slot, piece) in meta.items():
        if name in crashed:
            best[pi].setdefault(drop.item_id, None)
            continue
        r = latest.get(name)
        if not r:
            continue
        delta = r["mean"] - base
        cur = best[pi].get(drop.item_id)
        if cur is None or delta > cur:
            best[pi][drop.item_id] = delta
            label = f"{drop.name} → {drop.as_name}" if drop.as_item else drop.name
            best_row[pi][drop.item_id] = {"name": label + (" (catalyzed)" if piece else ""), "delta": delta}

    errors = [r["mean_error"] for r in latest.values() if r.get("mean_error")]
    rows = []
    for pi, pool in enumerate(pools):
        s = summarize({k: best[pi].get(k) for k in pool["items"]})
        top = max(best_row[pi].values(), key=lambda x: x["delta"], default=None)
        rows.append({
            "source": pool["source"], "kind": pool["kind"], "boss": pool["boss"],
            "difficulty": pool["difficulty"], "ilevel": pool["ilevel"],
            "pool_size": s["n"], "unusable": pool["unusable"],
            "mean": s["mean"], "mean_pct": s["mean"] / base * 100 if base else None,
            "p_upgrade": s["p_upgrade"],
            "best": top,
        })
    _progress("Done", 1, 1)
    return {
        "type": "bonus_roll",
        "catalyst": catalyst,
        "baseline": baseline,
        "sims": len(combos),
        "elapsed": elapsed,
        "noise": (sum(errors) / len(errors)) if errors else None,
        "pools": rows,
        "crashed": sorted({meta[n][1].name for n in crashed}),
    }
