#!/usr/bin/env sh
# Run simc inside the worker container with a few test inputs to see what crashes.
#   sh scripts/diag_simc.sh
cd "$(dirname "$0")/.."
docker compose cp tests/fixtures/real_export_fire_mage.txt worker:/tmp/fixture.txt >/dev/null || exit 1
docker compose exec -T worker sh -s <<'EOF'
cd /srv
echo "== simc"; /opt/simc/simc 2>&1 | head -1
echo "== cpu"; grep -m1 "model name" /proc/cpuinfo
python - <<'PY'
import os
from app.addon_parser import parse_addon_string
from app.profile_builder import SimOptions, build_quick_sim, build_profileset_sim, generate_combinations
os.chdir("/tmp")
c = parse_addon_string(open("/tmp/fixture.txt").read())
combos = generate_combinations(c, include_keys={i.key for i in c.bag_items if i.group in ("neck", "trinket")})
opts = SimOptions(target_error=5.0)
open("q.simc", "w").write(build_quick_sim(c, opts) + "threads=1\n")
open("q4.simc", "w").write(build_quick_sim(c, opts) + "threads=4\n")
open("p2.simc", "w").write(build_profileset_sim(c, opts, combos[:2], 5.0) + "threads=1\n")
open("p2t.simc", "w").write(build_profileset_sim(c, opts, combos[:2], 5.0) + "threads=4\n")
open("p2w.simc", "w").write(build_profileset_sim(c, opts, combos[:2], 5.0) + "threads=4\nprofileset_work_threads=1\n")
print(f"(made inputs; {len(combos)} combos available)")
PY
cd /tmp
for f in q q4 p2 p2t p2w; do
  /opt/simc/simc $f.simc > $f.out 2>&1
  code=$?
  last=$(grep -v "Not Yet Verified" $f.out | grep -v '^\s*$' | tail -1 | cut -c1-90)
  echo "== $f.simc: exit $code | $last"
done
EOF
