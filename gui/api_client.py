"""Blocking HTTP client for the simforge API (standard library only).

The GUI calls these from background threads, never from the UI thread.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Callable

DEFAULT_URL = "http://localhost:8000"
FINAL_STATES = {"finished", "failed", "canceled", "stopped"}


class ApiError(RuntimeError):
    pass


class ApiClient:
    def __init__(self, base_url: str = DEFAULT_URL, timeout: float = 30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method,
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                detail = json.loads(raw).get("detail", raw)
            except ValueError:
                detail = raw
            if isinstance(detail, list):  # FastAPI validation errors
                detail = "; ".join(f"{'.'.join(map(str, d.get('loc', [])[1:]))}: {d.get('msg')}" for d in detail)
            raise ApiError(f"{detail}") from e
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            reason = getattr(e, "reason", e)
            raise ApiError(f"Can't reach the sim server at {self.base_url} ({reason}). "
                           "Is it running? Try: docker compose up -d") from e

    def health(self) -> dict:
        return self._call("GET", "/health")

    def parse(self, addon: str) -> dict:
        return self._call("POST", "/parse", {"addon": addon})

    def count(self, addon: str, include: list[str]) -> dict:
        return self._call("POST", "/top-gear/count", {"addon": addon, "include": include})

    def drop_sources(self, region: str = "us", refresh: bool = False) -> dict:
        q = f"?region={region}" + ("&refresh=1" if refresh else "")
        return self._call("GET", "/droptimizer/sources" + q)

    def drop_preview(self, addon: str, encounter_ids: list[int], ilevel: int, catalyst: bool = False) -> dict:
        return self._call("POST", "/droptimizer/preview",
                          {"addon": addon, "encounter_ids": encounter_ids, "ilevel": ilevel, "catalyst": catalyst})

    def stat_budget(self, addon: str) -> dict:
        return self._call("POST", "/stats/budget", {"addon": addon})

    def submit(self, kind: str, addon: str, options: dict, **extra) -> dict:
        path = {"quick": "/sims/quick", "topgear": "/sims/top-gear", "droptimizer": "/sims/droptimizer",
                "stats": "/sims/stats", "bonusroll": "/sims/bonusroll"}[kind]
        return self._call("POST", path, {"addon": addon, "options": options, **extra})

    def status(self, job_id: str) -> dict:
        return self._call("GET", f"/sims/{job_id}")

    def run(self, kind: str, addon: str, options: dict,
            on_progress: Callable[[dict], None] | None = None,
            should_stop: Callable[[], bool] | None = None,
            poll_seconds: float = 1.0, **extra) -> dict:
        """Submit a sim and wait for it. Returns the final status body."""
        job = self.submit(kind, addon, options, **extra)
        if on_progress:
            on_progress({"status": "queued", "job": job})
        while True:
            if should_stop and should_stop():
                raise ApiError("Stopped waiting (the sim keeps running on the server)")
            d = self.status(job["id"])
            if on_progress:
                on_progress(d)
            if d["status"] in FINAL_STATES:
                if d["status"] != "finished":
                    raise ApiError(d.get("error") or f"Sim {d['status']}")
                d["job"] = job
                return d
            time.sleep(poll_seconds)
