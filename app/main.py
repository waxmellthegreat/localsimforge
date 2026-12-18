"""HTTP API: submit sims, poll for results."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from redis import Redis
from rq import Queue
from rq.exceptions import NoSuchJobError
from rq.job import Job

from . import blizzard, droptimizer, item_data, jobs, stat_surface
from .addon_parser import AddonParseError, parse_addon_string
from .profile_builder import SimOptions, TooManyCombinations, generate_combinations

redis = Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
queue = Queue("sims", connection=redis, default_timeout=int(os.environ.get("JOB_TIMEOUT", "3600")))
MAX_COMBINATIONS = int(os.environ.get("MAX_COMBINATIONS", "2000"))
RESULT_TTL = int(os.environ.get("RESULT_TTL", str(7 * 24 * 3600)))

app = FastAPI(title="simforge", version="0.1.0")


class QuickSimRequest(BaseModel):
    addon: str = Field(..., description="Text from the SimC addon (/simc)")
    options: SimOptions = SimOptions()


class TopGearRequest(QuickSimRequest):
    include: list[str] | None = Field(
        None, description="Keys of bag/vault items to consider (from /parse). Omit for all."
    )
    copy_enchants: bool = True


def _parse(addon: str):
    try:
        return parse_addon_string(addon)
    except AddonParseError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/health")
def health():
    redis.ping()
    return {"ok": True, "queued": len(queue), "blizzard_api": blizzard.configured(),
            "simc_ref": os.environ.get("SIMC_REF")}   # the simc commit this image was built from


@app.post("/parse")
def parse(req: QuickSimRequest):
    """Preview what was read from the addon string, so a UI can offer item checkboxes."""
    char = _parse(req.addon)
    def item(it):
        return {"key": it.key, "slot": it.slot, "name": it.name, "ilevel": it.ilevel,
                "item_id": it.item_id, "source": it.source,
                "two_handed": item_data.is_two_handed(it.item_id, char.class_key, char.spec),
                "unusable": item_data.unusable_reason(it.item_id, char.class_key)}
    return {
        "name": char.name, "class": char.class_key, "spec": char.spec,
        "region": jobs._region_of(char) or "us",
        "equipped": [item(it) for it in char.equipped.values()],
        "bags": [item(it) for it in char.bag_items],
        "vault": [item(it) for it in char.vault_items],
    }


class CountRequest(BaseModel):
    addon: str
    include: list[str] | None = None
    copy_enchants: bool = True


@app.post("/top-gear/count")
def top_gear_count(req: CountRequest):
    """How many gear sets a Top Gear with this selection would sim (for a live counter)."""
    char = _parse(req.addon)
    include = set(req.include) if req.include is not None else None
    try:
        n = len(generate_combinations(char, include, req.copy_enchants, MAX_COMBINATIONS))
    except TooManyCombinations as e:
        return {"combinations": e.total, "limit": MAX_COMBINATIONS, "ok": False}
    return {"combinations": n, "limit": MAX_COMBINATIONS, "ok": 0 < n}


class DropRequest(BaseModel):
    addon: str
    options: SimOptions = SimOptions()
    encounter_ids: list[int] | None = Field(None, description="Bosses to include; omit for all")
    ilevel: int | None = Field(None, ge=100, le=1000)
    catalyst: bool = Field(False, description="Also sim tier-slot drops as catalyzed tier pieces")


def _season(region: str):
    try:
        return blizzard.season_sources(region)
    except blizzard.BlizzardError as e:
        raise HTTPException(503, str(e)) from e


@app.get("/droptimizer/sources")
def droptimizer_sources(region: str = "us", refresh: bool = False):
    """Current-season raids and dungeons, bosses and loot (from the Blizzard API, cached)."""
    try:
        return blizzard.season_sources(region, refresh=refresh)
    except blizzard.BlizzardError as e:
        raise HTTPException(503, str(e)) from e


@app.post("/droptimizer/preview")
def droptimizer_preview(req: DropRequest):
    """Which drops would be simmed (and which skipped, with why) for this character."""
    char = _parse(req.addon)
    season = _season(jobs._region_of(char) or "us")
    ilevel = req.ilevel or season.get("default_item_level") or 0
    tier = item_data.tier_pieces(char.class_key, season.get("tier"))
    drops = droptimizer.collect_drops(char, season["sources"],
                                      set(req.encounter_ids) if req.encounter_ids is not None else None, tier)
    pieces = tier if req.catalyst else None
    combos, meta = droptimizer.build_combinations(char, drops, ilevel, pieces)
    return {
        "ilevel": ilevel,
        "sims": len(combos),
        "catalyzed": sum(1 for m in meta.values() if m[2] is not None),
        "catalyst_available": bool(tier),
        "limit": MAX_COMBINATIONS,
        "usable": [{"name": d.name, "boss": d.boss, "slots": d.slots} for d in drops if not d.skip],
        "skipped": [{"name": d.name, "boss": d.boss, "reason": d.skip} for d in drops if d.skip],
    }


@app.post("/sims/droptimizer", status_code=202)
def droptimizer_sim(req: DropRequest):
    preview = droptimizer_preview(req)
    if preview["sims"] > MAX_COMBINATIONS:
        raise HTTPException(422, f"{preview['sims']:,} drops to sim; pick fewer bosses (limit {MAX_COMBINATIONS:,})")
    job = queue.enqueue("app.jobs.run_droptimizer", req.addon, req.options.model_dump(),
                        req.encounter_ids, preview["ilevel"], None, None, req.catalyst,
                        result_ttl=RESULT_TTL, failure_ttl=RESULT_TTL,
                        job_timeout=max(600, preview["sims"] * 10))
    return {"id": job.id, "status": "queued", "sims": preview["sims"]}


class AddonOnly(BaseModel):
    addon: str


class StatSurfaceRequest(BaseModel):
    addon: str
    options: SimOptions = SimOptions()
    hold: str = Field("versatility", description="crit, haste, mastery or versatility")
    hold_value: float | None = Field(None, ge=0, description="Rating for the held stat; omit to keep yours")
    step: int = Field(10, description="Percent step between splits (2, 4, 5, 10, 20 or 25)")


@app.post("/stats/budget")
def stat_budget(req: AddonOnly):
    """Your current secondary ratings from gear. Runs a one-iteration sim (about a second)."""
    char = _parse(req.addon)
    try:
        return jobs.measure_stat_budget(char)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Couldn't measure stats: {e}") from e


@app.post("/sims/stats", status_code=202)
def stat_surface_sim(req: StatSurfaceRequest):
    _parse(req.addon)
    try:
        n = stat_surface.point_count(req.step)
        stat_surface.grid(10_000, req.hold, req.hold_value or 0, req.step)   # validates hold/step
    except stat_surface.StatSurfaceError as e:
        raise HTTPException(422, str(e)) from e
    if n > MAX_COMBINATIONS:
        raise HTTPException(422, f"{n:,} points; use a bigger step (limit {MAX_COMBINATIONS:,})")
    job = queue.enqueue("app.jobs.run_stat_surface", req.addon, req.options.model_dump(),
                        req.hold, req.hold_value, req.step,
                        result_ttl=RESULT_TTL, failure_ttl=RESULT_TTL, job_timeout=max(600, n * 10))
    return {"id": job.id, "status": "queued", "points": n}


class BonusRollRequest(BaseModel):
    addon: str
    options: SimOptions = SimOptions()
    encounter_ids: list[int] | None = Field(None, description="Bosses to include; omit for all")
    catalyst: bool = False


def _bonus_plan(req: BonusRollRequest):
    char = _parse(req.addon)
    season = _season(jobs._region_of(char) or "us")
    return jobs.plan_bonus_rolls(char, season, set(req.encounter_ids) if req.encounter_ids is not None else None,
                                 req.catalyst)


@app.post("/bonusroll/preview")
def bonus_roll_preview(req: BonusRollRequest):
    combos, _, pools = _bonus_plan(req)
    return {"sims": len(combos), "pools": len(pools), "limit": MAX_COMBINATIONS}


@app.post("/sims/bonusroll", status_code=202)
def bonus_roll_sim(req: BonusRollRequest):
    combos, _, pools = _bonus_plan(req)
    if len(combos) > MAX_COMBINATIONS:
        raise HTTPException(422, f"{len(combos):,} sims; pick fewer bosses (limit {MAX_COMBINATIONS:,})")
    job = queue.enqueue("app.jobs.run_bonus_rolls", req.addon, req.options.model_dump(),
                        req.encounter_ids, req.catalyst,
                        result_ttl=RESULT_TTL, failure_ttl=RESULT_TTL, job_timeout=max(600, len(combos) * 10))
    return {"id": job.id, "status": "queued", "sims": len(combos), "pools": len(pools)}


@app.post("/sims/quick", status_code=202)
def quick_sim(req: QuickSimRequest):
    _parse(req.addon)
    job = queue.enqueue("app.jobs.run_quick_sim", req.addon, req.options.model_dump(),
                        result_ttl=RESULT_TTL, failure_ttl=RESULT_TTL)
    return {"id": job.id, "status": "queued"}


@app.post("/sims/top-gear", status_code=202)
def top_gear(req: TopGearRequest):
    char = _parse(req.addon)
    try:
        n = len(generate_combinations(char, set(req.include) if req.include is not None else None,
                                      req.copy_enchants, MAX_COMBINATIONS))
    except TooManyCombinations as e:
        raise HTTPException(422, str(e)) from e
    job = queue.enqueue("app.jobs.run_top_gear", req.addon, req.options.model_dump(), req.include,
                        req.copy_enchants, MAX_COMBINATIONS,
                        result_ttl=RESULT_TTL, failure_ttl=RESULT_TTL,
                        job_timeout=max(600, n * 10))
    return {"id": job.id, "status": "queued", "combinations": n}


def _error_text(exc: str) -> str:
    """The exception line (e.g. 'SimcError: simc was killed ...') plus what follows it."""
    lines = exc.strip().splitlines()
    for i, line in enumerate(lines):
        if line.startswith(("app.", "rq.", "redis.", "Exception", "RuntimeError", "ValueError")) and ":" in line:
            return "\n".join([line.split(": ", 1)[-1]] + lines[i + 1:i + 40])
    return "\n".join(lines[-25:])


@app.get("/sims/{job_id}")
def get_sim(job_id: str):
    try:
        job = Job.fetch(job_id, connection=redis)
    except NoSuchJobError as e:
        raise HTTPException(404, "Unknown sim id") from e
    status = job.get_status().value
    body = {"id": job.id, "status": status, "progress": job.meta.get("progress")}
    if status == "queued":
        body["position"] = job.get_position()
    elif status == "finished":
        body["result"] = job.return_value()
    elif status == "failed":
        exc = (job.latest_result().exc_string if job.latest_result() else "") or ""
        body["error"] = _error_text(exc) if exc else "Sim failed"
    return body
