# SimForge on Windows

Everything that sims (the API, the job queue and simc itself) runs in Docker, exactly as on
Linux. This folder holds the Windows side: a one-time setup, the simc updater, and a launcher
for the desktop app. Nothing here needs Git Bash or WSL.

## What you need

1. **Docker Desktop**: https://www.docker.com/products/docker-desktop/
   Install it with the default WSL 2 backend, start it, and wait for "Engine running".
2. **Python 3.10 or newer**: https://www.python.org/downloads/
   In the installer, tick **"Add python.exe to PATH"**.
3. **This folder**, cloned with Git or downloaded as a ZIP and unpacked somewhere like
   `C:\Users\you\LocalWowSim`.

## Set up (once)

Double-click **`windows\setup.bat`**. It:

1. checks that Docker Desktop is running,
2. creates `.env` with your CPU's thread count, and asks for an optional Blizzard API key,
3. compiles simc from source and starts the server (**10 to 30 minutes the first time**;
   compiler warnings scrolling past are normal),
4. installs the desktop app's Python packages into `.venv`,
5. adds a **SimForge** shortcut to the Start menu and the Desktop.

Running it again is safe; it skips what's already done.

### Blizzard API key (for the Droptimizer)

Raid and dungeon loot tables come from Blizzard's Game Data API, which needs a free key.
Create a client at https://develop.battle.net/access/clients (any name; no redirect URL),
then paste the ID and secret when setup asks, or add them to `.env` later:

```
BLIZZARD_CLIENT_ID=...
BLIZZARD_CLIENT_SECRET=...
```

Quick Sim, Top Gear and the stat tools work without it.

## Everyday use

- **Start the app** from the Start menu or Desktop shortcut, or `windows\simforge.bat`.
  If the server isn't running (say, after a reboot), click **Start server** in the app,
  or make Docker Desktop start with Windows and the containers come back on their own.
- **Update simc** with the app's **Update simc** button, or `windows\update_simc.bat`.
  It builds the newest simc first and only then restarts the server, so a failed build
  changes nothing. To go back to an older build: `windows\update_simc.bat <full commit sha>`.
- **Command line** (optional): `py scripts\sim.py health`, `py scripts\sim.py quick me.txt`,
  `py scripts\sim.py topgear me.txt`.
- **Get new SimForge code**: `git pull` (or download the ZIP again over the top), then
  `docker compose up -d --build` in this folder for server changes.

## Settings

`.env` in the project folder (not this one). The useful ones:

| Setting | Meaning |
|---|---|
| `SIMC_THREADS` | threads per sim; setup uses all of them |
| `WORKERS` | sims that run at once; keep `WORKERS × SIMC_THREADS` at or below your thread count |
| `WORKER_MEMORY` | memory limit per worker (default `8g`) |
| `PGO=0` | build simc in about half the time, with somewhat slower sims |
| `MARCH_NATIVE=1` | tune simc for this exact CPU |

Docker Desktop gives its Linux VM half your RAM by default. If big Top Gear runs fail
with out-of-memory errors, raise it in `%UserProfile%\.wslconfig`:

```
[wsl2]
memory=16GB
```

then run `wsl --shutdown` and restart Docker Desktop.

## Troubleshooting

- **"Docker is installed but not running"**: start Docker Desktop and wait for "Engine running".
- **`py` or `python` isn't recognized**: reinstall Python with "Add python.exe to PATH" ticked.
- **The build stops with `error:` lines**: run `windows\update_simc.bat` again (network
  hiccups during the source download are the usual cause). If it keeps failing, the newest
  simc commit may be broken; try again tomorrow, or pin an older commit.
- **Shell scripts in `scripts\`** (`*.sh`) are for Linux. The Windows equivalents are in
  this folder; the `diag_*.sh` scripts work from Git Bash if you need them.
