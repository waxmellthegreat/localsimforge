#!/usr/bin/env python3
"""One-time setup of SimForge on Windows. Safe to run again (it skips what's done).

  setup.bat                 everything: settings, simc build, server, desktop app, shortcuts
  setup.bat --no-build      skip building simc and starting the server
  setup.bat --no-shortcuts  don't add Start menu / Desktop shortcuts

Needs Python 3.10+ (python.org installer, "Add to PATH" ticked) and Docker Desktop (running).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import update_simc  # noqa: E402

WINDOWS = os.name == "nt"
VENV = ROOT / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")
VENV_PYW = VENV / ("Scripts/pythonw.exe" if WINDOWS else "bin/python")
ICON = HERE / "simforge.ico"


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def fail(msg: str) -> None:
    print(f"\nSetup stopped: {msg}", flush=True)
    raise SystemExit(1)


def check_python() -> None:
    if sys.version_info < (3, 10):
        fail(f"Python 3.10 or newer is needed (this is {sys.version.split()[0]}). "
             "Get it from https://www.python.org/downloads/")


def check_docker() -> None:
    step("Checking Docker")
    if not shutil.which("docker"):
        fail("the docker command wasn't found. Install Docker Desktop "
             "(https://www.docker.com/products/docker-desktop/), start it, then run setup again.")
    p = subprocess.run(["docker", "info"], capture_output=True, text=True,
                       creationflags=update_simc.NO_WINDOW)
    if p.returncode != 0:
        fail("Docker is installed but not running. Start Docker Desktop, wait until it says "
             "\"Engine running\", then run setup again.")
    p = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True,
                       creationflags=update_simc.NO_WINDOW)
    if p.returncode != 0:
        fail("Docker Compose isn't available. Update Docker Desktop.")
    print("Docker is running.")


def write_settings(interactive: bool) -> None:
    step("Settings (.env)")
    env = ROOT / ".env"
    if env.is_file():
        print(".env already exists; leaving it as is.")
        return
    cores = os.cpu_count() or 4
    text = (ROOT / ".env.example").read_text(encoding="utf-8").replace("\r\n", "\n")
    # Compiling uses 1-2 GB per job, so the build gets at most 8; sims get every thread.
    for key, value in (("BUILD_THREADS", min(cores, 8)), ("SIMC_THREADS", cores)):
        text = text.replace(f"{key}=4", f"{key}={value}")
    text = re.sub(r"^# SIMC_PROFILESET_THREADS=auto\s*#\s*(.*)$",
                  r"# \1\nSIMC_PROFILESET_THREADS=auto", text, flags=re.M)
    with open(env, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"Created .env using all {cores} CPU threads for sims.")

    print("\nThe Droptimizer (raid and dungeon drops) needs a free Blizzard API key.\n"
          "Make one at https://develop.battle.net/access/clients (any name; redirect URL not needed).\n"
          "Press Enter to skip; you can add BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET to .env later.")
    if not interactive:
        return
    cid = input("Blizzard client ID: ").strip()
    secret = input("Blizzard client secret: ").strip() if cid else ""
    if cid and secret:
        update_simc.set_env_value(env, "BLIZZARD_CLIENT_ID", cid)
        update_simc.set_env_value(env, "BLIZZARD_CLIENT_SECRET", secret)
        print("Saved.")


def build_server() -> None:
    step("Building simc and starting the server")
    print("The first build compiles simc from source: about 10 to 30 minutes depending on your CPU.\n"
          "Lots of compiler warnings are normal; only lines with 'error:' matter.", flush=True)
    if update_simc.main([]) != 0:
        fail("the simc build failed. The output above says why.")
    if update_simc.docker("compose", "up", "-d") != 0:
        fail("docker compose up failed. The output above says why.")
    print("Server is up at http://localhost:8000 (API docs at http://localhost:8000/docs).")


def install_gui() -> None:
    step("Installing the desktop app (Python packages)")
    if not VENV_PY.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
        subprocess.run([str(VENV_PY), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=True)
    subprocess.run([str(VENV_PY), "-m", "pip", "install", "-q", "-r",
                    str(ROOT / "requirements-gui.txt")], check=True)
    (VENV / ".installed").touch()
    print("Done.")


def make_icon() -> None:
    """simforge.ico for the shortcuts, from the app's PNG (Pillow comes with matplotlib)."""
    if ICON.exists():
        return
    code = ("import sys; from PIL import Image; "
            "Image.open(sys.argv[1]).save(sys.argv[2], sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])")
    subprocess.run([str(VENV_PY), "-c", code, str(ROOT / "gui/assets/simforge.png"), str(ICON)], check=False)


def make_shortcuts() -> None:
    step("Adding shortcuts")
    if not WINDOWS:
        print("(Not on Windows; skipping.)")
        return
    make_icon()
    ps = r"""
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {
  $s = $ws.CreateShortcut((Join-Path $dir 'SimForge.lnk'))
  $s.TargetPath = $env:SF_TARGET
  $s.Arguments = '-m gui'
  $s.WorkingDirectory = $env:SF_ROOT
  if (Test-Path $env:SF_ICON) { $s.IconLocation = $env:SF_ICON }
  $s.Description = 'WoW sims with SimulationCraft'
  $s.Save()
}
"""
    env = dict(os.environ, SF_TARGET=str(VENV_PYW), SF_ROOT=str(ROOT), SF_ICON=str(ICON))
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], env=env)
    if p.returncode == 0:
        print("Added SimForge to the Start menu and the Desktop.")
    else:
        print("Couldn't add shortcuts; start the app with windows\\simforge.bat instead.")


def main() -> int:
    ap = argparse.ArgumentParser(description="Set up SimForge on Windows")
    ap.add_argument("--no-build", action="store_true", help="skip building simc and starting the server")
    ap.add_argument("--no-shortcuts", action="store_true", help="don't add Start menu / Desktop shortcuts")
    ap.add_argument("--yes", action="store_true", help="don't ask questions (skip the Blizzard key)")
    args = ap.parse_args()

    check_python()
    if not args.no_build:
        check_docker()
    write_settings(interactive=not args.yes and sys.stdin.isatty())
    if not args.no_build:
        build_server()
    install_gui()
    if not args.no_shortcuts:
        make_shortcuts()
    step("All set")
    print("Start SimForge from the Start menu or Desktop, or run windows\\simforge.bat.\n"
          "Paste your in-game /simc export into it and pick a sim.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
