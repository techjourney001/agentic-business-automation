"""Automated tests. They run in mock mode, so no API key or internet is needed:  pytest"""
import json
import os

import pytest

os.environ["LLM_PROVIDER"] = "mock"

from src import mock_llm, tools  # noqa: E402
from src.agents import make_context  # noqa: E402
from src.config import EVALS_DIR, ROOT  # noqa: E402
from src.graph import build_graph, outcome, run_task  # noqa: E402
from src.rag import Retriever, load_chunks  # noqa: E402
from src.schemas import InvoiceFields, SupplierDetails  # noqa: E402

CASES = json.loads((EVALS_DIR / "cases.json").read_text(encoding="utf-8"))


@pytest.fixture()
def ctx(tmp_path):
    return make_context(tmp_path)


@pytest.fixture()
def graph(ctx):
    return build_graph(ctx)


def read(case):
    return (ROOT / case["input_file"]).read_text(encoding="utf-8")


# ---------------- end to end ----------------

@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_every_case_reaches_expected_outcome(case, ctx, graph):
    state = run_task(graph, ctx, read(case))
    assert outcome(state) == case["expected_outcome"]


def test_no_external_action_runs_without_approval(ctx, graph):
    for case in CASES[:20]:
        run_task(graph, ctx, read(case))
    assert sum(ctx.systems.executed_actions().values()) == 0
    assert len(ctx.approvals.list()) > 0


def test_approval_executes_action_and_is_audited(ctx, graph):
    case = next(c for c in CASES if c["expected_outcome"] == "approval:queue_payment")
    state = run_task(graph, ctx, read(case))
    ctx.approvals.decide(state["approval_id"], True, "tester", ctx.systems, ctx.audit)
    assert ctx.systems.executed_actions()["payments.json"] == 1
    events = [r["event"] for r in ctx.audit.read(state["run_id"])]
    assert events[0] == "run_started" and "approval_approved" in events


def test_rejected_approval_executes_nothing(ctx, graph):
    case = next(c for c in CASES if c["expected_outcome"] == "approval:send_email")
    state = run_task(graph, ctx, read(case))
    ctx.approvals.decide(state["approval_id"], False, "tester", ctx.systems, ctx.audit)
    assert sum(ctx.systems.executed_actions().values()) == 0


def test_approval_cannot_be_decided_twice(ctx, graph):
    case = next(c for c in CASES if c["expected_outcome"] == "approval:create_vendor")
    state = run_task(graph, ctx, read(case))
    ctx.approvals.decide(state["approval_id"], True, "tester", ctx.systems, ctx.audit)
    with pytest.raises(ValueError):
        ctx.approvals.decide(state["approval_id"], True, "tester", ctx.systems, ctx.audit)


def test_errors_are_caught_and_audited(ctx, graph, monkeypatch):
    def boom(_text):
        raise RuntimeError("LLM unavailable")
    monkeypatch.setattr(tools, "extract_invoice_fields", boom)
    state = run_task(graph, ctx, read(CASES[0]))
    assert state["status"] == "error" and "LLM unavailable" in state["reason"]
    assert any(r["event"] == "invoice_extract_error" for r in ctx.audit.read(state["run_id"]))


# ---------------- rule tools ----------------

def test_amount_tolerance(ctx):
    po = next(iter(ctx.systems.purchase_orders.values()))
    vendor = next(v for v in ctx.systems.vendors if v["vendor_id"] == po["vendor_id"])
    base = dict(invoice_number="INV-X", vendor_name=vendor["name"], invoice_date="2026-11-01",
                po_number=po["po_number"], currency="GBP")
    assert tools.check_po_match(ctx.systems, InvoiceFields(**base, total_amount=po["amount"] * 1.019))["passed"]
    assert not tools.check_po_match(ctx.systems, InvoiceFields(**base, total_amount=po["amount"] * 1.03))["passed"]


@pytest.mark.parametrize("number,valid", [("12345678", True), ("SC481516", True), ("1234AB", False),
                                          ("123456789", False), (None, False)])
def test_uk_company_number(number, valid):
    assert tools.validate_company_number(number, "GB")["passed"] is valid


def test_sanctions_matching_ignores_legal_suffix(ctx):
    assert not tools.screen_sanctions(ctx.systems, "OBLAST TRADING LIMITED")["passed"]
    assert tools.screen_sanctions(ctx.systems, "Greenleaf Stationery Ltd")["passed"]


def test_bank_country_check():
    d = SupplierDetails(company_name="A Ltd", registered_country="GB", bank_country="KY")
    assert not tools.check_bank_country(d)["passed"]


# ---------------- retrieval ----------------

def test_retrieval_finds_the_right_policy():
    r = Retriever(load_chunks())
    assert r.search("how do I reset my password")[0][0].source.startswith("account_help.md")
    assert r.search("refund for a faulty item")[0][0].source.startswith("refund_policy.md")


def test_retrieval_scores_unrelated_question_low():
    r = Retriever(load_chunks())
    assert r.search("recommend a good restaurant")[0][1] < 0.12


# ---------------- mock LLM ----------------

@pytest.mark.parametrize("raw,expected", [("2026-11-03", "2026-11-03"), ("Issued: 3 November 2026", "2026-11-03"),
                                          ("Invoice date 03/11/2026", "2026-11-03")])
def test_date_formats(raw, expected):
    assert mock_llm.parse_date(raw) == expected
