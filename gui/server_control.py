"""Find the project folder and start the Docker stack from the app."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# Written next to the executable by scripts/build_app.sh: the folder the app was built from.
PROJECT_HINT = "project_dir.txt"


def resource_path(name: str) -> Path:
    """A file bundled with the app (PyInstaller unpacks data under sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / name


def is_project(path: str | Path | None) -> bool:
    return bool(path) and (Path(path) / "docker-compose.yml").is_file()


def guess_project_dir(saved: str | None = None) -> str | None:
    """Where docker-compose.yml lives: env var, saved setting, build hint, or the source tree."""
    candidates = [os.environ.get("SIMFORGE_PROJECT"), saved]
    if getattr(sys, "frozen", False):
        hint = Path(sys.executable).resolve().parent / PROJECT_HINT
        if hint.is_file():
            candidates.append(hint.read_text().strip())
    else:
        candidates.append(str(Path(__file__).resolve().parent.parent))
    return next((str(Path(c)) for c in candidates if is_project(c)), None)


def start_stack(project_dir: str, timeout: int = 300) -> str:
    """docker compose up -d in the project folder. Returns its output; raises on failure."""
    try:
        # CREATE_NO_WINDOW: on Windows, don't flash a console window from the desktop app.
        proc = subprocess.run(["docker", "compose", "up", "-d"], cwd=project_dir,
                              capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError as e:
        raise RuntimeError("The docker command wasn't found. Is Docker installed?"
                           + (" (Docker Desktop on Windows)" if os.name == "nt" else "")) from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"docker compose up didn't finish within {timeout}s") from e
    out = (proc.stdout + proc.stderr).strip()
    if proc.returncode != 0:
        if "permission denied" in out.lower() and "docker.sock" in out:
            out += ("\n\nYour user can't talk to Docker. Run: sudo usermod -aG docker $USER, "
                    "then log out and back in.")
        elif os.name == "nt" and ("dockerDesktopLinuxEngine" in out or "docker daemon" in out.lower()):
            out += "\n\nDocker Desktop isn't running. Start it, wait for \"Engine running\", then try again."
        elif "Cannot connect to the Docker daemon" in out:
            out += "\n\nThe Docker service isn't running. Run: sudo systemctl enable --now docker"
        raise RuntimeError(out or f"docker compose up failed (exit {proc.returncode})")
    return out
