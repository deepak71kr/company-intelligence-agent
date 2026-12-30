import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings
from app.service import Service
from tests.test_pipeline import World

TOKEN = {"Authorization": "Bearer right"}


@pytest.fixture
def api(engine, session, monkeypatch):
    world = World(engine, session, [["Zomato"]])
    settings = Settings(_env_file=None, pipeline_token="right")
    monkeypatch.setattr(main, "_service", Service(engine, world.pipeline))
    main.app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(main.app) as client:
        yield client
    main.app.dependency_overrides.clear()


def wait_for(client, run_id):
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("The run never finished")


def test_run_then_query(api):
    started = api.post("/api/run")
    assert started.status_code == 202
    run = wait_for(api, started.json()["run_id"])
    assert (run["status"], run["counts"]) == ("finished", {"judged": 1})
    (company,) = api.get("/api/companies").json()
    assert company["verdict"]["fit"] == "Not enough information"
    detail = api.get(f"/api/companies/{company['id']}").json()
    assert detail["signals"][0]["content"] == "Zomato grows"


def test_public_runs_are_rate_limited_but_the_token_is_not(api):
    wait_for(api, api.post("/api/run").json()["run_id"])
    assert api.post("/api/run").status_code == 429
    assert api.post("/api/run", headers=TOKEN).status_code == 202


def test_wrong_token_is_refused(api):
    assert api.post("/api/run", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_second_start_joins_the_current_run(engine, session, monkeypatch, api):
    from app.db import start_run

    current = start_run(session, "test", lock_seconds=60)
    joined = api.post("/api/run", headers=TOKEN).json()
    assert joined == {"run_id": current.id, "status": "already running"}


def test_unknown_items_are_404(api):
    assert api.get("/api/runs/999").status_code == 404
    assert api.get("/api/companies/999").status_code == 404


def test_missing_settings_are_named(monkeypatch):
    monkeypatch.setattr(main, "_service", None)
    main.app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    try:
        response = TestClient(main.app).get("/api/companies")
    finally:
        main.app.dependency_overrides.clear()
    assert response.status_code == 503
    assert "DATABASE_URL" in response.json()["detail"]


def test_dashboard_is_served(api):
    assert "Company Intelligence Agent" in api.get("/").text
