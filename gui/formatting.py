"""Turn API results into HTML for the output box (Qt's rich-text subset)."""
from __future__ import annotations

from html import escape

GOOD = "#3fb950"
BAD = "#f85149"
MUTED = "#8b949e"

STYLE = f"""
<style>
  body {{ font-size: 10pt; }}
  h2 {{ margin: 0 0 2px 0; }}
  .muted {{ color: {MUTED}; }}
  table {{ border-collapse: collapse; margin-top: 6px; }}
  th {{ text-align: left; padding: 3px 10px 3px 0; color: {MUTED}; font-weight: normal;
        border-bottom: 1px solid {MUTED}; }}
  td {{ padding: 3px 10px 3px 0; vertical-align: top; }}
  td.num {{ text-align: right; font-family: monospace; }}
</style>
"""

SOURCE_LABEL = {"equipped": "equipped", "bag": "bags", "vault": "vault", "empty": "removed"}


def _n(v, fmt="{:,.0f}"):
    return fmt.format(v) if isinstance(v, (int, float)) else "–"


def _delta(v, pct):
    color = GOOD if v > 0 else BAD if v < 0 else MUTED
    return (f'<td class="num" style="color:{color}">{v:+,.0f}</td>'
            f'<td class="num" style="color:{color}">{pct:+.2f}%</td>')


def _primary(stats):
    prim = stats["primary"]
    key = max(("strength", "agility", "intellect"), key=lambda k: prim.get(k) or 0)
    return key, prim.get(key)


def stats_cells(stats) -> str:
    if not stats:
        return '<td colspan="5" class="muted">–</td>'
    _, value = _primary(stats)
    cells = [f'<td class="num">{_n(value)}</td>']
    for name in ("crit", "haste", "mastery", "versatility"):
        cells.append(f'<td class="num">{_n(stats["secondary"][name]["pct"], "{:.1f}%")}</td>')
    return "".join(cells)


def stats_header(stats) -> str:
    key = _primary(stats)[0][:3].title() if stats else "Main"
    return "".join(f"<th>{h}</th>" for h in (key, "Crit", "Haste", "Mast", "Vers"))


def version_line(simc: dict) -> str:
    if not simc:
        return ""
    return (f'<p class="muted">simc {escape(str(simc.get("version")))} '
            f'({escape(str(simc.get("git_revision")))}) · WoW {escape(str(simc.get("wow_version")))} '
            f'· hotfixes {escape(str(simc.get("hotfix_date")))}</p>')


def quick_html(payload: dict) -> str:
    s = payload["result"]
    dps = s["dps"]
    err = (dps.get("mean_std_dev") or 0) * 1.96
    out = [STYLE,
           f"<h2>{escape(s['name'])} · {escape(s['spec'] or '')}</h2>",
           f"<p><span style='font-size:16pt'><b>{_n(dps['mean'])}</b> DPS</span> "
           f"<span class='muted'>± {_n(err)} · {_n(s.get('iterations'))} iterations · "
           f"{payload.get('elapsed', 0):.1f}s</span></p>",
           version_line(s.get("simc"))]
    if s.get("stats"):
        out.append("<table><tr>" + stats_header(s["stats"]) + "</tr><tr>" + stats_cells(s["stats"]) + "</tr></table>")
    abilities = [a for a in s.get("abilities", []) if a.get("share") and a.get("dps")]
    if abilities:
        out.append("<table><tr><th>Ability</th><th>DPS</th><th>Share</th></tr>")
        for a in abilities[:15]:
            out.append(f"<tr><td>{escape(a['name'] or '?')}</td>"
                       f"<td class='num'>{_n(a['dps'])}</td>"
                       f"<td class='num'>{a['share'] * 100:.1f}%</td></tr>")
        out.append("</table>")
    return "".join(out)


def _changes(changes) -> str:
    rows = []
    for c in changes:
        if c.get("source") == "empty":
            rows.append(f"<span class='muted'>{escape(c['slot'])}</span> <i>empty</i> "
                        f"<span class='muted'>(two-handed weapon)</span>")
            continue
        name = escape(c.get("name") or f"item {c.get('spec', '')[:30]}")
        ilvl = c.get("ilevel") or "?"
        src = SOURCE_LABEL.get(c.get("source"), c.get("source"))
        rows.append(f"<span class='muted'>{escape(c['slot'])}</span> {name} "
                    f"<span class='muted'>({ilvl}, {src})</span>")
    return "<br>".join(rows)


