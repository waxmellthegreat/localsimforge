from pathlib import Path

import fakeredis
import pytest
from fastapi.testclient import TestClient
from rq import Queue

import app.main as main

ADDON = (Path(__file__).parent / "fixtures" / "fire_mage_addon.txt").read_text()


@pytest.fixture
def client(monkeypatch):
    r = fakeredis.FakeRedis()
    monkeypatch.setattr(main, "redis", r)
    monkeypatch.setattr(main, "queue", Queue("sims", connection=r))
    return TestClient(main.app)


def test_parse_endpoint(client):
    body = client.post("/parse", json={"addon": ADDON}).json()
    assert body["class"] == "mage" and len(body["bags"]) == 5 and len(body["vault"]) == 2


def test_bad_addon_rejected(client):
    r = client.post("/sims/quick", json={"addon": ADDON + "\noutput=/etc/passwd\n"})
    assert r.status_code == 422


def test_top_gear_enqueue_and_status(client):
    r = client.post("/sims/top-gear", json={"addon": ADDON, "options": {"fight_style": "DungeonSlice"}})
    assert r.status_code == 202 and r.json()["combinations"] == 155
    status = client.get(f"/sims/{r.json()['id']}").json()
    assert status["status"] == "queued" and status["position"] == 0
    assert client.get("/sims/nope").status_code == 404


def test_invalid_fight_style(client):
    r = client.post("/sims/quick", json={"addon": ADDON, "options": {"fight_style": "Nope"}})
    assert r.status_code == 422


def test_top_gear_count(client):
    body = client.post("/top-gear/count", json={"addon": ADDON, "include": []}).json()
    assert body == {"combinations": 0, "limit": 2000, "ok": False}
    parsed = client.post("/parse", json={"addon": ADDON}).json()
    helm = parsed["bags"][0]["key"]
    body = client.post("/top-gear/count", json={"addon": ADDON, "include": [helm]}).json()
    assert body["combinations"] == 1 and body["ok"]
    body = client.post("/top-gear/count", json={"addon": ADDON}).json()
    assert body["combinations"] == 155


def test_count_over_limit(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_COMBINATIONS", 10)
    body = client.post("/top-gear/count", json={"addon": ADDON}).json()
    assert body["ok"] is False and body["combinations"] > 10


def _fake_season(region="us", refresh=False):
    return {"season": "Test", "missing": [], "default_item_level": 318,
            "item_levels": [{"label": "Myth 1/6", "ilevel": 318}],
            "sources": [{"id": 1, "name": "Raid", "kind": "raid", "encounters": [
                {"id": 10, "name": "Boss A", "items": [{"id": 268265, "name": "Aqirbane Reliquary"}]},
                {"id": 11, "name": "Boss B", "items": [{"id": 271874, "name": "Venomkeeper's Horrific Cowl"}]},
            ]}]}


def test_droptimizer_preview_and_submit(client, monkeypatch):
    from app import blizzard, item_data
    monkeypatch.setenv("SIMC_ITEM_DATA", str(Path(__file__).parent / "fixtures" / "item_types_sample.json"))
    item_data._table.cache_clear()
    monkeypatch.setattr(blizzard, "season_sources", _fake_season)
    assert client.get("/droptimizer/sources").json()["season"] == "Test"
    body = client.post("/droptimizer/preview", json={"addon": ADDON, "encounter_ids": [10]}).json()
    assert body["ilevel"] == 318 and body["sims"] == 1 and body["usable"][0]["name"] == "Aqirbane Reliquary"
    r = client.post("/sims/droptimizer", json={"addon": ADDON, "ilevel": 330})
    assert r.status_code == 202 and r.json()["sims"] == 2
    item_data._table.cache_clear()


def test_droptimizer_without_credentials(client, monkeypatch):
    from app import blizzard
    def boom(region="us", refresh=False):
        raise blizzard.BlizzardError("No Blizzard API credentials.")
    monkeypatch.setattr(blizzard, "season_sources", boom)
    r = client.get("/droptimizer/sources")
    assert r.status_code == 503 and "credentials" in r.json()["detail"]
