# simforge

> **Installing on Windows?** Go straight to the [Windows install guide](windows/README.md).

Your own SimulationCraft sim site, running on your own PC: Quick Sim, Top Gear,
a droptimizer for this season's raid and Mythic+ loot, bonus-roll values and a
stat-weight surface, with a desktop app on top. A Python API takes a SimC addon
export, queues the sim, runs simc, and returns parsed results.

```
client ──POST /sims/*──▶ FastAPI ──enqueue──▶ Redis ──▶ RQ worker(s) ──▶ simc
   ▲                                                        │
   └──────────── GET /sims/{id} (status, progress, result) ◀┘   json2 report → parsed summary
```

## Getting started

**Windows:** follow [windows/README.md](windows/README.md). One setup script does
everything; no WSL or Git Bash needed.

**Linux / macOS:** you need Docker (with the Compose and Buildx plugins) and Python 3.10+.

```sh
git clone <this repo> && cd <repo>
cp .env.example .env              # then edit: threads, optional Blizzard key (below)
scripts/update_simc.sh            # compiles simc from source and starts the server (10-30 min the first time)
scripts/gui.sh                    # the desktop app
```

The server listens on http://localhost:8000 (API docs at `/docs`). Quick Sim,
Top Gear and the Stats tab work straight away. The Upgrades tab (droptimizer)
and Bonus Rolls also need a free Blizzard API key; see
[Upgrades tab](#upgrades-tab-droptimizer).

Each person runs their own copy with their own Blizzard key. Don't share your
`.env` (it holds your key and is git-ignored), and don't commit anything pulled
from Blizzard's API: their terms allow keeping it for 30 days at most and
forbid passing it on.

### Getting updates

```sh
git pull
docker compose up -d --build      # server code changes; simc stays cached
```

New simc builds come from **Update simc** in the app, or `scripts/update_simc.sh`
(`windows\update_simc.bat` on Windows). At the start of each new season,
`app/season.json` needs the new instances and item levels.

## Settings

Settings go in `.env` (all optional):

| Variable | Default | Meaning |
|---|---|---|
| `SIMC_REF` | `midnight` | simc commit (full SHA) or branch to compile |
| `BUILD_THREADS` | `4` | compiler jobs when building simc |
| `MARCH_NATIVE` | empty | `1` tunes simc for this CPU (image won't move to other machines) |
| `SIMC_THREADS` | `4` | threads per sim (and CPU limit per worker) |
| `SIMC_PROFILESET_THREADS` | `0` (off) | runs with many gear sets: `auto` picks threads per set from the set count; a number fixes it (`SIMC_THREADS ÷ this` sets run side by side) |
| `WORKER_MEMORY` | `8g` | worker memory limit; sets running side by side each need their own memory |
| `SIMC_TIMEOUT` | `1800` | seconds before a single simc run is killed |
| `MAX_COMBINATIONS` | `2000` | Top Gear refuses larger requests |
| `WORKERS` | `1` | worker replicas |

## Keeping simc current

simc is compiled from GitHub source inside the image build, pinned to one
commit. (The official `simulationcraftorg/simc` Docker images stopped updating
in October 2026, so they carry old game data.)

`scripts/update_simc.sh` looks up the newest commit on the `midnight` branch,
compiles it (a few minutes), and restarts the api and workers. If the compile
fails, nothing changes. Run it from cron to stay current.

```sh
scripts/update_simc.sh                 # newest commit
scripts/update_simc.sh <full sha>      # a specific commit, e.g. to roll back
```

Every result includes `simc.version`, `git_revision` and `wow_version`, so
you can tell which build produced it.

## Desktop app

```sh
scripts/gui.sh
```

The first run creates `.venv/` and installs PySide6 into it. The app talks to
the API at `http://localhost:8000` (set `SIMFORGE_API` to use another server),
so start the stack with `docker compose up -d` first. A dot in the bottom-right
corner shows whether the server is reachable.

Paste your `/simc` export (or open a saved file). The line under the box
confirms the character and counts equipped, bag and vault items. Then press
Quick Sim (Ctrl+Enter) or Top Gear (Ctrl+Shift+Enter). The window remembers
your last export, fight settings and window size.

Code: `gui/api_client.py` (HTTP), `gui/tasks.py` (background threads),
`gui/formatting.py` (result HTML), `gui/main_window.py` (layout and actions).

## Upgrades tab (droptimizer)

Sims this season's raid and Mythic+ drops against your gear. The loot tables
come from Blizzard's Game Data API (Encounter Journal), so it needs a free API
client from develop.battle.net in `.env`:

```
BLIZZARD_CLIENT_ID=...
BLIZZARD_CLIENT_SECRET=...
```

Check the setup (prints each instance found, its bosses and item counts):

```sh
docker compose exec api python -m app.blizzard check
```

Responses are cached in the `blizzard-cache` volume for a week. "Reload loot
tables" in the app fetches them again.

The season is defined in `app/season.json`: the raid and dungeon names (as the
Encounter Journal spells them) and the item-level presets. Update it when a new
season starts. Drops are simmed at the chosen item level with simc's `ilevel=`
override, without sockets or other bonus IDs the real drop might have.
Drops your class can't use, or with the wrong main stat, are skipped and listed
with the reason.

"Also sim catalyzed versions" adds, for every drop in a tier slot (head,
shoulders, chest, hands, legs), your class's tier piece for that slot carrying the
drop's secondary stats (`redirected_base_stats=`, the way the 12.1 Catalyst works
and the addon exports it). The tier sets come from simc's data for the season's
`tier` tag in `app/season.json` (e.g. `MID2`).

## Bonus rolls

"Bonus Rolls" rates one bonus roll on each boss ticked on the Upgrades tab: for
every raid difficulty (Normal, Heroic, Mythic) and, for dungeon bosses, the
highest Mythic+ end-of-dungeon reward. A roll gives a random item from the boss's
loot for your loot spec, so its value is the average over that pool of
max(0, DPS gain): non-upgrades count as 0 because you keep your gear. Each item
counts at its best slot (and catalyzed version if ticked); raid tier tokens
count as your tier piece for their slot (their slot is looked up from the Blizzard
item API once and cached).

Item levels per difficulty and boss are in `app/season.json` (`bonus_roll`,
`track_item_levels`). Not handled yet: items you already won from a boss (the
addon's `bonus_roll_items` line) are not removed from the pool.

## Stats tab (stat surface)

Shows how your DPS changes if the same total secondary rating were split
differently. The budget is your gear's crit + haste + mastery + versatility
rating (items, gems and enchants, as simc counts them). One stat is held at a
rating you choose (e.g. vers = 0); the rest is split between the other three in
10% (66 sims) or 5% (231 sims) steps. Each split is a profileset using simc's
`gear_<stat>_rating` overrides, so your items and their special effects stay
equipped and simc applies diminishing returns.

The **Stat plot** tab draws a triangle heatmap (each corner = 100% of one
stat, the ring = your gear's split) or a 3D surface; hover for exact numbers.
The Report tab lists the best splits with their noise (±).

## simc updates in the app

When the app starts it asks GitHub how far the server's simc commit is behind
the `midnight` branch, and if there are newer commits it shows a popup listing
them, with your class's commits (`[Mage]`, `[Fire]`...) and live game-data updates
first. "Don't remind me" silences it until newer commits appear. The status bar
keeps a line like "simc 32e64b4 · 2 days old · 6 new commits (1 Mage)" with
**What's new** and **Update simc**, which runs `scripts/update_simc.sh` and shows
its output. GitHub is asked at most once an hour (it allows 60 unauthenticated
requests an hour).

## Desktop app as an executable

```sh
sh scripts/build_app.sh
```

Builds `dist/simforge/simforge` with PyInstaller (about 270 MB, mostly Qt) and adds
"simforge" to your app menu. Rebuild after changing anything under `gui/`; server
changes under `app/` still go through `docker compose up -d --build`.

When the server isn't running, the app shows a **Start server** button that runs
`docker compose up -d` in this folder (the build records where it is; if the folder
moves, the app asks once).

## API

| Method | Path | Body |
|---|---|---|
| `POST` | `/parse` | `{addon}` — returns the character and every item with its `key` (for checkboxes) |
| `POST` | `/sims/quick` | `{addon, options}` |
| `POST` | `/sims/top-gear` | `{addon, options, include?: [item keys], copy_enchants?: true}` |
| `GET` | `/sims/{id}` | status `queued`/`started`/`finished`/`failed`, `progress`, `result` |
| `GET` | `/health` | |

`options` (all optional): `fight_style` (Patchwerk, DungeonSlice, HecticAddCleave, ...),
`desired_targets`, `max_time`, `vary_combat_length`, `target_error`, `iterations`.

```sh
curl -s localhost:8000/sims/top-gear -H 'content-type: application/json' \
  -d "$(jq -Rs '{addon: .}' < my_simc_export.txt)"
curl -s localhost:8000/sims/<id> | jq '.progress, .result.sets[:5]'
```

Interactive docs are at http://localhost:8000/docs.

## How Top Gear works

1. `addon_parser.py` reads equipped gear plus the commented `### Gear from Bags`
   and `### Weekly Reward Choices` sections.
2. `profile_builder.generate_combinations` builds every valid set: rings and
   trinkets as unordered pairs with different item IDs, at most one vault item,
   and bag items borrow the enchant from the equipped item in that slot.
3. All sets go into one simc run as `profileset`s, which is much faster
   than one run per set.
4. It runs in stages, like Raidbots' Smart Sim: everything at 1% target error,
   the top 40 at 0.3%, the top 10 at 0.1% (`jobs.DEFAULT_STAGES`). Stages that
   wouldn't cut anything are skipped.

Not handled yet, because they need item data: unique-equipped categories
(e.g. embellishment limits), switching between a two-hander and dual-wield or
off-hand, and armor type or primary stat checks.

## Safety

The addon string ends up in a simc input file, and simc has options that
write files (`output=`, `html=`, `save=`, `json2=`). The parser only allows
known character keys and gear slots, and checks every value's characters.
Anything else gets a 422. Output paths are added by the runner, never taken
from user input. With `SIMC_RUNNER=docker`, each sim runs in its own
`--network none --read-only` container.

## Development

```sh
pip install -r requirements.txt pytest httpx fakeredis
pytest                                   # unit + API tests
SIMC_PATH=/path/to/simc pytest           # also runs real sims
```

To run against a local simc instead of the baked-in binary, set
`SIMC_RUNNER=local SIMC_PATH=...`. To start one container per sim from a
specific tag, set `SIMC_RUNNER=docker SIMC_IMAGE=simulationcraftorg/simc:<tag>`.
The worker then needs Docker access, and a mounted Docker socket gives root on
the host, so prefer the baked-in binary on a public server.

## Next steps

- **Persistence**: RQ keeps results in Redis for `RESULT_TTL` (7 days). Add
  Postgres for permanent report links.
- **Frontend**: `/parse` already returns what an item-picker UI needs.

## Credits and licenses

- Built largely with [Claude](https://claude.ai) (Anthropic's AI assistant), with
  design, testing and direction by waxmellthegreat.
- [SimulationCraft](https://github.com/simulationcraft/simc) (GPL-3.0) does all the
  simulating; it's compiled from its source during the Docker build.
- Loot tables come from the [Blizzard Game Data API](https://develop.battle.net/)
  under its terms of use, fetched with each user's own key.
- simforge's own code is under the [MIT License](LICENSE). SimulationCraft keeps its own
  GPL-3.0 license; the Docker image you build contains it, so if you hand that image
  to someone, point them to simc's source too.
- Not affiliated with or endorsed by Blizzard Entertainment or Raidbots.
  World of Warcraft is a trademark of Blizzard Entertainment.