def topgear_html(payload: dict, limit: int = 25) -> str:
    base = payload["baseline"]
    sets = payload.get("sets", [])
    out = [STYLE,
           f"<h2>Top Gear · {escape(base['name'])} · {escape(base['spec'] or '')}</h2>",
           f"<p class='muted'>{payload.get('combinations', 0)} gear sets · "
           f"{payload.get('stages_run', 0)} stages · {payload.get('elapsed', 0):.0f}s</p>",
           version_line(base.get("simc"))]
    if not sets:
        out.append(f"<p>{escape(payload.get('message', 'No alternative gear to compare.'))}</p>")
        return "".join(out)

    best = sets[0]
    if best["delta"] > 0:
        out.append(f"<p>Best upgrade: <b style='color:{GOOD}'>{best['delta']:+,.0f} DPS "
                   f"({best['delta_pct']:+.2f}%)</b></p>")
    else:
        out.append("<p><b>Your equipped gear is already the best of these options.</b></p>")

    head = stats_header(base.get("stats"))
    out.append(f"<table><tr><th>#</th><th>DPS</th><th>Δ</th><th>Δ%</th>{head}<th>Changes</th></tr>")
    out.append(f"<tr><td class='muted'>–</td><td class='num'><b>{_n(base['dps']['mean'])}</b></td>"
               f"<td></td><td></td>{stats_cells(base.get('stats'))}<td class='muted'>equipped</td></tr>")
    for i, s in enumerate(sets[:limit], 1):
        out.append(f"<tr><td class='muted'>{i}</td><td class='num'>{_n(s['dps'])}</td>"
                   f"{_delta(s['delta'], s['delta_pct'])}{stats_cells(s.get('stats'))}"
                   f"<td>{_changes(s['changes'])}</td></tr>")
    out.append("</table>")
    if len(sets) > limit:
        out.append(f"<p class='muted'>…and {len(sets) - limit} more sets.</p>")
    return "".join(out)


def error_html(message: str) -> str:
    return (STYLE + f"<h2 style='color:{BAD}'>Sim failed</h2>"
            f"<p style='white-space: pre-wrap; font-family: monospace'>{escape(message)}</p>")


def parse_summary(p: dict) -> str:
    spec = f"{p['spec'] or ''} {p['class']}".replace("_", " ").strip().title()
    return (f"{p['name']} · {spec} · "
            f"{len(p['equipped'])} equipped, {len(p['bags'])} in bags, {len(p['vault'])} in vault")


SLOT_LABEL = {"finger1": "ring", "finger2": "ring", "trinket1": "trinket", "trinket2": "trinket",
              "main_hand": "main hand", "off_hand": "off hand"}


def droptimizer_html(payload: dict, limit: int = 40) -> str:
    base = payload["baseline"]
    drops = payload.get("drops", [])
    out = [STYLE,
           f"<h2>Upgrades · {escape(base['name'])} · {escape(base['spec'] or '')}</h2>",
           f"<p class='muted'>{len(drops)} drops simmed at item level {payload.get('ilevel')} · "
           f"{payload.get('stages_run', 0)} stages · {payload.get('elapsed', 0):.0f}s · "
           f"equipped {_n(base['dps']['mean'])} DPS</p>",
           version_line(base.get("simc"))]
    if not drops:
        out.append(f"<p>{escape(payload.get('message', 'No usable drops.'))}</p>")
    else:
        ups = [d for d in drops if d["delta"] > 0]
        if ups:
            best_name = escape(ups[0]["name"]) + (" (catalyzed)" if ups[0].get("catalyzed") else "")
            out.append(f"<p><b style='color:{GOOD}'>{len(ups)} upgrade{'s' if len(ups) != 1 else ''}</b> "
                       f"· best: {best_name} from {escape(ups[0]['boss'])} "
                       f"(<b style='color:{GOOD}'>{ups[0]['delta']:+,.0f} DPS</b>)</p>")
        else:
            out.append("<p><b>None of these drops beat your current gear at this item level.</b></p>")

        bosses = payload.get("bosses") or []
        if bosses:
            out.append("<p><b>Best drop per boss</b></p><table><tr><th>Boss</th><th>Best drop</th>"
                       "<th>Δ</th><th>Δ%</th><th>Upgrades</th></tr>")
            for b in bosses:
                r = b["best"]
                cat = " <span class='muted'>(catalyzed)</span>" if r.get("catalyzed") else ""
                out.append(f"<tr><td>{escape(b['boss'])}<br><span class='muted'>{escape(b['source'])}</span></td>"
                           f"<td>{escape(r['name'])}{cat}</td>{_delta(r['delta'], r['delta_pct'])}"
                           f"<td class='num'>{b['upgrades']}</td></tr>")
            out.append("</table>")

        head = stats_header(base.get("stats"))
        out.append(f"<p><b>All drops</b></p><table><tr><th>#</th><th>Item</th><th>Slot</th><th>Boss</th>"
                   f"<th>DPS</th><th>Δ</th><th>Δ%</th>{head}</tr>")
        out.append(f"<tr><td class='muted'>–</td><td class='muted'>equipped</td><td></td><td></td>"
                   f"<td class='num'><b>{_n(base['dps']['mean'])}</b></td><td></td><td></td>"
                   f"{stats_cells(base.get('stats'))}</tr>")
        for i, d in enumerate(drops[:limit], 1):
            mark = "" if d.get("precise") else " <span class='muted' title='rough estimate'>≈</span>"
            extra = ""
            if d.get("catalyzed"):
                extra += f"<br><span class='muted'>→ catalyzed into {escape(d['catalyzed'])}</span>"
            if any(c.get("source") == "empty" for c in d.get("changes", [])):
                extra = "<br><span class='muted'>off hand empty (two-handed)</span>"
            out.append(f"<tr><td class='muted'>{i}</td><td>{escape(d['name'])}{extra}</td>"
                       f"<td class='muted'>{SLOT_LABEL.get(d['slot'], d['slot'])}</td>"
                       f"<td class='muted'>{escape(d['boss'])}</td>"
                       f"<td class='num'>{_n(d['dps'])}{mark}</td>{_delta(d['delta'], d['delta_pct'])}"
                       f"{stats_cells(d.get('stats'))}</tr>")
        out.append("</table>")
        if len(drops) > limit:
            out.append(f"<p class='muted'>…and {len(drops) - limit} more.</p>")
        if any(not d.get("precise") for d in drops):
            out.append("<p class='muted'>≈ rough estimate: only the leading drops are re-simmed precisely.</p>")

    skipped = payload.get("skipped") or []
    if skipped:
        out.append(f"<p class='muted'>Skipped {len(skipped)} drops: " +
                   "; ".join(f"{escape(s['name'])} ({escape(s['reason'])})" for s in skipped[:30]) +
                   ("…" if len(skipped) > 30 else "") + "</p>")
    out.append("<p class='muted'>Drops are simmed without sockets or extra bonus stats "
               "the real item might roll.</p>")
    return "".join(out)


