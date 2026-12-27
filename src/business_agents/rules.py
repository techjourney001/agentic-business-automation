"""The decisions. Plain code, no model: each rule gives the same result every time and says why."""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import Connection, func, select

from business_agents import reading
from business_agents.config import MIN_POLICY_SCORE, PO_TOLERANCE, REFUND_LIMIT_PENCE
from business_agents.policies import policy
from business_agents.reading import pence, pounds
from business_agents.schemas import Invoice, Reply, Supplier, Triage
from business_agents.store import orders, payments, sanctions, vendors


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str
    reason: str            # the outcome if the check fails

    def as_dict(self) -> dict:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


def first_failure(checks: list[Check]) -> str | None:
    return next((c.reason for c in checks if not c.passed), None)


def find_vendor(db: Connection, name: str) -> dict | None:
    return next((dict(v) for v in db.execute(select(vendors)).mappings() if reading.same_name(v["name"], name)), None)


def similar_vendors(db: Connection, name: str) -> list[str]:
    return [v for v in db.scalars(select(vendors.c.name)) if reading.similar_name(v, name)]


# ---------- Does the model's answer stand in the document? ----------

def locate_invoice(invoice: Invoice, text: str) -> dict[str, tuple[int, int] | None]:
    """Where each field stands in the text. None means that the document does not contain it."""
    found = {"invoice_number": reading.find(invoice.invoice_number, text) or _same_key(invoice.invoice_number, text),
             "vendor_name": reading.find(invoice.vendor_name, text),
             "total_amount": reading.find_amount(invoice.total_amount, text)}
    if invoice.po_number:
        found["po_number"] = reading.find(invoice.po_number, text)
    if invoice.invoice_date:
        found["invoice_date"] = reading.dates(text).get(invoice.invoice_date)
    return found


def locate_supplier(supplier: Supplier, text: str) -> dict[str, tuple[int, int] | None]:
    values = {f: getattr(supplier, f) for f in ("company_name", "company_number", "vat_number")}
    return {name: reading.find(value, text) for name, value in values.items() if value}


def _same_key(value: str, text: str) -> tuple[int, int] | None:
    return next((m.span() for m in re.finditer(r"[\w/-]+", text) if reading.key(m[0]) == reading.key(value)), None)


def _in_document(found: dict) -> Check:
    missing = [name.replace("_", " ") for name, span in found.items() if span is None]
    return Check("Values stand in the document", not missing,
                 f"Not found in the text: {', '.join(missing)}" if missing else "Every extracted value was found in the text",
                 "not_in_document")


# ---------- Invoices ----------

def order_balance(db: Connection, po_number: str, without_approval: int | None = None) -> int:
    """What is already paid or waiting for approval on a purchase order."""
    query = select(func.coalesce(func.sum(payments.c.amount_pence), 0)).where(payments.c.po_number == po_number)
    if without_approval is not None:
        query = query.where(payments.c.approval_id.is_distinct_from(without_approval))
    return db.scalar(query)


def check_invoice(db: Connection, invoice: Invoice, text: str, without_approval: int | None = None) -> list[Check]:
    """All checks of an invoice, the most serious first. They run again when a person approves."""
    vendor = find_vendor(db, invoice.vendor_name)
    total = pence(invoice.total_amount)
    checks = [_in_document(locate_invoice(invoice, text)),
              Check("Amount can be paid", total > 0 and invoice.currency == "GBP",
                    f"{invoice.currency} {total / 100:,.2f}", "not_payable")]
    if invoice.net_amount is not None and invoice.vat_amount is not None:
        added = pence(invoice.net_amount) + pence(invoice.vat_amount)
        checks.append(Check("Net and VAT give the total", abs(added - total) <= 1,
                            f"{pounds(pence(invoice.net_amount))} + {pounds(pence(invoice.vat_amount))} = {pounds(added)}, "
                            f"total {pounds(total)}", "totals_do_not_add_up"))
    if vendor:
        checks.append(_bank_check(vendor, invoice, text))
        paid = db.execute(select(payments).where(
            payments.c.vendor_id == vendor["vendor_id"], payments.c.invoice_key == reading.key(invoice.invoice_number),
            payments.c.approval_id.is_distinct_from(without_approval if without_approval is not None else -1))).mappings().first()
        checks.append(Check("Not paid before", paid is None,
                            f"{paid['invoice_number']} is already {paid['state']}, {pounds(paid['amount_pence'])}" if paid
                            else "No payment with this number for the supplier", "duplicate_invoice"))
    similar = [] if vendor else similar_vendors(db, invoice.vendor_name)
    checks.append(Check("Supplier is approved", vendor is not None,
                        f"Supplier {vendor['vendor_id']}" if vendor else "Not on the list of approved suppliers"
                        + (f", but the name is close to {', '.join(similar)}" if similar else ""), "vendor_not_approved"))
    checks.append(Check("Purchase order is quoted", bool(invoice.po_number), invoice.po_number or "None", "missing_po"))
    if invoice.po_number:
        checks += _order_checks(db, invoice, vendor, total, without_approval)
    return checks


def _bank_check(vendor: dict, invoice: Invoice, text: str) -> Check:
    """Uses every bank detail in the text, so it also works if the model leaves one out."""
    codes, accounts = reading.bank_details(text)
    codes |= {re.sub(r"\D", "", invoice.sort_code)} if invoice.sort_code else set()
    accounts |= {re.sub(r"\W", "", invoice.account_number)} if invoice.account_number else set()
    other = codes - {vendor["sort_code"].replace("-", "")} or accounts - {vendor["account_number"]}
    return Check("Bank details match our records", not other,
                 "The document asks for a different account from the one in our records" if other
                 else "Same account as in our records" if codes or accounts else "None given: our records are used",
                 "bank_details_changed")


