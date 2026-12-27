import pytest
from conftest import CASES, document, sample
from fastapi.testclient import TestClient

from business_agents import api, config

ANA, BEN = {"Authorization": "Bearer key-a"}, {"Authorization": "Bearer key-b"}
CLEAN = {"text": document(sample("clean"))}


@pytest.fixture
def client(service, monkeypatch):
    monkeypatch.setattr(config, "API_KEYS", "Ana:preparer:key-a, Ben:approver:key-b")
    monkeypatch.setattr(config, "DEMO_SIGN_IN", False)
    api.app.state.service = service
    with TestClient(api.app) as c:
        yield c
    del api.app.state.service


def test_from_document_to_payment(client):
    run = client.post("/api/runs", json=CLEAN, headers=ANA)
    assert run.status_code == 201 and run.json()["status"] == "proposed"
    number = run.json()["approval"]["id"]
    assert client.post(f"/api/approvals/{number}/approve", json={}, headers=ANA).status_code == 409
    assert client.post(f"/api/approvals/{number}/approve", json={}, headers=BEN).status_code == 200
    assert client.post(f"/api/approvals/{number}/approve", json={}, headers=BEN).status_code == 409
    assert [a["approval_id"] for a in client.get("/api/actions", headers=ANA).json()] == [number]
    log = client.get("/api/audit", headers=ANA).json()
    assert log["intact"] and [x["person"] for x in log["lines"]] == ["Ben", "Ana", "Ana"]
    assert client.get("/api/runs", headers=ANA).json()[0]["approval"] == "approved"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "},
                                     {"X-Demo-Person": "Ben"}])
def test_every_request_needs_a_key(client, headers):
    for method, path in [("get", "/api/runs"), ("get", "/api/me"), ("get", "/api/audit"), ("get", "/api/samples"),
                         ("get", "/api/actions"), ("post", "/api/runs"), ("post", "/api/approvals/1/approve")]:
        assert getattr(client, method)(path, headers=headers).status_code == 401, path


def test_demo_sign_in_only_when_it_is_on(client, monkeypatch):
    assert client.get("/api/sign-in").json() == {"demo_people": {}}
    monkeypatch.setattr(config, "DEMO_SIGN_IN", True)
    assert client.get("/api/me", headers={"X-Demo-Person": "Ben"}).json()["role"] == "approver"
    assert client.get("/api/me", headers={"X-Demo-Person": "Eve"}).status_code == 401


def test_close_a_case_and_errors(client):
    run = client.post("/api/runs", json={"text": document(sample("new bank account"))}, headers=ANA).json()
    assert run["reason"] == "bank_details_changed" and run["approval"] is None
    closed = client.post(f"/api/runs/{run['id']}/close", json={"note": "Called: it was fraud"}, headers=ANA)
    assert closed.json()["closed_by"] == "Ana"
    assert client.post(f"/api/runs/{run['id']}/close", json={"note": "again"}, headers=ANA).status_code == 409
    assert client.get("/api/runs/999", headers=ANA).status_code == 404
    assert client.post("/api/approvals/999/reject", json={}, headers=BEN).status_code == 404
    assert client.post("/api/runs", json={"text": "x" * 20_001}, headers=ANA).status_code == 422
    assert client.post("/api/runs", json={"text": "x", "sender": "not an address"}, headers=ANA).status_code == 422
    assert len(client.get("/api/samples", headers=ANA).json()) == len(CASES)


@pytest.mark.parametrize("text", ["Ana:key", "Ana:admin:key", "Ana:preparer:", "Ana:preparer:a,Ana:approver:b"])
def test_wrong_keys_stop_the_start(text):
    with pytest.raises(ValueError, match="API_KEYS"):
        api.read_keys(text)
