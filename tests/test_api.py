"""API tests using FastAPI's test client (mock mode)."""
import os

import pytest

os.environ["LLM_PROVIDER"] = "mock"
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from src.agents import make_context  # noqa: E402
from src.api import create_app  # noqa: E402

INVOICE = """INVOICE
Invoice No: INV-2026-0141
Date: 2026-11-03
From: Northwind Office Supplies Ltd
PO Number: PO-1001
Total Due: GBP 999.99
"""


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(make_context(tmp_path)))


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_task_then_reject(client):
    body = client.post("/tasks", json={"text": "I can't log in to my account. How do I reset my password?"}).json()
    assert body["outcome"] == "approval:send_email"
    pending = client.get("/approvals").json()
    assert len(pending) == 1
    decided = client.post(f"/approvals/{body['approval_id']}/reject", json={"reviewer": "tester"}).json()
    assert decided["status"] == "rejected"
    assert client.get("/approvals").json() == []
    assert len(client.get(f"/runs/{body['run_id']}/audit").json()) >= 3


def test_flagged_invoice_creates_no_approval(client):
    body = client.post("/tasks", json={"text": INVOICE}).json()
    assert body["status"] == "flagged"
    assert body["approval_id"] is None


def test_unknown_approval_returns_404(client):
    assert client.post("/approvals/nope/approve", json={}).status_code == 404
