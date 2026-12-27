"""Every sample document from the text to the result, with the offline model."""
import pytest
from conftest import ANA, CASES, document


def outcome(run: dict) -> str:
    return f"proposed:{run['approval']['kind']}" if run["status"] == "proposed" else f"{run['status']}:{run['reason']}"


@pytest.mark.parametrize("case", CASES, ids=[f"{c['id']} {c['scenario']}" for c in CASES])
def test_case(case, service):
    run = service.run(service.submit(ANA, document(case), case["sender"]))
    assert outcome(run) in case["expected"], run["result"].get("checks")
    if "fields" in case:
        read = run["result"]["fields"]
        assert {k: read[k] for k in case["fields"]} == case["fields"]


def test_the_steps_are_recorded_and_the_audit_log_has_no_document_text(service):
    case = CASES[0]
    run = service.run(service.submit(ANA, document(case), case["sender"]))
    assert [(s["name"], s["actor"]) for s in run["result"]["steps"]] == [
        ("route", "AI"), ("read_invoice", "AI"), ("check_invoice", "Rules")]
    from sqlalchemy import select

    from business_agents.store import audit
    lines = service.store.rows(select(audit))
    assert [line["event"] for line in lines] == ["submitted", "proposed"]
    assert "Quillmora" not in str(lines) and service.store.audit_is_intact()


def test_the_web_page_explains_every_reason():
    from business_agents.config import ROOT
    from business_agents.investigation import ALLOWED
    words = (ROOT / "web" / "src" / "words.ts").read_text(encoding="utf-8")
    reasons = {e.split(":")[1] for c in CASES for e in c["expected"]} - {"payment", "email", "supplier"}
    for reason in reasons | set(ALLOWED) | {"reply_failed_checks", "no_sender", "already_waiting", "not_recognised"}:
        assert f"  {reason}: " in words, reason
