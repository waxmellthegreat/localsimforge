#!/usr/bin/env python3
"""Tiny client for the local sim API (standard library only).

  python3 scripts/sim.py health
  python3 scripts/sim.py quick   tests/fixtures/fire_mage_addon.txt
  python3 scripts/sim.py topgear me.txt
  python3 scripts/sim.py topgear me.txt --fight DungeonSlice
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

API = "http://localhost:8000"


def call(method, path, body=None, retries=15):
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(retries):
        req = urllib.request.Request(API + path, data=data, method=method,
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(f"HTTP {e.code}: {e.read().decode()}")
        except (urllib.error.URLError, ConnectionError) as e:
            # The API may still be starting (e.g. right after a rebuild); wait and retry.
            if attempt == retries - 1:
                sys.exit(f"Can't reach {API}: {getattr(e, 'reason', e)}. Is it running? (docker compose ps)")
            if attempt == 0:
                print("Waiting for the API to start...", flush=True)
            time.sleep(2)


def wait(job_id):
    last = None
    while True:
        d = call("GET", f"/sims/{job_id}")
        p = d.get("progress") or {}
        line = f"{d['status']}: {p.get('message', '')}".strip(": ")
        if line != last:
            print(line, flush=True)
            last = line
        if d["status"] in ("finished", "failed", "canceled", "stopped"):
            return d
        time.sleep(2)


def stat_line(st):
    if not st:
        return ""
    prim = max(("strength", "agility", "intellect"), key=lambda k: st["primary"][k] or 0)
    sec = "  ".join(f"{k[:4].title()} {v['pct']:.1f}%" for k, v in st["secondary"].items())
    return f"{prim[:3].title()} {st['primary'][prim]:,.0f}  {sec}"


def show_quick(r):
    s = r["result"]
    print(f"\n{s['name']} ({s['spec']}): {s['dps']['mean']:,.0f} DPS "
          f"(±{s['dps']['mean_std_dev'] * 1.96:,.0f}), {s['iterations']} iterations, {r['elapsed']:.1f}s")
    print(f"simc {s['simc']['version']} ({s['simc']['git_revision']}), WoW {s['simc']['wow_version']}")
    print(f"Stats: {stat_line(s.get('stats'))}\n")
    for a in [a for a in s["abilities"] if a["share"] and a["dps"]][:12]:
        print(f"  {a['share'] * 100:5.1f}%  {a['dps']:>10,.0f}  {a['name']}")


def show_topgear(r):
    b = r["baseline"]
    print(f"\nEquipped: {b['dps']['mean']:,.0f} DPS | {r.get('combinations', 0)} sets, "
          f"{r.get('stages_run', 0)} stages, {r.get('elapsed', 0):.0f}s")
    print(f"           {stat_line(b.get('stats'))}\n")
    for i, s in enumerate(r["sets"][:10], 1):
        print(f"{i:2}. {s['dps']:>10,.0f}  {s['delta']:+8,.0f} ({s['delta_pct']:+.2f}%)  {stat_line(s.get('stats'))}")
        for c in s["changes"]:
            if c["source"] == "empty":
                print(f"      {c['slot']:<10} empty (two-handed weapon)")
                continue
            name = c["name"] or c["spec"]
            print(f"      {c['slot']:<10} {name} ({c['ilevel'] or '?'}) [{c['source']}]")
    if not r["sets"]:
        print(r.get("message", "No sets"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["health", "quick", "topgear"])
    ap.add_argument("addon_file", nargs="?")
    ap.add_argument("--fight", default="Patchwerk")
    ap.add_argument("--targets", type=int, default=1)
    ap.add_argument("--time", type=int, default=300)
    a = ap.parse_args()

    if a.kind == "health":
        print(call("GET", "/health"))
        return
    if not a.addon_file:
        ap.error("addon_file is required")

    addon = open(a.addon_file, encoding="utf-8").read()
    opts = {"fight_style": a.fight, "desired_targets": a.targets, "max_time": a.time}
    path = "/sims/quick" if a.kind == "quick" else "/sims/top-gear"
    job = call("POST", path, {"addon": addon, "options": opts})
    if "combinations" in job:
        print(f"{job['combinations']} gear sets to compare")
    d = wait(job["id"])
    if d["status"] != "finished":
        sys.exit(f"\nSim {d['status']}:\n{d.get('error', '')}")
    (show_quick if a.kind == "quick" else show_topgear)(d["result"])


if __name__ == "__main__":
    main()
