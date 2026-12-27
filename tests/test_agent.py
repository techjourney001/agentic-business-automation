"""The investigation agent can search but not act, and its answer is checked."""
import json

import pytest
from conftest import ANA, BEN, CASES, document, sample

from business_agents import investigation
from business_agents.investigation import ALLOWED, TOOLS, Toolbox, problems, template
from business_agents.llm import ModelError
from business_agents.offline import OfflineModel
from business_agents.schemas import Investigation, Statement

STOPPED = [c for c in CASES if c["type"] == "invoice" and c["expected"][0].startswith("flagged")]


class Agent(OfflineModel):
    def __init__(self, answer):
        super().__init__()
        self.answer = answer

    def investigate(self, system, user, tools, meter, reason):
        tools.call("orders_of_supplier", {"supplier_name": tools.invoice.vendor_name})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def answer(text="The order is PO-1015.", evidence=("T1",), step="ask_buyer", email=None):
    return Investigation(cause=Statement(text=text, evidence=list(evidence)), findings=[], next_step=step,
                         email_subject="Your invoice" if email else None, email_body=email)


@pytest.mark.parametrize("case", STOPPED, ids=[c["scenario"] for c in STOPPED])
def test_every_stopped_invoice_gets_a_checked_explanation(case, service):
    run = service.run(service.submit(ANA, document(case), case["sender"]))
    found = run["result"]["investigation"]
    assert found["note"] is None and found["next_step"] in ALLOWED[run["reason"]]
    assert not problems(Investigation(**{k: v for k, v in found.items() if k != "note"}), run["reason"], run["result"]["facts"])
    if run["approval"]:                       # only an email, and only to the address in our records
        assert run["approval"]["kind"] == "email"
        assert run["approval"]["payload"]["to"].endswith(".example")


def test_the_email_goes_to_the_address_in_our_records(service):
    case = sample("no order")
    run = service.run(service.submit(ANA, document(case), "attacker@evil.example"))
    assert run["approval"]["payload"]["to"] == "accounts@osterby.example"
    service.decide(BEN, run["approval"]["id"], True)


def test_the_agent_finds_the_missing_order(service):
    case = sample("no order")
    run = service.run(service.submit(ANA, document(case), case["sender"]))
    order = next(f for i, f in run["result"]["facts"].items() if i.startswith("T"))
    assert f"£{case['fields']['total_amount']:,.2f} left" in order


@pytest.mark.parametrize("wrong", [
    answer(evidence=["T9"]), answer(evidence=[]), answer("The order is worth £48,213.77."), answer(step="reject_invoice"),
    answer(step="ask_supplier"), answer(step="ask_supplier", email="We will pay £48,213.77."),
    answer(step="ask_supplier", email="Please send us the order number. [F1, F2]"),
    answer(step="ask_supplier", email="Please confirm sort code 00-00-06, account 00001206."), ModelError("no answer")])
def test_a_wrong_answer_is_replaced_by_the_template(make, wrong):
    service = make(Agent(wrong))
    run = service.run(service.submit(ANA, document(sample("no order"))))
    found = run["result"]["investigation"]
    assert found["note"] and found["cause"]["text"] == "The invoice does not quote a purchase order."


def test_the_tools_only_read_and_refuse_bad_calls(service):
    from business_agents.schemas import Invoice
    invoice = Invoice(**(sample("no order")["fields"] | {"sort_code": None, "account_number": None}))
    box = Toolbox(service.store, invoice, [])
    tables = service.store.rows
    from sqlalchemy import select

    from business_agents.store import meta
    before = {t: tables(select(t)) for t in meta.sorted_tables}
    assert set(TOOLS) == {"purchase_order", "orders_of_supplier", "payment_history", "similar_suppliers"}
    for name, arguments in [("purchase_order", {"po_number": "PO-1001"}), ("purchase_order", {"po_number": "'; DROP TABLE runs"}),
                            ("pay", {}), ("payment_history", "{"), ("payment_history", {"supplier_name": "Nobody"}),
                            ("payment_history", {"supplier_name": "Osterby Catering", "extra": 1}),
                            ("similar_suppliers", {"name": "Velquist IT Servlces"})]:
        json.loads(box.call(name, arguments))
    assert [("id" in c) for c in box.calls] == [True, False, False, False, False, False, True]
    assert "Velquist IT Services Ltd" in box.facts["T2"]
    assert before == {t: tables(select(t)) for t in meta.sorted_tables}
    assert template("missing_po", box).next_step == "ask_supplier"


def test_every_reason_has_a_next_step(service):
    import inspect
    import re

    from business_agents.rules import check_invoice
    source = inspect.getsource(inspect.getmodule(check_invoice)).split("# ---------- Suppliers")[0]
    reasons = set(re.findall(r'"([a-z]+(?:_[a-z]+)+)"\)', source)) - {"vendor_id", "vat_number"}
    assert reasons <= set(ALLOWED), reasons - set(ALLOWED)
    assert set(investigation.ALLOWED["bank_details_changed"]) == {"call_known_number"}


def test_a_foreign_amount_is_not_called_pounds(service):
    case = sample("in euros")
    run = service.run(service.submit(ANA, document(case), case["sender"]))
    assert "EUR 510.00" in run["result"]["facts"]["F1"] and "£" not in run["result"]["facts"]["F1"]


def test_invisible_characters_are_removed():
    assert Statement(text="PO-\u200b1001 \u200cis open.\u200c", evidence=["F1"]).text == "PO-1001 is open."
