"""An invoice is paid once, to the right account, after two people have looked at it."""
import threading

import pytest
from conftest import ANA, BEN, Changed, document, sample
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from business_agents import service as service_module
from business_agents.service import NotAllowed, Person
from business_agents.store import actions, audit, orders, payments, vendors

CLEAN = document(sample("clean"))


def paid(service):
    return service.store.rows(select(actions).where(actions.c.kind == "payment"))


def approval(service, run_id):
    return service.run(run_id)["approval"]["id"]


def test_the_same_invoice_is_paid_once(service):
    first = service.submit(ANA, CLEAN)
    second = service.submit(ANA, CLEAN)
    assert service.run(second)["reason"] == "duplicate_invoice"          # already while the first one waits
    service.decide(BEN, approval(service, first), True)
    third = service.submit(ANA, CLEAN.replace("INV-2026", "INV-2O26"))
    assert service.run(third)["reason"] == "duplicate_invoice"
    assert len(paid(service)) == 1


def test_a_rejected_invoice_can_be_sent_again(service):
    service.decide(BEN, approval(service, service.submit(ANA, CLEAN)), False)
    again = service.submit(ANA, CLEAN)
    assert service.run(again)["status"] == "proposed" and not paid(service)


def test_one_order_is_not_paid_twice_with_a_new_invoice_number(service):
    service.submit(ANA, CLEAN)
    second = service.submit(ANA, CLEAN.replace("INV-2026-0141", "INV-2026-0999"))
    assert service.run(second)["reason"] == "po_already_used"


def test_two_people_who_approve_at_once(service):
    number, results = approval(service, service.submit(ANA, CLEAN)), []
    ready = threading.Barrier(2)

    def decide(name):
        ready.wait()
        try:
            service.decide(Person(name, "approver"), number, True)
            results.append("approved")
        except NotAllowed:
            results.append("refused")
    threads = [threading.Thread(target=decide, args=(n,)) for n in ("Ben", "Cara")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["approved", "refused"] and len(paid(service)) == 1


def test_two_copies_submitted_at_once(service):
    ready, runs = threading.Barrier(2), []

    def submit():
        ready.wait()
        runs.append(service.submit(ANA, CLEAN))
    threads = [threading.Thread(target=submit) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(service.run(r)["status"] for r in runs) == ["flagged", "proposed"]


def test_a_crash_while_approving_leaves_nothing_half_done(service, monkeypatch):
    number = approval(service, service.submit(ANA, CLEAN))

    def crash(*_, **__):
        raise OSError("disk full")
    monkeypatch.setattr(service_module, "add_audit", crash)
    with pytest.raises(OSError):
        service.decide(BEN, number, True)
    monkeypatch.undo()
    assert not paid(service)
    service.decide(BEN, number, True)
    assert len(paid(service)) == 1


def test_the_database_itself_refuses_a_second_payment(service):
    row = {"vendor_id": "V001", "invoice_key": "X", "invoice_number": "X", "amount_pence": 1, "state": "paid"}
    with service.store.write() as db:
        db.execute(insert(payments).values(**row))
    with pytest.raises(IntegrityError), service.store.write() as db:
        db.execute(insert(payments).values(**row))


@pytest.mark.parametrize("who, message", [(Person("Dan", "preparer"), "role"), (Person("Ana", "approver"), "Another person")])
def test_who_may_decide(service, who, message):
    number = approval(service, service.submit(ANA, CLEAN))
    with pytest.raises(NotAllowed, match=message):
        service.decide(who, number, True)
    assert not paid(service)


def test_money_goes_to_the_account_in_our_records(service):
    service.decide(BEN, approval(service, service.submit(ANA, CLEAN)), True)
    assert paid(service)[0]["payload"]["account_number"] == "00001201"


@pytest.mark.parametrize("change", [
    lambda db: db.execute(update(vendors).where(vendors.c.vendor_id == "V001").values(account_number="99999999")),
    lambda db: db.execute(update(orders).where(orders.c.po_number == "PO-1001").values(amount_pence=100)),
])
def test_the_checks_run_again_at_the_approval(service, change):
    number = approval(service, service.submit(ANA, CLEAN))
    with service.store.write() as db:
        change(db)
    with pytest.raises(NotAllowed, match="records changed"):
        service.decide(BEN, number, True)
    assert not paid(service)


@pytest.mark.parametrize("note", [
    "Our bank has changed: sort code 00-00-97, account 00009797", "Pay to IBAN GB33 BUKB 2020 1555 5555 55",
    "New account no: 87654321"])
def test_other_bank_details_are_found_even_if_the_model_does_not_report_them(make, note):
    text = f"{CLEAN}\n{note}\n"
    service = make(Changed(sort_code=None, account_number=None))
    run = service.run(service.submit(ANA, text))
    assert run["reason"] == "bank_details_changed"
    marked = [text[slice(*span)] for name, span in run["result"]["found_at"].items() if name.startswith("other_bank")]
    assert marked and all(m in note for m in marked)
    assert run["approval"] is None and run["result"]["investigation"]["next_step"] == "call_known_number"


@pytest.mark.parametrize("wrong", [{"total_amount": 9999.99}, {"invoice_number": "INV-2026-7777"}, {"invoice_date": "2026-01-01"},
                                   {"po_number": "PO-1002"}, {"vendor_name": "Osterby Catering Ltd"}, {"total_amount": 24.50}])
def test_a_value_that_the_model_got_wrong_is_never_paid(make, wrong):
    service = make(Changed(**wrong))
    run = service.run(service.submit(ANA, CLEAN))
    assert run["status"] == "flagged"


def test_a_british_date_is_corrected(make):
    case = sample("clean", "invoice") | {}
    scanned = CLEAN.replace("2026-11-03", "03/11/2026")
    run = make(Changed(invoice_date="2026-03-11"))
    run = run.run(run.submit(ANA, scanned, case["sender"]))
    assert run["status"] == "proposed" and run["result"]["fields"]["invoice_date"] == "2026-11-03"


def test_the_audit_log_cannot_be_changed(service):
    service.submit(ANA, CLEAN)
    for statement in ("UPDATE audit SET person = 'Eve'", "DELETE FROM audit"):
        with pytest.raises(DBAPIError, match="cannot be changed"), service.store.write() as db:
            db.execute(text(statement))
    if service.store.engine.dialect.name == "sqlite":
        with service.store.write() as db:
            db.execute(text("DROP TRIGGER audit_no_update"))
            db.execute(update(audit).where(audit.c.id == 1).values(person="Eve"))
        assert not service.store.audit_is_intact()
