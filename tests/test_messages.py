"""Replies to customers and requests from suppliers."""
import pytest
from conftest import ANA, BEN, Changed, document, sample

from business_agents import reading
from business_agents.config import DATA
from business_agents.policies import Retriever, load_chunks
from business_agents.rules import relevant
from business_agents.schemas import Reply

PASSWORD = "I can't log in to my account. How do I reset my password?"
SOURCE = "account_help.md#Resetting a password"


@pytest.mark.parametrize("changes", [
    {"reply": "We will refund you £5,000 today."}, {"sources": ["made_up_policy.md#Nothing"]}, {"sources": []},
    {"reply": "We have refunded you."}, {"reply": "The link is valid for 48 hours."}])
def test_an_invented_reply_gets_one_correction_and_is_never_sent(make, changes):
    model = Changed(**changes)
    service = make(model)
    run = service.run(service.submit(ANA, PASSWORD, "customer@mail.example"))
    assert (run["status"], run["reason"], run["approval"]) == ("escalated", "reply_failed_checks", None)
    assert sum("Your last draft was rejected" in p for p in model.prompts) == 1


def test_a_corrected_reply_is_proposed(make):
    class Learns(Changed):
        def generate(self, system, user, schema):
            answer, usage = super().generate(system, user, schema)
            if schema is Reply and "rejected" not in user:
                answer.reply = "The link is valid for 48 hours."
            return answer, usage
    service = make(Learns())
    run = service.run(service.submit(ANA, PASSWORD, "customer@mail.example"))
    assert run["status"] == "proposed" and "one correction" in run["result"]["checks"][0]["detail"]


def test_a_large_refund_is_seen_even_if_the_model_misses_it(make):
    service = make(Changed(refund_amount=None, category="shipping"))
    run = service.run(service.submit(ANA, "Please refund £950 for my late delivery.", "customer@mail.example"))
    assert run["reason"] == "refund_over_limit"


def test_a_message_without_a_sender_needs_a_person(service):
    assert service.run(service.submit(ANA, PASSWORD))["reason"] == "no_sender"


@pytest.mark.parametrize("name, close", [
    ("Oblanska Tradlng Ltd", True), ("Oblanska Trading Group Ltd", True), ("OBLANSKA-TRADING Co", True),
    ("Vostrel Export", True), ("Greenquill Stationery Ltd", False), ("Trading Post Ltd", False)])
def test_sanctions_names(name, close):
    assert reading.similar_name("Oblanska Trading Ltd", name) or reading.similar_name("Vostrel Export Group", name) if close \
        else not reading.similar_name("Oblanska Trading Ltd", name)


def test_a_supplier_is_added_once(service):
    case = sample("supplier", "supplier")
    first = service.run(service.submit(ANA, document(case), case["sender"]))
    assert first["status"] == "proposed"
    assert service.run(service.submit(ANA, document(case), case["sender"]))["reason"] == "already_waiting"
    service.decide(BEN, first["approval"]["id"], True)
    assert service.run(service.submit(ANA, document(case), case["sender"]))["reason"] == "already_waiting"


def test_policy_search():
    search = Retriever(load_chunks(DATA / "knowledge_base")).search
    assert search("how do I reset my password")[0]["source"] == SOURCE
    faulty = relevant(search("The headphones I bought for £59 stopped working after 3 days. Can I get my money back?"))
    assert "refund_policy.md#Faulty or damaged items" in [s["source"] for s in faulty]
    assert relevant(search("recommend a good restaurant")) == []
    assert search("recommend a good restaurant")[0]["score"] < 0.12


def test_reading():
    assert reading.figures("£1,200.00 and 109134.7, 3") == {"1200", "109134.70", "3"}
    assert reading.dates("05/11/2026, 31/02/2026 and 3 November 2026").keys() == {"2026-11-05", "2026-11-03"}
    assert reading.key("INV-2O26-0l41") == reading.key("inv 2026 0141")
    text = "Net 100.00 Total 1,100.00 or 11100.00"
    assert text[slice(*reading.find_amount(1100, text))] == "1,100.00"
    assert reading.find("PO-100", "PO-1001") is None
    assert reading.bank_details("2026-11-03 INV-2026-0141 £12.50") == (set(), set())
