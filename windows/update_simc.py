#!/usr/bin/env python3
"""Build simc from the newest commit on GitHub, then restart the api and workers.

Windows version of scripts/update_simc.sh (works on Linux and macOS too).
Needs only Python 3.10+ and Docker Desktop; no Git or bash.

  py windows\\update_simc.py              newest commit on the default branch (midnight)
  py windows\\update_simc.py <branch>     newest commit on another branch
  py windows\\update_simc.py <full sha>   a specific commit (also how you roll back)

Run it from Task Scheduler to stay current, e.g. daily:
  schtasks /Create /SC DAILY /ST 06:15 /TN "SimForge simc update" ^
    /TR "py C:\\path\\to\\LocalWowSim\\windows\\update_simc.py"
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "simulationcraft/simc"
DEFAULT_BRANCH = "midnight"
SHA_RE = re.compile(r"[0-9a-f]{40}")

# Keep docker from opening a console window when the desktop app runs this script.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def say(msg: str) -> None:
    print(msg, flush=True)


def resolve(want: str) -> str:
    """A branch name or full SHA -> full SHA (via GitHub's API, so Git isn't needed)."""
    if SHA_RE.fullmatch(want):
        return want
    if re.search(r"[^0-9A-Za-z._/-]", want):
        raise SystemExit(f"'{want}' isn't a branch name or full commit SHA")
    url = f"https://api.github.com/repos/{REPO}/commits/{want}"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github.sha",
                                               "User-Agent": "simforge-update"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            sha = r.read().decode().strip()
    except (urllib.error.URLError, TimeoutError) as e:
        sha = _ls_remote(want)          # e.g. GitHub's hourly API limit; Git asks differently
        if not sha:
            why = f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else getattr(e, "reason", e)
            raise SystemExit(f"Couldn't look up '{want}' on GitHub ({why})") from e
    if not SHA_RE.fullmatch(sha):
        raise SystemExit(f"Couldn't resolve '{want}' to a full commit SHA")
    return sha


def _ls_remote(branch: str) -> str | None:
    """Fallback when the API refuses: ask with Git, if it's installed."""
    try:
        p = subprocess.run(["git", "ls-remote", f"https://github.com/{REPO}.git", f"refs/heads/{branch}"],
                           capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    sha = p.stdout.split("\t", 1)[0].strip()
    return sha if SHA_RE.fullmatch(sha) else None


def read_env(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def env_value(text: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}=(.*)$", text, re.M)
    return m.group(1).strip() if m else None


def set_env_value(path: Path, key: str, value: str) -> None:
    text = read_env(path).replace("\r\n", "\n")
    line = f"{key}={value}"
    if re.search(rf"^{re.escape(key)}=", text, re.M):
        text = re.sub(rf"^{re.escape(key)}=.*$", line, text, flags=re.M)
    else:
        text = (text if text.endswith("\n") or not text else text + "\n") + line + "\n"
    # LF line endings: Docker Compose reads this file inside its own parser.
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def build_threads(env_text: str) -> int:
    """Compiler jobs: BUILD_THREADS from the environment or .env, else up to 8.
    Each optimized clang job can use 1-2 GB, and Docker Desktop's VM gets only half the RAM."""
    for v in (os.environ.get("BUILD_THREADS"), env_value(env_text, "BUILD_THREADS")):
        if v and v.isdigit() and int(v) > 0:
            return int(v)
    return min(os.cpu_count() or 4, 8)


def docker(*args: str, env: dict | None = None, quiet: bool = False) -> int:
    try:
        return subprocess.run(["docker", *args], cwd=ROOT, env=env, creationflags=NO_WINDOW,
                              stdout=subprocess.DEVNULL if quiet else None,
                              stderr=subprocess.DEVNULL if quiet else None).returncode
    except FileNotFoundError:
        raise SystemExit("The docker command wasn't found. Install Docker Desktop and start it.")


def main(argv: list[str]) -> int:
    want = argv[0] if argv else DEFAULT_BRANCH
    sha = resolve(want)
    env_file = ROOT / ".env"
    current = env_value(read_env(env_file), "SIMC_REF")

    if sha == current and docker("image", "inspect", f"simforge:{sha}", quiet=True) == 0:
        say(f"Already on {sha}")
        return 0

    say(f"Building simc {current or 'none'} -> {sha} (takes a few minutes, longer the first time)")
    # Build first; if compiling fails, the running version stays up untouched.
    env = dict(os.environ, SIMC_REF=sha, BUILD_THREADS=str(build_threads(read_env(env_file))))
    if docker("compose", "build", "api", env=env) != 0:
        say("The build failed; the running version (if any) is unchanged.")
        return 1

    # The desktop app sets this so the restart waits until no sim is running.
    if os.environ.get("SIMFORGE_HOLD_RESTART") == "1":
        say("@@BUILD_DONE")
        sys.stdin.readline()
    say(f"Restarting the server on {sha}")

    set_env_value(env_file, "SIMC_REF", sha)
    if docker("compose", "up", "-d", "api", "worker") != 0:
        return 1
    say(f"Now running simc {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
