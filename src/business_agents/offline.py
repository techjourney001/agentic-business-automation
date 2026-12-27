"""Fixed patterns that stand in for a language model. For the demo without an account, and for the tests.

They were written for the sample documents, so their score only shows that the application works.
"""
from __future__ import annotations

import re

from pydantic import BaseModel

from business_agents import investigation, reading
from business_agents.config import MODELS
from business_agents.investigation import Toolbox
from business_agents.llm import Meter, Usage
from business_agents.schemas import Investigation, Invoice, Reply, Route, Supplier, Triage

COUNTRIES = {"united kingdom": "GB", "uk": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "ireland": "IE",
             "germany": "DE", "france": "FR", "netherlands": "NL", "cayman islands": "KY"}


def first(pattern: str, text: str) -> str | None:
    found = re.search(pattern, text, re.I | re.M)
    return found[1].strip() if found else None


def amount(pattern: str, text: str) -> float | None:
    found = first(pattern + r"[^\d\n]*(\d[\d,]*\.\d{2})", text)
    return float(found.replace(",", "")) if found else None


def route(text: str) -> Route:
    if re.search(r"invoice (?:no|date)|tax invoice|lnvoice|total due|amount payable", text, re.I):
        kind = "invoice"
    elif re.search(r"supplier|company (?:registration )?number", text, re.I):
        kind = "supplier"
    elif re.search(r"order|refund|deliver|ship|account|password|parcel|service|invoice|\?", text, re.I):
        kind = "support"
    else:
        kind = "other"
    return Route(task_type=kind)


def invoice(text: str) -> Invoice:
    dated = first(r"((?:date|issued)[^\n]*)", text) or text
    codes, accounts = reading.SORT_CODE.findall(text), reading.ACCOUNT.findall(text)
    return Invoice(
        invoice_number=first(r"(?:invoice no|our ref|#)\W+([\w-]+)", text) or "unknown",
        vendor_name=first(r"^(?:from|supp[l1]ier)\s*:\s*(.+)$", text) or text.strip().splitlines()[0].strip(),
        invoice_date=next(iter(reading.dates(dated)), None), po_number=first(r"\b(PO-\d+)\b", text),
        currency="EUR" if re.search(r"€|\bEUR\b", text) else "GBP",
        net_amount=amount(r"^(?:subtotal|sub-tota1|net)", text),
        vat_amount=amount(r"(?:VAT(?: @)? ?\(?20%\)?|V\.A\.T 20%)", text),
        total_amount=amount(r"^(?:total due|amount payable|total \(inc vat\))", text) or 0.0,
        sort_code=codes[0] if codes else None, account_number=accounts[0] if accounts else None)


def triage(text: str) -> Triage:
    patterns = [("complaint", r"solicitor|lawyer|legal action|court|complaint|unacceptable"), ("refund", r"refund|money back"),
                ("invoice_query", r"invoice|charged|billing|receipt"), ("shipping", r"parcel|deliver|ship|tracking"),
                ("account", r"log in|password|account")]
    category = next((name for name, pattern in patterns if re.search(pattern, text, re.I)), "other")
    asked = first(r"£\s?(\d[\d,]*(?:\.\d{1,2})?)", text) if category == "refund" else None
    return Triage(category=category, refund_amount=float(asked.replace(",", "")) if asked else None,
                  legal_action=bool(re.search(r"solicitor|lawyer|legal action|court", text, re.I)))


def reply(text: str) -> Reply:
    source, section = re.search(r"\[(\S+?\.md#[^\]]+)\]\n(.+)", text).groups()
    return Reply(reply=f"Thank you for your message. {section}", sources=[source], answered=True)


def supplier(text: str) -> Supplier:
    def country(pattern: str) -> str | None:
        name = (first(pattern, text) or "").lower().removeprefix("the ")
        return COUNTRIES.get(name)
    return Supplier(
        company_name=first(r"company name: *(.+)$", text) or first(r"we are ([^,\n]+?),? registered", text) or "unknown",
        company_number=first(r"company (?:registration )?number(?: is)?[: ]+([A-Z0-9]+)", text),
        country=country(r"registered in ([a-z ]+?)[.,\n]"), bank_country=country(r"account is held in ([a-z ]+?)[.,\n]"),
        vat_number=first(r"VAT number(?: is)?[: ]+([A-Z]{2}[A-Z0-9]+)", text))


PARSERS = {Route: route, Invoice: invoice, Triage: triage, Reply: reply, Supplier: supplier}


class OfflineModel:
    def __init__(self, model: str = MODELS["offline"]):
        self.model = model

    def generate(self, system: str, user: str, schema: type[BaseModel]) -> tuple[BaseModel, Usage]:
        return PARSERS[schema](user), Usage(self.model)

    def investigate(self, system: str, user: str, tools: Toolbox, meter: Meter, reason: str) -> Investigation:
        paper = tools.invoice
        if reason == "vendor_not_approved":
            tools.call("similar_suppliers", {"name": paper.vendor_name})
        elif reason in ("amount_mismatch", "po_already_used"):
            tools.call("purchase_order", {"po_number": paper.po_number})
        elif reason in ("missing_po", "po_not_found"):
            tools.call("orders_of_supplier", {"supplier_name": paper.vendor_name})
        elif reason in ("duplicate_invoice", "bank_details_changed"):
            tools.call("payment_history", {"supplier_name": paper.vendor_name})
        return investigation.template(reason, tools)
