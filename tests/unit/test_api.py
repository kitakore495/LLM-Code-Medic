from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server.app import app


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("MEDIC_TOKEN", "offline")
    monkeypatch.setenv("MEDIC_ROOT", str(Path(__file__).resolve().parents[2] / "examples/checkout"))
    with TestClient(app) as c:
        yield c


def test_health(api):
    assert api.get("/health").json() == {"status": "ok"}
    assert api.post("/diagnose", json={"error_message": "hello"}).status_code == 403


def test_api_readonly(api):
    headers = {"X-Medic-Token": "offline"}
    data = {"error_message": "receipt"}
    response = api.post("/diagnose", headers=headers, json=data)
    assert response.json()["status"] == "LOCATED"
    assert response.json()["variant"] == "focused"
    for limit in (0, 48001):
        assert (
            api.post("/diagnose", headers=headers, json={**data, "budget": limit}).status_code
            == 422
        )
    limited = api.post("/diagnose", headers=headers, json={**data, "budget": 80}).json()
    assert limited["code_chars"] <= 80
    assert limited["index"]["reparsed"] == 0
    assert (
        api.post("/diagnose", headers=headers, json={**data, "repo_root": "."}).status_code == 422
    )
    assert api.post("/repair", headers=headers, json=data).status_code == 422
