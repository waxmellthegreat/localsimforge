#!/usr/bin/env sh
# Build simc from the newest commit on GitHub, then roll the api and workers.
#
#   scripts/update_simc.sh              # newest commit on the default branch (midnight)
#   scripts/update_simc.sh <branch>     # newest commit on another branch
#   scripts/update_simc.sh <full sha>   # a specific commit (also how you roll back)
#
# Run it from cron, e.g. daily:  15 6 * * *  cd ~/LocalWowSim && scripts/update_simc.sh
set -eu
cd "$(dirname "$0")/.."

REPO=https://github.com/simulationcraft/simc.git
WANT=${1:-midnight}

case "$WANT" in
  *[!0-9a-f]*|"") SHA=$(git ls-remote "$REPO" "refs/heads/$WANT" | cut -f1) ;;
  *) SHA=$WANT ;;
esac
if [ ${#SHA} -ne 40 ]; then
  echo "Couldn't resolve '$WANT' to a full commit SHA" >&2
  exit 1
fi

CURRENT=$(grep -s '^SIMC_REF=' .env | cut -d= -f2 || true)
if [ "$SHA" = "$CURRENT" ] && docker image inspect "simforge:$SHA" >/dev/null 2>&1; then
  echo "Already on $SHA"
  exit 0
fi

echo "Building simc ${CURRENT:-none} -> $SHA (takes a few minutes)"
# Build first; if compiling fails, the running version stays up untouched.
SIMC_REF="$SHA" BUILD_THREADS="${BUILD_THREADS:-$(nproc)}" docker compose build api

# The desktop app sets this so the restart waits until no sim is running.
if [ "${SIMFORGE_HOLD_RESTART:-}" = 1 ]; then
  echo "@@BUILD_DONE"
  read -r _ || true
fi
echo "Restarting the server on $SHA"

touch .env
if grep -q '^SIMC_REF=' .env; then
  sed -i "s/^SIMC_REF=.*/SIMC_REF=$SHA/" .env
else
  echo "SIMC_REF=$SHA" >> .env
fi
docker compose up -d api worker
echo "Now running simc $SHA"
