"""Reusable tools the agents call.

LLM tools turn unstructured text into structured data. Rule tools make the business
decisions, so every decision is deterministic, testable and explainable.
External actions (payments, emails, vendor creation) are NOT tools: they can only run
through the approval queue (see approvals.py).
"""
from __future__ import annotations

import re

from src import config
from src.llm import structured_call
from src.rag import Retriever
from src.schemas import InvoiceFields, SupplierDetails, SupportReply, TaskRoute, TicketTriage
from src.systems import BusinessSystems

# ---------------------------------------------------------------- LLM tools

ROUTER_PROMPT = "You classify incoming business documents and messages. Choose the single best task type."

INVOICE_PROMPT = """You extract fields from supplier invoices. The text may come from OCR and contain typos
in labels. Return the invoice number, the issuing vendor's company name, the invoice date as YYYY-MM-DD,
the purchase order number (null if there is none), the ISO currency code and the total amount due
including VAT. Never invent values."""

TRIAGE_PROMPT = """You triage customer support messages for an online retailer.
Categories: refund, shipping, account, invoice_query (VAT invoices, billing, double charges),
complaint (formal complaints or threats), other (anything unrelated to our services).
Extract the refund amount in GBP if the customer asks for a specific refund."""

REPLY_PROMPT = """You are a customer support agent. Answer the customer using ONLY the policy context.
Be concise, friendly and specific. In `sources`, list the [source: ...] references you relied on,
copied exactly. If the context does not answer the question, set confident to false."""

SUPPLIER_PROMPT = """You extract details from supplier onboarding requests. Return the company name,
the company registration number exactly as written, the country of registration and the country where
the bank account is held as ISO two-letter codes (United Kingdom = GB), and the VAT number exactly as
written. Use null for anything not stated. Never invent values."""


def classify_task(text: str) -> tuple[TaskRoute, int]:
    return structured_call(TaskRoute, ROUTER_PROMPT, text)


def extract_invoice_fields(text: str) -> tuple[InvoiceFields, int]:
    return structured_call(InvoiceFields, INVOICE_PROMPT, text)


def triage_ticket(text: str) -> tuple[TicketTriage, int]:
    return structured_call(TicketTriage, TRIAGE_PROMPT, text)


def draft_support_reply(ticket: str, chunks: list[dict]) -> tuple[SupportReply, int]:
    context = "\n\n".join(f"[source: {c['source']}]\n{c['text']}" for c in chunks)
    user = f"CUSTOMER MESSAGE:\n{ticket}\n\nCONTEXT:\n{context}"
    reply, retries = structured_call(SupportReply, REPLY_PROMPT, user)
    # Models sometimes copy the "[source: ...]" wrapper; keep just the reference
    reply.sources = [s.strip().removeprefix("[source:").removesuffix("]").strip() for s in reply.sources]
    return reply, retries


def extract_supplier_details(text: str) -> tuple[SupplierDetails, int]:
    return structured_call(SupplierDetails, SUPPLIER_PROMPT, text)


# ---------------------------------------------------------------- retrieval tool

def search_knowledge_base(retriever: Retriever, query: str, k: int = 3) -> list[dict]:
    return [{"source": c.source, "text": c.text, "score": s} for c, s in retriever.search(query, k)]


# ---------------------------------------------------------------- rule tools

def _check(name: str, passed: bool, detail: str) -> dict:
    return {"check": name, "passed": passed, "detail": detail}


def check_vendor_approved(systems: BusinessSystems, vendor_name: str) -> dict:
    vendor = systems.find_vendor(vendor_name)
    return _check("vendor_approved", vendor is not None,
                  f"Matched approved vendor {vendor['vendor_id']}" if vendor else f"'{vendor_name}' is not an approved vendor")


def check_duplicate_invoice(systems: BusinessSystems, invoice_number: str) -> dict:
    paid = systems.is_invoice_paid(invoice_number)
    return _check("not_duplicate", not paid, "Already paid" if paid else "Not previously paid")


def lookup_purchase_order(systems: BusinessSystems, po_number: str | None) -> dict:
    if not po_number:
        return _check("po_present", False, "No purchase order number on the invoice")
    po = systems.get_purchase_order(po_number)
    return _check("po_found", po is not None, f"Found {po_number}" if po else f"{po_number} not found in ERP")


def check_po_match(systems: BusinessSystems, invoice: InvoiceFields) -> dict:
    po = systems.get_purchase_order(invoice.po_number or "")
    vendor = systems.find_vendor(invoice.vendor_name)
    if po is None or vendor is None:
        return _check("po_matches", False, "Cannot compare: PO or vendor missing")
    if po["vendor_id"] != vendor["vendor_id"]:
        return _check("po_matches", False, f"{po['po_number']} belongs to another vendor")
    if po["currency"] != invoice.currency:
        return _check("po_matches", False, f"Currency {invoice.currency} differs from PO {po['currency']}")
    diff = (invoice.total_amount - po["amount"]) / po["amount"]
    ok = abs(diff) <= config.PO_AMOUNT_TOLERANCE
    return _check("po_matches", ok, f"Invoice {invoice.total_amount:.2f} vs PO {po['amount']:.2f} ({diff:+.1%})")


def screen_sanctions(systems: BusinessSystems, company_name: str) -> dict:
    hit = systems.sanctions_match(company_name)
    return _check("sanctions_clear", hit is None, f"Matches sanctions entry '{hit}'" if hit else "No sanctions match")


def validate_company_number(number: str | None, country: str) -> dict:
    if country != "GB":
        return _check("company_number_valid", True, f"Format not validated for {country}")
    valid = bool(number and re.fullmatch(r"(\d{8}|[A-Z]{2}\d{6})", number))
    return _check("company_number_valid", valid,
                  f"'{number}' is a valid UK company number" if valid else f"'{number}' is not a valid UK company number")


def check_bank_country(details: SupplierDetails) -> dict:
    ok = details.bank_country is not None and details.bank_country == details.registered_country
    return _check("bank_country_matches", ok,
                  f"Bank in {details.bank_country}, registered in {details.registered_country}")


def check_vat_number(details: SupplierDetails) -> dict:
    required = details.registered_country in {"GB", "IE", "DE", "FR", "NL"}
    ok = bool(details.vat_number) or not required
    return _check("vat_number_present", ok, "VAT number provided" if details.vat_number else "VAT number missing")


TOOL_REGISTRY = {
    "classify_task": "LLM: route a document to the right workflow",
    "extract_invoice_fields": "LLM: structured fields from invoice text",
    "triage_ticket": "LLM: categorise a support message and extract refund amount",
    "draft_support_reply": "LLM: grounded reply with source references",
    "extract_supplier_details": "LLM: structured fields from an onboarding request",
    "search_knowledge_base": "RAG: rank policy sections with source references",
    "check_vendor_approved": "Rule: vendor is on the approved list",
    "check_duplicate_invoice": "Rule: invoice has not been paid before",
    "lookup_purchase_order": "Rule: PO exists in the ERP",
    "check_po_match": "Rule: vendor, currency and amount (±2%) match the PO",
    "screen_sanctions": "Rule: company is not on the sanctions list",
    "validate_company_number": "Rule: UK company number format",
    "check_bank_country": "Rule: bank country matches country of registration",
    "check_vat_number": "Rule: VAT number present where required",
}