def _order_checks(db: Connection, invoice: Invoice, vendor: dict | None, total: int, without: int | None) -> list[Check]:
    order = db.execute(select(orders).where(orders.c.po_number == invoice.po_number)).mappings().first()
    right = order is not None and (vendor is None or order["vendor_id"] == vendor["vendor_id"])
    checks = [Check("Purchase order belongs to the supplier", right,
                    f"{invoice.po_number}, {pounds(order['amount_pence'])}" if right and order
                    else f"{invoice.po_number} belongs to another supplier" if order else f"{invoice.po_number} does not exist",
                    "po_not_found")]
    if not right or order is None:
        return checks
    used, limit = order_balance(db, invoice.po_number, without), order["amount_pence"] * (1 + PO_TOLERANCE)
    if used:
        checks.append(Check("Purchase order is not used up", used + total <= limit,
                            f"{pounds(used)} of {pounds(order['amount_pence'])} is already used", "po_already_used"))
    else:
        difference = total / order["amount_pence"] - 1
        checks.append(Check("Amount fits the purchase order", abs(difference) <= PO_TOLERANCE,
                            f"Invoice {pounds(total)}, order {pounds(order['amount_pence'])} ({difference:+.1%})",
                            "amount_mismatch"))
    return checks


# ---------- Suppliers ----------

UK_COMPANY = re.compile(r"\d{8}|[A-Z]{2}\d{6}")
VAT_COUNTRIES = {"GB", "IE", "DE", "FR", "NL"}


def check_supplier(db: Connection, supplier: Supplier, text: str) -> list[Check]:
    names = list(db.scalars(select(sanctions.c.name)))
    exact = [n for n in names if reading.same_name(n, supplier.company_name)]
    close = [n for n in names if reading.similar_name(n, supplier.company_name)]
    known = find_vendor(db, supplier.company_name)
    number, country = supplier.company_number, supplier.country
    valid = bool(number) and (country != "GB" or bool(UK_COMPANY.fullmatch(number)))
    return [
        Check("Not on the sanctions list", not exact, f"Same name as {exact[0]}" if exact else "No entry with this name",
              "sanctions_match"),
        Check("No similar name on the sanctions list", not close, f"Similar to {close[0]}" if close else "No similar entry",
              "possible_sanctions_match"),
        _in_document(locate_supplier(supplier, text)),
        Check("Company number is valid", valid, f"{number or 'Missing'}: " + (
            "the format fits" if valid and country == "GB" else "not checked for this country" if valid
            else "UK numbers have 8 digits, or 2 letters and 6 digits"), "invalid_company_number"),
        Check("Not a supplier already", known is None, f"Already {known['vendor_id']}" if known else "New",
              "already_a_supplier"),
        Check("Bank is in the country of registration", bool(country) and supplier.bank_country == country,
              f"Registered in {country or 'unknown'}, bank in {supplier.bank_country or 'unknown'}", "bank_country_mismatch"),
        Check("VAT number is given", bool(supplier.vat_number) or country not in VAT_COUNTRIES,
              supplier.vat_number or "Missing", "missing_vat_number"),
    ]


# These end the request. All other problems go to a person.
REJECTED = {"sanctions_match", "invalid_company_number"}


# ---------- Customer messages ----------

# "Refunds are processed within 5 days" is a policy. "Your refund has been processed" is a claim that nobody checked.
PROMISE = re.compile(r"\b(?:have|has|was|were) (?:now |already |just )?(?:been )?(?:refunded|processed|approved|credited)"
                     r"|\bwe(?:'ve| have) (?:now |already |just )?(?:issued|sent|refunded|cancelled|credited)", re.I)


def escalation(triage: Triage, message: str, sections: list[dict], sender: str | None) -> str | None:
    """Why a person must answer, or None. Amounts are read from the message itself, not only from the model."""
    asked = [pence(a) for a in re.findall(r"£\s?(\d[\d,]*(?:\.\d{1,2})?)", message)]
    if triage.refund_amount:
        asked.append(pence(triage.refund_amount))
    legal = triage.legal_action or re.search(r"\b(solicitor|lawyer|court|legal action)\b", message, re.I)
    if legal or triage.category == "complaint":
        return "sensitive"
    refund = triage.category == "refund" or re.search(r"\brefund", message, re.I)
    if refund and max(asked, default=0) > REFUND_LIMIT_PENCE:
        return "refund_over_limit"
    if triage.category == "other" or not sections:
        return "no_policy_match"
    return None if sender else "no_sender"


def reply_problems(reply: Reply, message: str, sections: list[dict]) -> list[str]:
    """What is wrong with a drafted reply. It compares sources and figures, not meaning."""
    texts = {s["source"]: s["text"] for s in sections}
    problems = [f"{source} was not one of the policy sections" for source in reply.sources if source not in texts]
    if not reply.sources:
        problems.append("no policy section is cited")
    allowed = reading.figures(message + " ".join(texts.get(s, "") for s in reply.sources))
    if invented := sorted(reading.figures(reply.reply) - allowed):
        problems.append(f"these figures are in neither the message nor the cited policy: {', '.join(invented)}")
    if PROMISE.search(reply.reply):
        problems.append("it says that something was already done, such as a refund. Only say what will happen")
    return problems


def relevant(sections: list[dict]) -> list[dict]:
    """The sections that fit the message, and the rest of the best policy. Empty if nothing fits."""
    if not sections or sections[0]["score"] < MIN_POLICY_SCORE:
        return []
    return [s for s in sections if s["score"] >= MIN_POLICY_SCORE or policy(s) == policy(sections[0])]
