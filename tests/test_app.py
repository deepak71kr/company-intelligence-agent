from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from app import diagnostics
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_cache(monkeypatch):
    monkeypatch.setattr(diagnostics, "_cached", None)


def fake_browser(opened: list, error: Exception | None = None):
    class Page:
        async def goto(self, url, **_):
            opened.append(url)
            if error:
                raise error

        async def title(self):
            return "Example Domain"

    class Context:
        async def new_page(self):
            return Page()

    @asynccontextmanager
    async def open_browser(_timeout):
        yield Context()

    return open_browser


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_browser_check_reuses_recent_result(monkeypatch):
    opened = []
    monkeypatch.setattr(diagnostics, "open_browser", fake_browser(opened))
    first = client.get("/api/diagnostics/browser")
    second = client.get("/api/diagnostics/browser")
    assert first.status_code == 200
    assert first.json()["title"] == "Example Domain"
    assert second.json()["cached"] is True
    assert opened == [diagnostics.TEST_URL]


def test_browser_failure_is_reported_without_details(monkeypatch):
    error = RuntimeError("private detail")
    monkeypatch.setattr(diagnostics, "open_browser", fake_browser([], error))
    response = client.get("/api/diagnostics/browser")
    assert response.status_code == 503
    assert response.json()["error"] == "RuntimeError"
    assert "private detail" not in response.text
    assert client.get("/health").status_code == 200
