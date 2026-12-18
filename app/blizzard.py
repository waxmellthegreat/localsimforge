"""Blizzard Game Data API: Encounter Journal loot tables for the droptimizer.

Needs BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET (client credentials flow).
Responses are cached on disk (BLIZZARD_CACHE_DIR) because loot tables only change
with patches.

Check your setup from the host:
    docker compose exec api python -m app.blizzard check
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = "https://oauth.battle.net/token"
CACHE_TTL = 7 * 24 * 3600
_token: dict = {}


class BlizzardError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _cache_dir() -> Path:
    for d in (Path(os.environ.get("BLIZZARD_CACHE_DIR", "/data/blizzard")), Path("/tmp/blizzard-cache")):
        try:
            d.mkdir(parents=True, exist_ok=True)
            if os.access(d, os.W_OK):
                return d
        except OSError:
            continue
    raise BlizzardError("No writable cache folder for Blizzard API responses")


def configured() -> bool:
    return bool(os.environ.get("BLIZZARD_CLIENT_ID") and os.environ.get("BLIZZARD_CLIENT_SECRET"))


def _http(req: urllib.request.Request) -> dict:
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        if e.code == 401:
            raise BlizzardError("Blizzard rejected the API credentials (401). "
                                "Check BLIZZARD_CLIENT_ID / BLIZZARD_CLIENT_SECRET in .env.") from e
        raise BlizzardError(f"Blizzard API returned HTTP {e.code} for {req.full_url.split('?')[0]}: {body}",
                            e.code) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise BlizzardError(f"Couldn't reach the Blizzard API: {getattr(e, 'reason', e)}") from e


def _access_token() -> str:
    if _token.get("value") and _token.get("expires", 0) > time.time() + 60:
        return _token["value"]
    cid, secret = os.environ.get("BLIZZARD_CLIENT_ID"), os.environ.get("BLIZZARD_CLIENT_SECRET")
    if not (cid and secret):
        raise BlizzardError("No Blizzard API credentials. Add BLIZZARD_CLIENT_ID and "
                            "BLIZZARD_CLIENT_SECRET to .env, then run: docker compose up -d")
    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    req = urllib.request.Request(TOKEN_URL, data=b"grant_type=client_credentials", method="POST",
                                 headers={"Authorization": f"Basic {auth}",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    data = _http(req)
    if "access_token" not in data:
        raise BlizzardError(f"Unexpected token response: {list(data)}")
    _token.update(value=data["access_token"], expires=time.time() + int(data.get("expires_in", 3600)))
    return _token["value"]


def get(path: str, region: str = "us", namespace: str = "static", refresh: bool = False) -> dict:
    """GET /data/wow/... with caching."""
    region = region.lower()
    if region not in {"us", "eu", "kr", "tw"}:
        raise BlizzardError(f"Unsupported region {region!r}")
    query = urllib.parse.urlencode({"namespace": f"{namespace}-{region}", "locale": "en_US"})
    url = f"https://{region}.api.blizzard.com{path}?{query}"
    cache = _cache_dir() / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    if not refresh and cache.exists() and time.time() - cache.stat().st_mtime < CACHE_TTL:
        return json.loads(cache.read_text())
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {_access_token()}"})
    try:
        data = _http(req)
    except BlizzardError as e:
        if e.status != 404:
            raise
        data = {"_not_found": True}   # cache misses too, so they aren't asked for again
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(cache)
    return data


# ---------------------------------------------------------------------------
# Season / loot tables
# ---------------------------------------------------------------------------

def load_season() -> dict:
    path = os.environ.get("SEASON_FILE") or str(Path(__file__).with_name("season.json"))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _norm(name: str) -> str:
    n = name.lower().replace("’", "'")
    n = re.sub(r"^the\s+", "", n)
    return re.sub(r"[^a-z0-9]", "", n)


# Tier tokens: the journal lists them as plain items. Their slot is in the item's
# use text ("Create a soulbound Chest item appropriate for your class"), and who can
# use them is either listed (playable_classes) or implied by the name's armor word.
_SLOT_WORDS = {"head": "head", "helm": "head", "shoulder": "shoulder", "shoulders": "shoulder",
               "chest": "chest", "hand": "hands", "hands": "hands", "glove": "hands", "gloves": "hands",
               "leg": "legs", "legs": "legs"}
_ARMOR_WORDS = {"woven": "cloth", "cloth": "cloth", "cured": "leather", "leather": "leather",
                "cast": "mail", "mail": "mail", "forged": "plate", "plate": "plate"}
CLASS_IDS_BY_ARMOR = {"cloth": [5, 8, 9], "leather": [4, 10, 11, 12], "mail": [3, 7, 13], "plate": [1, 2, 6]}


def parse_token(item: dict) -> dict | None:
    """{'slot': 'chest', 'classes': [8, ...]} if this item is a tier token, else None."""
    text = json.dumps(item).lower()
    m = re.search(r"create (?:a |an )?(?:soulbound )?(\w+) (?:item|armor|piece)", text) or \
        re.search(r"\b(head|helm|shoulders?|chest|hands?|gloves?|legs?)\b[^\"]{0,30}\bappropriate for your", text)
    slot = _SLOT_WORDS.get(m.group(1)) if m else None
    if not slot:
        return None
    classes = []
    links = (((item.get("preview_item") or {}).get("requirements") or {}).get("playable_classes") or {}).get("links")
    if links:
        classes = [c["id"] for c in links if isinstance(c, dict) and "id" in c]
    if not classes:
        name = (item.get("name") or "").lower()
        armor = next((a for w, a in _ARMOR_WORDS.items() if w in name), None)
        classes = CLASS_IDS_BY_ARMOR.get(armor, [])
    return {"slot": slot, "classes": classes} if classes else None


def _attach_tokens(sources: list[dict], region: str, refresh: bool) -> int:
    """Look up items simc doesn't know as gear (tokens, decor, mounts...) and mark tier tokens."""
    from . import item_data
    if not item_data.available():
        return 0
    found = 0
    for src in sources:
        if src["kind"] != "raid":
            continue
        for enc in src["encounters"]:
            for it in enc["items"]:
                if item_data.info(it["id"]) is not None:
                    continue
                try:
                    token = parse_token(get(f"/data/wow/item/{it['id']}", region, refresh=refresh))
                except BlizzardError:
                    token = None
                if token:
                    it["token"] = token
                    found += 1
    return found


