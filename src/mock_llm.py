"""Offline, rule-based stand-in for an LLM.

It has the same interface as a LangChain chat model
(llm.with_structured_output(Schema).invoke(messages)), so the whole system can run
and be tested without an API key. It uses regular expressions and keyword rules,
which makes it a useful baseline to compare the real LLM against.
"""
from __future__ import annotations

import re
from typing import Optional

from src.schemas import InvoiceFields, SupplierDetails, SupportReply, TaskRoute, TicketTriage

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}

COUNTRIES = {
    "united kingdom": "GB", "uk": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
    "ireland": "IE", "germany": "DE", "france": "FR", "netherlands": "NL",
    "cayman islands": "KY", "cyprus": "CY",
}


def _search(pattern: str, text: str, flags=re.IGNORECASE) -> Optional[str]:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def _amount(raw: str) -> float:
    return float(raw.replace(",", ""))


def _country(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    raw = raw.strip().lower().removeprefix("the ").strip(" .")
    return COUNTRIES.get(raw)


def parse_date(text: str) -> Optional[str]:
    iso = _search(r"(\d{4}-\d{2}-\d{2})", text)
    if iso:
        return iso
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})", text)
    if m and m.group(2).lower() in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return None


def parse_invoice(text: str) -> InvoiceFields:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    vendor = (_search(r"^\s*(?:From|Supp[l1]ier|Issued by)\s*[:\-]\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
              or lines[0])
    date_line = _search(r"((?:Date|Issued|Invoice date)[^\n]*)", text) or text
    total_line = _search(r"^\s*((?:Total Due|Amount payable|TOTAL)\b[^\n]*)", text, re.IGNORECASE | re.MULTILINE) or ""
    amount = re.findall(r"(\d[\d,]*\.\d{2})", total_line)
    currency = "EUR" if re.search(r"€|EUR", total_line) else "GBP"
    return InvoiceFields(
        invoice_number=_search(r"(INV-\d{4}-\d{4})", text) or "UNKNOWN",
        vendor_name=vendor,
        invoice_date=parse_date(date_line) or "",
        po_number=_search(r"(PO-\d{4})", text),
        currency=currency,
        total_amount=_amount(amount[-1]) if amount else 0.0,
    )


def parse_triage(text: str) -> TicketTriage:
    t = text.lower()
    legal = bool(re.search(r"solicitor|lawyer|legal action|court", t))
    if legal or re.search(r"complaint|unacceptable", t):
        category = "complaint"
    elif re.search(r"refund|money back", t):
        category = "refund"
    elif re.search(r"invoice|charged|billing|receipt", t):
        category = "invoice_query"
    elif re.search(r"parcel|deliver|ship|arrived|tracking", t):
        category = "shipping"
    elif re.search(r"log in|login|password|account", t):
        category = "account"
    else:
        category = "other"
    refund = _search(r"£\s?(\d+(?:\.\d{1,2})?)", text) if category == "refund" else None
    return TicketTriage(category=category, refund_amount=float(refund) if refund else None,
                        mentions_legal_action=legal)


def parse_supplier(text: str) -> SupplierDetails:
    name = (_search(r"Company name:\s*([^\n,]+)", text)
            or _search(r"We are ([A-Z][\w&' ]+?(?:Ltd|Limited|GmbH|plc|Teoranta))", text, 0)
            or "UNKNOWN")
    number = _search(r"company (?:registration )?number(?: is)?[:\s]+([A-Z0-9]+)", text)
    reg = _country(_search(r"registered in ([A-Za-z ]+?)[.,\n]", text))
    bank = _country(_search(r"bank account is (?:held )?in ([A-Za-z ]+?)[.,\n]", text))
    vat = _search(r"VAT (?:number|no\.?)(?: is)?[:\s]+([A-Z]{2}[A-Z0-9]+)", text)
    return SupplierDetails(company_name=name.strip(), company_number=number, registered_country=reg or "GB",
                           bank_country=bank, vat_number=vat)


def parse_reply(text: str) -> SupportReply:
    sources = re.findall(r"\[source: ([^\]]+)\]", text)
    context = text.split("CONTEXT:", 1)[-1]
    first = re.split(r"\[source: [^\]]+\]", context)
    snippet = first[1].strip().split("\n\n")[0] if len(first) > 1 else ""
    reply = ("Thank you for getting in touch. " + snippet).strip()
    return SupportReply(reply=reply, sources=sources[:1], confident=bool(sources))


def route(text: str) -> TaskRoute:
    if re.search(r"INV-\d{4}-\d{4}", text):
        return TaskRoute(task_type="invoice")
    if re.search(r"supplier|company (?:registration )?number", text, re.IGNORECASE):
        return TaskRoute(task_type="supplier")
    return TaskRoute(task_type="support")


PARSERS = {
    TaskRoute: route,
    InvoiceFields: parse_invoice,
    TicketTriage: parse_triage,
    SupplierDetails: parse_supplier,
    SupportReply: parse_reply,
}


class _Structured:
    def __init__(self, schema):
        self.schema = schema

    def invoke(self, messages):
        user_text = messages[-1][1] if isinstance(messages[-1], tuple) else str(messages[-1])
        return PARSERS[self.schema](user_text)


class MockLLM:
    def with_structured_output(self, schema, **_):
        return _Structured(schema)
