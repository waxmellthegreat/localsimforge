"""Run simc on an input file and return its json2 report.

Two backends:
  * LocalRunner  - calls a simc binary directly. Used inside the worker image,
                   which compiles simc from source at SIMC_REF.
  * DockerRunner - starts a throwaway simulationcraftorg/simc:<tag> container per
                   sim. Handy on a dev machine, or to pin a different simc build
                   per job. Needs access to the Docker daemon.
"""

from __future__ import annotations

import json
import re
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


class SimcError(RuntimeError):
    def __init__(self, message: str, output: str = ""):
        super().__init__(f"{message}\n--- simc output ---\n{output}" if output else message)
        self.output = output


@dataclass
class SimcRun:
    report: dict
    elapsed: float
    stdout_tail: str
    saved_gear: str = ""      # contents of the save_gear file, when asked for


# simc prints these for every gear set in a profileset run; they are notes, not errors.
_NOISE = ("Implementation Not Yet Verified", "Generating baseline", "Generating Profileset",
          "Profilesets (", "Generating reports")


def _tail(text: str, n: int = 40) -> str:
    """Last n meaningful lines: repeated notes dropped, error lines kept even if earlier."""
    lines, seen = [], set()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(_NOISE) or s in seen:
            continue
        seen.add(s)
        lines.append(line)
    errors = [l for l in lines if "error" in l.lower() or "unable" in l.lower() or "invalid" in l.lower()]
    tail = lines[-n:]
    return "\n".join([l for l in errors if l not in tail][-10:] + tail)


def _exit_reason(code: int) -> str:
    if code in (-9, 137):
        return ("simc was killed (out of memory?). Lower SIMC_THREADS, raise the worker's "
                "memory limit in docker-compose.yml, or sim fewer items at once")
    if code in (-11, 139):
        return "simc crashed (segmentation fault)"
    return f"simc exited with code {code}"


class _BaseRunner:
    def __init__(self, threads: int = 0, timeout: int = 900, profileset_threads: int | str = 0):
        self.threads = threads or os.cpu_count() or 1
        self.timeout = timeout
        # Run several profilesets side by side, each on N threads (simc's profileset_work_threads).
        # 0 = off (one set at a time on all threads); "auto" = pick N per run from the set count.
        self.profileset_threads = profileset_threads

    def work_threads_for(self, n_sets: int) -> int:
        """Threads per profileset for a run with n_sets sets (0 = don't split)."""
        pt = self.profileset_threads
        if not pt or n_sets < 2:
            return 0
        if pt == "auto":
            # Enough parallel sets to keep every core busy, but never fewer than one set's
            # worth of threads: 66 sets on 24 threads -> 1 each; 15 sets -> 2 each (12 at once).
            per = max(1, round(self.threads / n_sets))
        else:
            per = int(pt)
        return per if self.threads >= 2 * per else 0

    def _command(self, workdir: Path) -> list[str]:  # pragma: no cover - abstract
        raise NotImplementedError

    def _paths(self, workdir: Path) -> tuple[str, str]:
        """(input path, json path) as simc sees them."""
        return str(workdir / "input.simc"), str(workdir / "report.json")

    def run(self, simc_input: str, save_gear: bool = False) -> SimcRun:
        with tempfile.TemporaryDirectory(prefix="simc-") as tmp:
            workdir = Path(tmp)
            os.chmod(workdir, 0o777)  # container user may differ from ours
            in_path, json_path = self._paths(workdir)
            # Output paths are added here, never taken from user input.
            extra = f"\nthreads={self.threads}\njson2={json_path}\n"
            n_sets = len(set(re.findall(r"^profileset\.(\w+)\+=", simc_input, re.M)))
            if (per := self.work_threads_for(n_sets)):
                extra += f"profileset_work_threads={per}\n"
            if save_gear:   # player option: must follow the character lines, so it goes last
                extra += f"save_gear={json_path.rsplit('/', 1)[0]}/gear.simc\n"
            (workdir / "input.simc").write_text(simc_input + extra)
            start = time.monotonic()
            try:
                proc = subprocess.run(
                    self._command(workdir), capture_output=True, text=True, timeout=self.timeout
                )
            except subprocess.TimeoutExpired as e:
                raise SimcError(f"simc timed out after {self.timeout}s", str(e.stdout or "")) from e
            elapsed = time.monotonic() - start
            output = (proc.stdout or "") + (proc.stderr or "")
            report_file = workdir / "report.json"
            if proc.returncode != 0 or not report_file.exists():
                reason = _exit_reason(proc.returncode) if proc.returncode else "simc wrote no report"
                raise SimcError(reason, _tail(output))
            gear_file = workdir / "gear.simc"
            saved = gear_file.read_text() if save_gear and gear_file.exists() else ""
            return SimcRun(json.loads(report_file.read_text()), elapsed, _tail(output, 15), saved)


class LocalRunner(_BaseRunner):
    def __init__(self, simc_path: str, **kw):
        super().__init__(**kw)
        self.simc_path = simc_path

    def _command(self, workdir: Path) -> list[str]:
        return [self.simc_path, str(workdir / "input.simc")]


class DockerRunner(_BaseRunner):
    def __init__(self, image: str, cpus: float | None = None, memory: str = "2g", **kw):
        super().__init__(**kw)
        self.image = image
        self.cpus = cpus or self.threads
        self.memory = memory

    def _paths(self, workdir: Path) -> tuple[str, str]:
        return "/work/input.simc", "/work/report.json"

    def _command(self, workdir: Path) -> list[str]:
        return [
            "docker", "run", "--rm",
            "--network", "none",            # simc needs no network for addon-string sims
            "--cpus", str(self.cpus),
            "--memory", self.memory,
            "--read-only",
            "-v", f"{workdir}:/work",
            self.image, "/work/input.simc",
        ]


def runner_from_env() -> _BaseRunner:
    kind = os.environ.get("SIMC_RUNNER", "local")
    threads = int(os.environ.get("SIMC_THREADS", "0"))
    timeout = int(os.environ.get("SIMC_TIMEOUT", "900"))
    raw = os.environ.get("SIMC_PROFILESET_THREADS", "0").strip().lower()
    ps_threads: int | str = "auto" if raw == "auto" else int(raw or 0)
    if kind == "docker":
        return DockerRunner(
            os.environ.get("SIMC_IMAGE", "simulationcraftorg/simc:latest"),
            threads=threads, timeout=timeout, profileset_threads=ps_threads,
        )
    return LocalRunner(os.environ.get("SIMC_PATH", "/opt/simc/simc"), threads=threads, timeout=timeout,
                       profileset_threads=ps_threads)