def season_sources(region: str = "us", refresh: bool = False) -> dict:
    """Current-season raids and dungeons with bosses and their loot (item id + name)."""
    season = load_season()
    index = get("/data/wow/journal-instance/index", region, refresh=refresh)
    by_name: dict[str, dict] = {}
    for inst in index.get("instances", []):
        k = _norm(inst["name"])
        if k not in by_name or inst["id"] > by_name[k]["id"]:   # same name twice: take the newest
            by_name[k] = inst

    sources, missing = [], []
    for kind, names in (("raid", season.get("raids", [])), ("dungeon", season.get("dungeons", []))):
        for name in names:
            ref = by_name.get(_norm(name))
            if not ref:
                missing.append(name)
                continue
            inst = get(f"/data/wow/journal-instance/{ref['id']}", region, refresh=refresh)
            encounters = []
            for enc_ref in inst.get("encounters", []):
                enc = get(f"/data/wow/journal-encounter/{enc_ref['id']}", region, refresh=refresh)
                items = []
                for entry in enc.get("items", []):
                    it = entry.get("item") or {}
                    if it.get("id"):
                        items.append({"id": it["id"], "name": it.get("name")})
                encounters.append({"id": enc_ref["id"], "name": enc_ref.get("name") or enc.get("name"),
                                   "items": items})
            sources.append({"id": ref["id"], "name": inst.get("name", name), "kind": kind,
                            "encounters": encounters})
    tokens = _attach_tokens(sources, region, refresh)
    return {"season": season.get("name"), "sources": sources, "missing": missing, "tokens": tokens,
            "item_levels": season.get("item_levels", []),
            "track_item_levels": season.get("track_item_levels", {}),
            "bonus_roll": season.get("bonus_roll", {}),
            "default_item_level": season.get("default_item_level"),
            "tier": season.get("tier")}


def _check() -> int:
    region = os.environ.get("BLIZZARD_REGION", "us")
    print(f"Credentials in environment: {'yes' if configured() else 'NO'}")
    if not configured():
        return 1
    try:
        _access_token()
        print("Token: OK")
        data = season_sources(region, refresh=True)
    except BlizzardError as e:
        print(f"Error: {e}")
        return 1
    print(f"Season: {data['season']}  (tier tokens recognized: {data.get('tokens', 0)})")
    for s in data["sources"]:
        n_items = sum(len(e["items"]) for e in s["encounters"])
        print(f"  {s['kind']:<7} {s['name']} (journal id {s['id']}): "
              f"{len(s['encounters'])} bosses, {n_items} items")
    if data["missing"]:
        print("Not found in the journal (check the names in app/season.json):")
        for m in data["missing"]:
            print(f"  - {m}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        sys.exit(_check())
    print(__doc__)
