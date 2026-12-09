"""The agents, written as LangGraph node functions.

  Router agent      decides which workflow a task belongs to
  Document agent    extracts structured data from invoices and supplier requests
  Support agent     triages customer messages and drafts grounded replies (RAG)
  Compliance agent  runs rule checks and decides the outcome

Each node receives the current state and returns only the fields it changes.
A decision node either ends the run (flagged / rejected / escalated) or proposes an
external action, which the approval gate turns into a pending human approval.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src import config, tools
from src.approvals import ApprovalStore
from src.audit import AuditLog
from src.rag import Retriever, load_chunks
from src.schemas import InvoiceFields, SupplierDetails, TicketTriage
from src.systems import BusinessSystems


@dataclass
class Context:
    systems: BusinessSystems
    retriever: Retriever
    audit: AuditLog
    approvals: ApprovalStore


def make_context(runtime_dir: Path = config.RUNTIME_DIR) -> Context:
    return Context(
        systems=BusinessSystems(runtime_dir=runtime_dir),
        retriever=Retriever(load_chunks()),
        audit=AuditLog(runtime_dir / "audit.jsonl"),
        approvals=ApprovalStore(runtime_dir / "approvals.json"),
    )


def _fail_reason(checks: list[dict], order: list[tuple[str, str]]) -> str | None:
    failed = {c["check"] for c in checks if not c["passed"]}
    return next((reason for check, reason in order if check in failed), None)


# ------------------------------------------------------------------ router agent

def route(ctx: Context, state: dict) -> dict:
    if state.get("task_type"):
        return {}
    result, retries = tools.classify_task(state["input_text"])
    return {"task_type": result.task_type, "llm_retries": state.get("llm_retries", 0) + retries}


# ------------------------------------------------------------------ invoice workflow

def invoice_extract(ctx: Context, state: dict) -> dict:
    fields, retries = tools.extract_invoice_fields(state["input_text"])
    return {"extracted": fields.model_dump(), "llm_retries": state.get("llm_retries", 0) + retries}


def invoice_validate(ctx: Context, state: dict) -> dict:
    inv = InvoiceFields(**state["extracted"])
    s = ctx.systems
    checks = [
        tools.lookup_purchase_order(s, inv.po_number),
        tools.check_duplicate_invoice(s, inv.invoice_number),
        tools.check_vendor_approved(s, inv.vendor_name),
    ]
    if inv.po_number and s.get_purchase_order(inv.po_number) and s.find_vendor(inv.vendor_name):
        checks.append(tools.check_po_match(s, inv))
    return {"checks": checks}


INVOICE_FAILURES = [
    ("po_present", "missing_po"),
    ("not_duplicate", "duplicate_invoice"),
    ("vendor_approved", "vendor_not_approved"),
    ("po_found", "po_not_found"),
    ("po_matches", "amount_mismatch"),
]


def invoice_decide(ctx: Context, state: dict) -> dict:
    reason = _fail_reason(state["checks"], INVOICE_FAILURES)
    if reason:
        return {"status": "flagged", "reason": reason}
    inv = state["extracted"]
    return {"status": "needs_approval", "action": {
        "type": "queue_payment",
        "payload": {"invoice_number": inv["invoice_number"], "vendor_name": inv["vendor_name"],
                    "amount": inv["total_amount"], "currency": inv["currency"], "po_number": inv["po_number"]},
        "summary": f"Pay {inv['currency']} {inv['total_amount']:,.2f} to {inv['vendor_name']} for {inv['invoice_number']}",
    }}


# ------------------------------------------------------------------ support workflow

def support_triage(ctx: Context, state: dict) -> dict:
    triage, retries = tools.triage_ticket(state["input_text"])
    return {"triage": triage.model_dump(), "llm_retries": state.get("llm_retries", 0) + retries}


def support_retrieve(ctx: Context, state: dict) -> dict:
    return {"retrieved": tools.search_knowledge_base(ctx.retriever, state["input_text"])}


def support_draft(ctx: Context, state: dict) -> dict:
    triage = TicketTriage(**state["triage"])
    relevant = [c for c in state["retrieved"] if c["score"] >= config.RETRIEVAL_MIN_SCORE]
    # Sensitive or out-of-scope messages go to a person; no draft needed
    if triage.category in {"complaint", "other"} or triage.mentions_legal_action or not relevant:
        return {}
    reply, retries = tools.draft_support_reply(state["input_text"], relevant)
    return {"draft": reply.model_dump(), "llm_retries": state.get("llm_retries", 0) + retries}


def support_decide(ctx: Context, state: dict) -> dict:
    triage = TicketTriage(**state["triage"])
    top_score = state["retrieved"][0]["score"] if state["retrieved"] else 0.0
    if triage.mentions_legal_action or triage.category == "complaint":
        return {"status": "escalated", "reason": "sensitive"}
    if triage.category == "refund" and (triage.refund_amount or 0) > config.REFUND_LIMIT_GBP:
        return {"status": "escalated", "reason": "refund_over_limit"}
    if triage.category == "other" or top_score < config.RETRIEVAL_MIN_SCORE or not state.get("draft"):
        return {"status": "escalated", "reason": "no_policy_match"}
    draft = state["draft"]
    if not draft["confident"] or not draft["sources"]:
        return {"status": "escalated", "reason": "low_confidence"}
    return {"status": "needs_approval", "action": {
        "type": "send_email",
        "payload": {"category": triage.category, "body": draft["reply"], "sources": draft["sources"]},
        "summary": f"Send {triage.category} reply citing {', '.join(draft['sources'])}",
    }}


# ------------------------------------------------------------------ supplier workflow

def supplier_extract(ctx: Context, state: dict) -> dict:
    details, retries = tools.extract_supplier_details(state["input_text"])
    return {"extracted": details.model_dump(), "llm_retries": state.get("llm_retries", 0) + retries}


def supplier_checks(ctx: Context, state: dict) -> dict:
    d = SupplierDetails(**state["extracted"])
    return {"checks": [
        tools.screen_sanctions(ctx.systems, d.company_name),
        tools.validate_company_number(d.company_number, d.registered_country),
        tools.check_bank_country(d),
        tools.check_vat_number(d),
    ]}


SUPPLIER_REJECTIONS = [("sanctions_clear", "sanctions_match"), ("company_number_valid", "invalid_company_number")]
SUPPLIER_FLAGS = [("bank_country_matches", "bank_country_mismatch"), ("vat_number_present", "missing_vat_number")]


def supplier_decide(ctx: Context, state: dict) -> dict:
    reject = _fail_reason(state["checks"], SUPPLIER_REJECTIONS)
    if reject:
        return {"status": "rejected", "reason": reject}
    flag = _fail_reason(state["checks"], SUPPLIER_FLAGS)
    if flag:
        return {"status": "flagged", "reason": flag}
    d = state["extracted"]
    return {"status": "needs_approval", "action": {
        "type": "create_vendor", "payload": d,
        "summary": f"Create vendor {d['company_name']} ({d['registered_country']})",
    }}


# ------------------------------------------------------------------ approval gate

def approval_gate(ctx: Context, state: dict) -> dict:
    action = state["action"]
    approval_id = ctx.approvals.create(state["run_id"], action["type"], action["payload"], action["summary"])
    return {"status": "awaiting_approval", "approval_id": approval_id}