STAT_LABEL = {"crit": "Crit", "haste": "Haste", "mastery": "Mastery", "versatility": "Vers"}


def stat_html(payload: dict, limit: int = 15) -> str:
    base = payload["baseline"]
    pts = payload.get("points", [])
    free = payload["free"]
    budget = payload["budget"]
    held = f"{STAT_LABEL[payload['hold']]} held at {payload['hold_value']:,} rating"
    out = [STYLE,
           f"<h2>Stat surface · {escape(base['name'])} · {escape(base['spec'] or '')}</h2>",
           f"<p class='muted'>{held} · {len(pts)} splits in {payload['step']}% steps · "
           f"{payload.get('elapsed', 0):.0f}s · equipped {_n(base['dps']['mean'])} DPS</p>",
           version_line(base.get("simc"))]
    r = budget["ratings"]
    out.append("<p>Your secondary rating from gear: " +
               " · ".join(f"{STAT_LABEL[s]} {r[s]:,.0f}" for s in STAT_LABEL) +
               f" = <b>{budget['total']:,.0f}</b></p>")
    if not pts:
        return "".join(out) + "<p>No results.</p>"
    best = pts[0]
    split = " · ".join(f"{STAT_LABEL[s]} {best['pct'][s]}%" for s in free)
    color = GOOD if best["delta"] > 0 else MUTED
    out.append(f"<p>Best split: <b>{split}</b> → {_n(best['dps'])} DPS "
               f"(<b style='color:{color}'>{best['delta']:+,.0f}, {best['delta_pct']:+.2f}%</b> vs your gear)</p>")
    if not payload.get("holds_current"):
        out.append(f"<p class='muted'>Your gear has {r[payload['hold']]:,.0f} {STAT_LABEL[payload['hold']]}, "
                   f"so the comparison also includes moving that difference.</p>")
    out.append("<table><tr><th>#</th>" + "".join(f"<th>{STAT_LABEL[s]} %</th>" for s in free) +
               "<th>DPS</th><th>Δ</th><th>Δ%</th><th>±</th>" +
               "".join(f"<th>{STAT_LABEL[s]} in-game</th>" for s in STAT_LABEL) + "</tr>")
    for i, p in enumerate(pts[:limit], 1):
        sp = p.get("stat_pct") or {}
        out.append(f"<tr><td class='muted'>{i}</td>" +
                   "".join(f"<td class='num'>{p['pct'][s]}</td>" for s in free) +
                   f"<td class='num'>{_n(p['dps'])}</td>{_delta(p['delta'], p['delta_pct'])}"
                   f"<td class='num muted'>{_n(p['dps_error'])}</td>" +
                   "".join(f"<td class='num'>{_n(sp.get(s), '{:.1f}%')}</td>" for s in STAT_LABEL) + "</tr>")
    out.append("</table>")
    if len(pts) > limit:
        out.append(f"<p class='muted'>…and {len(pts) - limit} more splits (see the Stat plot tab).</p>")
    out.append("<p class='muted'>Splits that differ by less than the ± column are within noise. "
               "In-game % includes diminishing returns and stats that don't come from gear.</p>")
    return "".join(out)


