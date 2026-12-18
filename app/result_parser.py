"""Pull the numbers we care about out of simc's json2 report."""

from __future__ import annotations


def _metric(cd: dict, name: str) -> dict:
    m = cd.get(name) or {}
    return {
        "mean": m.get("mean"),
        "min": m.get("min"),
        "max": m.get("max"),
        "median": m.get("median"),
        "std_dev": m.get("std_dev"),
        "mean_std_dev": m.get("mean_std_dev"),
    }


PRIMARY = ("strength", "agility", "intellect", "stamina")
SECONDARY = ("crit", "haste", "mastery", "versatility")
TERTIARY = ("avoidance", "leech")


def normalize_stats(attributes: dict, stats: dict) -> dict:
    """Common stat shape for the baseline and every profileset.

    Percentages are converted from simc's fractions (0.11) to percent (11.0).
    Values are buffed stats: gear plus passive talents/auras, as simc saw them.
    """
    def entry(name):
        rating = stats.get(f"{name}_rating")
        pct = stats.get(f"{name}_pct")
        return {"rating": rating, "pct": pct * 100 if pct is not None else None}

    return {
        "primary": {k: attributes.get(k) for k in PRIMARY},
        "secondary": {k: entry(k) for k in SECONDARY},
        "tertiary": {k: entry(k) for k in TERTIARY},
    }


def simc_version(report: dict) -> dict:
    dbc = report.get("sim", {}).get("options", {}).get("dbc", {})
    used = dbc.get(dbc.get("version_used", ""), {})
    return {
        "version": report.get("version"),
        "git_revision": report.get("git_revision"),
        "git_branch": report.get("git_branch"),
        "build_date": report.get("build_date"),
        "game_data": dbc.get("version_used"),
        "wow_version": used.get("wow_version"),
        "hotfix_date": used.get("hotfix_date"),
    }


def parse_player_summary(report: dict) -> dict:
    sim = report["sim"]
    player = sim["players"][0]
    cd = player["collected_data"]
    stats = sim.get("statistics", {})

    # Only present when the sim ran with report_details=1 (quick sims).
    abilities = []
    for st in player.get("stats", []):
        if st.get("type") != "damage" or not st.get("compound_amount"):
            continue
        abilities.append({
            "name": st.get("spell_name") or st.get("name"),
            "spell_id": st.get("id"),
            "item_id": st.get("item_id"),
            "school": st.get("school"),
            "dps": (st.get("portion_aps") or {}).get("mean"),
            "share": st.get("portion_amount"),
        })
    abilities.sort(key=lambda a: a["share"] or 0, reverse=True)

    return {
        "name": player.get("name"),
        "spec": player.get("specialization"),
        "dps": _metric(cd, "dps"),
        "hps": _metric(cd, "hps"),
        "dtps": _metric(cd, "dtps"),
        "fight_length": _metric(cd, "fight_length"),
        "iterations": sim.get("options", {}).get("iterations"),
        "elapsed_cpu_seconds": stats.get("elapsed_cpu_seconds"),
        "abilities": abilities[:30],
        "stats": normalize_stats(cd.get("buffed_stats", {}).get("attribute", {}),
                                 cd.get("buffed_stats", {}).get("stats", {})),
        "simc": simc_version(report),
    }


def parse_profilesets(report: dict) -> list[dict]:
    ps = report.get("sim", {}).get("profilesets") or {}
    out = []
    for r in ps.get("results", []):
        out.append({
            "name": r["name"],
            "mean": r.get("mean"),
            "min": r.get("min"),
            "max": r.get("max"),
            "median": r.get("median"),
            "stddev": r.get("stddev"),
            "mean_error": r.get("mean_error") or r.get("mean_stddev"),
            "iterations": r.get("iterations"),
            # Present when the sim set profileset_output_data=stats.
            "stats": normalize_stats(st, st) if (st := (r.get("overrides") or {}).get("stats")) else None,
        })
    return out
