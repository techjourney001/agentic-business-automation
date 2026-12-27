"""The investigation agent's tools, and the checks of its answer.

The agent chooses which records to read. It cannot write, pay or send: its email is a draft that a person must approve.
"""
from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from business_agents import reading, rules
from business_agents.reading import pence, pounds
from business_agents.schemas import Investigation, Invoice, Statement
from business_agents.store import Store, orders, payments, vendors

# What a person may be advised to do for each reason. An email is possible only where ask_supplier is allowed.
ALLOWED = {
    "missing_po": ("ask_supplier", "ask_buyer"),
    "po_not_found": ("ask_supplier", "ask_buyer"),
    "amount_mismatch": ("ask_supplier", "ask_buyer"),
    "po_already_used": ("ask_supplier", "ask_buyer", "reject_invoice"),
    "duplicate_invoice": ("reject_invoice", "ask_supplier"),
    "totals_do_not_add_up": ("ask_supplier",),
    "vendor_not_approved": ("ask_buyer", "reject_invoice"),
    "bank_details_changed": ("call_known_number",),      # never by email: the sender may be the fraudster
    "not_in_document": ("check_by_hand",),
    "not_payable": ("check_by_hand",),
}


class PurchaseOrder(BaseModel):
    """Look up one purchase order: supplier, description, amount and what is already used."""
    model_config = ConfigDict(extra="forbid")
    po_number: str


class OrdersOfSupplier(BaseModel):
    """List the purchase orders of an approved supplier with what is left on each. Finds the right order for an invoice."""
    model_config = ConfigDict(extra="forbid")
    supplier_name: str


class PaymentHistory(BaseModel):
    """List the payments to an approved supplier, paid or waiting for approval."""
    model_config = ConfigDict(extra="forbid")
    supplier_name: str


class SimilarSuppliers(BaseModel):
    """Find approved suppliers with a similar name. Use it when a supplier is not approved."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(description="Name as written on the invoice")


TOOLS: dict[str, type[BaseModel]] = {"purchase_order": PurchaseOrder, "orders_of_supplier": OrdersOfSupplier,
                                     "payment_history": PaymentHistory, "similar_suppliers": SimilarSuppliers}


class Refused(ValueError):
    """A search that is not possible. The model sees the reason. Any other error is a bug and stops the investigation."""


class Toolbox:
    """The searches for one invoice. `facts` grows with each result, `calls` records all of them."""

    def __init__(self, store: Store, invoice: Invoice, checks: list[rules.Check]):
        self.store, self.invoice, self.calls = store, invoice, []
        self.facts = {"F1": f"Invoice {invoice.invoice_number} from {invoice.vendor_name}, "
                            f"total {_money(invoice)}, "
                            f"purchase order {invoice.po_number or 'not given'}."}
        for number, check in enumerate((c for c in checks if not c.passed), start=2):
            self.facts[f"F{number}"] = f"Failed check: {check.name}. {check.detail}."

    def call(self, name: str, arguments: dict | str) -> str:
        try:
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            if name not in TOOLS:
                raise Refused("unknown tool")
            fact = getattr(self, f"_{name}")(TOOLS[name].model_validate(arguments))
        except ValidationError as error:
            result = {"error": "; ".join(f"{e['loc'][0] if e['loc'] else 'input'}: {e['msg']}" for e in error.errors())}
        except (Refused, json.JSONDecodeError) as error:
            result = {"error": str(error)}
        else:
            identifier = f"T{sum('id' in c for c in self.calls) + 1}"
            self.facts[identifier] = fact
            result = {"id": identifier, "fact": fact}
        self.calls.append({"tool": name, "arguments": arguments, **result})
        return json.dumps(result, ensure_ascii=False)

    def _vendor(self, name: str) -> dict:
        with self.store.engine.connect() as db:
            if vendor := rules.find_vendor(db, name):
                return vendor
        raise Refused("this is not an approved supplier")

    def _describe(self, order: dict) -> str:
        with self.store.engine.connect() as db:
            used = rules.order_balance(db, order["po_number"])
        return (f"{order['po_number']} ({order['description']}): {pounds(order['amount_pence'])}, "
                f"{pounds(used)} used, {pounds(max(0, order['amount_pence'] - used))} left")

    def _purchase_order(self, a: PurchaseOrder) -> str:
        found = self.store.rows(select(orders, vendors.c.name).join(vendors).where(orders.c.po_number == a.po_number.strip()))
        if not found:
            raise Refused("there is no purchase order with this number")
        return f"Purchase order of {found[0]['name']}. {self._describe(found[0])}."

    def _orders_of_supplier(self, a: OrdersOfSupplier) -> str:
        vendor = self._vendor(a.supplier_name)
        found = self.store.rows(select(orders).where(orders.c.vendor_id == vendor["vendor_id"]).order_by(orders.c.po_number))
        return f"Purchase orders of {vendor['name']}. " + ("; ".join(map(self._describe, found)) or "None") + "."

    def _payment_history(self, a: PaymentHistory) -> str:
        vendor = self._vendor(a.supplier_name)
        found = self.store.rows(select(payments).where(payments.c.vendor_id == vendor["vendor_id"]).order_by(payments.c.id))
        return f"Payments to {vendor['name']}. " + ("; ".join(
            f"{p['invoice_number']}: {pounds(p['amount_pence'])} on {p['po_number'] or 'no order'}, {p['state']}"
            for p in found) or "None") + "."

    def _similar_suppliers(self, a: SimilarSuppliers) -> str:
        with self.store.engine.connect() as db:
            found = rules.similar_vendors(db, a.name)
        return f"Approved suppliers with a similar name: {', '.join(found) or 'none'}."


def problems(answer: Investigation, reason: str, facts: dict[str, str]) -> list[str]:
    """What is wrong with the agent's answer. It compares ids, figures and steps, not meaning."""
    found = []
    for statement in [answer.cause, *answer.findings]:
        if not statement.evidence or set(statement.evidence) - set(facts):
            found.append(f"a sentence has no valid evidence: {statement.text}")
        elif extra := _figures(statement.text) - _figures(" ".join(facts[i] for i in statement.evidence)):
            found.append(f"figures without evidence: {', '.join(sorted(extra))}")
    if answer.next_step not in ALLOWED[reason]:
        found.append(f"the next step {answer.next_step} is not allowed for {reason}")
    if (answer.next_step == "ask_supplier") != bool(answer.email_body and answer.email_subject):
        found.append("an email is needed for ask_supplier, and only for it")
    if answer.email_body:
        email = f"{answer.email_subject} {answer.email_body}"
        if extra := _figures(email) - _figures(" ".join(facts.values())):
            found.append(f"figures in the email without evidence: {', '.join(sorted(extra))}")
        if any(reading.bank_details(email)):
            found.append("the email contains bank details")
        if shown := [i for i in facts if re.search(rf"\b{i}\b", email)]:
            found.append(f"the email shows our internal fact ids: {', '.join(shown)}")
    return found