def bonus_roll_html(payload: dict) -> str:
    base = payload["baseline"]
    pools = payload.get("pools", [])
    out = [STYLE,
           f"<h2>Bonus rolls · {escape(base['name'])} · {escape(base['spec'] or '')}</h2>",
           f"<p class='muted'>{payload.get('sims', 0)} sims · {payload.get('elapsed', 0):.0f}s · "
           f"equipped {_n(base['dps']['mean'])} DPS"
           + (" · catalyzed versions counted" if payload.get("catalyst") else "") + "</p>",
           version_line(base.get("simc"))]
    if not pools:
        return "".join(out) + f"<p>{escape(payload.get('message', 'No results.'))}</p>"

    ranked = sorted(pools, key=lambda r: r["mean"], reverse=True)
    top = ranked[0]
    if top["mean"] > 0:
        out.append(f"<p>Best roll: <b>{escape(top['boss'])} ({escape(top['difficulty'])})</b>: "
                   f"<b style='color:{GOOD}'>{top['mean']:+,.0f} DPS</b> expected per roll "
                   f"({top['mean_pct']:+.2f}%), {top['p_upgrade'] * 100:.0f}% chance of an upgrade</p>")
    else:
        out.append("<p><b>No roll is expected to upgrade your gear at these item levels.</b></p>")

    def cell(r):
        if not r:
            return "<td class='muted'>–</td>"
        if not r["pool_size"]:
            return "<td class='muted'>no items for you</td>"
        color = GOOD if r["mean"] > 0 else MUTED
        best = r.get("best") or {}
        tip = escape(f"ilvl {r['ilevel']} · {r['pool_size']} items for you · best: "
                     f"{best.get('name', '-')} ({best.get('delta', 0):+,.0f})")
        return (f"<td class='num' title='{tip}'><span style='color:{color}'>{r['mean']:+,.0f}</span>"
                f"<br><span class='muted'>{r['p_upgrade'] * 100:.0f}% · {r['pool_size']} items</span></td>")

    for kind, title in (("raid", "Raid"), ("dungeon", "Mythic+ dungeons")):
        rows = [r for r in pools if r["kind"] == kind]
        if not rows:
            continue
        diffs = list(dict.fromkeys(r["difficulty"] for r in rows))
        bosses = list(dict.fromkeys((r["source"], r["boss"]) for r in rows))
        by = {(r["source"], r["boss"], r["difficulty"]): r for r in rows}
        out.append(f"<p><b>{title}</b> <span class='muted'>· expected DPS per roll, "
                   f"chance of an upgrade, items in the pool for you</span></p>")
        head = "".join(f"<th>{escape(d)} <span class='muted'>"
                       f"({rows[[r['difficulty'] for r in rows].index(d)]['ilevel']})</span></th>"
                       if kind == "dungeon" else f"<th>{escape(d)}</th>" for d in diffs)
        out.append(f"<table><tr><th>Boss</th>{head}<th>Best item (top difficulty)</th></tr>")
        for src, boss in bosses:
            cells = "".join(cell(by.get((src, boss, d))) for d in diffs)
            last = by.get((src, boss, diffs[-1])) or {}
            best = last.get("best") or {}
            best_txt = (f"{escape(best['name'])} <span class='muted'>({best['delta']:+,.0f})</span>"
                        if best else "<span class='muted'>–</span>")
            out.append(f"<tr><td>{escape(boss)}<br><span class='muted'>{escape(src)}</span></td>"
                       f"{cells}<td>{best_txt}</td></tr>")
        out.append("</table>")

    noise = payload.get("noise")
    out.append("<p class='muted'>Expected value = average over the items this boss can give your loot spec, "
               "counting non-upgrades as 0 (you keep your gear). Tier tokens count as your tier piece. "
               + (f"Each sim is ±{noise:,.0f} DPS, so small positive averages can be noise. " if noise else "")
               + "Item levels come from app/season.json; items you already won from a boss are not excluded "
               "yet, and every roll is assumed to give an item.</p>")
    if payload.get("crashed"):
        out.append(f"<p class='muted'>Left out (simc crashed on them): {escape(', '.join(payload['crashed']))}</p>")
    return "".join(out)
