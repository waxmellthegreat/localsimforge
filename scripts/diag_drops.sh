#!/usr/bin/env sh
# Sim each current-season raid drop on its own inside the worker, to find one that crashes simc.
#   sh scripts/diag_drops.sh [item level] [all]     ("all" adds the Mythic+ dungeons)
# Uses the cached loot tables (no Blizzard API calls).
cd "$(dirname "$0")/.."
ILVL=${1:-318}
SCOPE=${2:-raid}
docker compose cp tests/fixtures/real_export_fire_mage.txt worker:/tmp/fixture.txt >/dev/null || exit 1
docker compose exec -T -e ILVL="$ILVL" -e SCOPE="$SCOPE" worker sh -s <<'EOF'
cd /srv
python - <<'PY'
import os, subprocess
from app import blizzard
from app.addon_parser import parse_addon_string
from app.droptimizer import build_combinations, collect_drops
from app.profile_builder import SimOptions, build_profileset_sim

ilvl = int(os.environ["ILVL"])
char = parse_addon_string(open("/tmp/fixture.txt").read())
season = blizzard.season_sources("us")
raid = [s for s in season["sources"] if os.environ["SCOPE"] == "all" or s["kind"] == "raid"]
combos, meta = build_combinations(char, collect_drops(char, raid, None), ilvl)
opts = SimOptions(target_error=5.0)


def run(name, combos_):
    path = f"/tmp/{name}.simc"
    with open(path, "w") as f:
        f.write(build_profileset_sim(char, opts, combos_, 5.0) + "threads=4\n")
    p = subprocess.run(["/opt/simc/simc", path], capture_output=True, text=True)
    return p.returncode, path


print(f"{len(combos)} sims at item level {ilvl}")
bad = []
for c in combos:
    code, path = run(c.name, [c])
    drop, slot = meta[c.name]
    if code != 0:
        bad.append(c)
        spec = " | ".join(f"{s}={it.spec}" for s, it in c.changes.items())
        print(f"CRASH exit {code}: {drop.name} ({drop.item_id}) in {slot} :: {spec}")
print(f"{len(bad)} of {len(combos)} single drops crashed")
code, _ = run("all", combos)
print(f"all {len(combos)} together: exit {code}")
PY
EOF