def _money(invoice: Invoice) -> str:
    amount = pounds(pence(invoice.total_amount))
    return amount if invoice.currency == "GBP" else f"{invoice.currency} {amount.removeprefix('£')}"


def _figures(text: str) -> set[str]:
    return {f for f in reading.figures(text) if float(f) > 10}       # small numbers are counts, such as "two orders"


def template(reason: str, box: Toolbox) -> Investigation:
    """A plain answer without a model: used offline, and when an agent's answer fails the checks."""
    order = next((f for f in box.facts if f.startswith("T")), None)
    failed = [i for i in box.facts if i.startswith("F") and i != "F1"] or ["F1"]
    causes = {
        "missing_po": "The invoice does not quote a purchase order.",
        "po_not_found": "The purchase order on the invoice is not one of this supplier's orders.",
        "amount_mismatch": "The invoice does not match the amount of its purchase order.",
        "po_already_used": "The purchase order does not have enough left for this invoice.",
        "duplicate_invoice": "This invoice was already received.",
        "totals_do_not_add_up": "The net amount and the VAT do not give the total.",
        "vendor_not_approved": "The company is not an approved supplier.",
        "bank_details_changed": "The invoice asks for payment to a different account from the one in our records.",
        "not_in_document": "A value that was read is not in the document.",
        "not_payable": "The amount or the currency cannot be paid."}
    step = ALLOWED[reason][0]
    findings = [Statement(text=box.facts[i], evidence=[i]) for i in [failed[0], *([order] if order else [])]]
    number = box.invoice.invoice_number
    needs = {"missing_po": "Please send us the purchase order number.",
             "totals_do_not_add_up": "Please check the amounts and send a corrected invoice."}
    email = (f"Hello,\n\nWe received your invoice {number} and cannot process it yet. {causes[reason]} "
             f"{needs.get(reason, 'Please check the invoice and send us a corrected version.')}\n\n"
             "Kind regards,\nAccounts Payable")
    return Investigation(cause=Statement(text=causes[reason], evidence=[failed[0]]), findings=findings, next_step=step,
                         email_subject=f"Your invoice {number}" if step == "ask_supplier" else None,
                         email_body=email if step == "ask_supplier" else None)
