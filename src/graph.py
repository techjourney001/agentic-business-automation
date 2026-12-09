"""LangGraph orchestration: routing, workflow steps, error handling and the approval gate.

            ┌─ invoice_extract ─ invoice_validate ─ invoice_decide ─┐
  route ────┼─ support_triage ─ support_retrieve ─ support_draft ─ support_decide ─┼─ approval_gate ─ END
            └─ supplier_extract ─ supplier_checks ─ supplier_decide ─┘           (or END if flagged,
                                                                                   rejected or escalated)
Any step that raises an error stops the run with status "error", and the error is audited.
"""
from __future__ import annotations

import uuid
from typing import Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from src import agents, config
from src.agents import Context


class AgentState(TypedDict, total=False):
    run_id: str
    input_text: str
    task_type: Optional[str]
    extracted: dict
    triage: dict
    retrieved: list
    draft: dict
    checks: list
    status: str            # running, needs_approval, awaiting_approval, flagged, rejected, escalated, error
    reason: Optional[str]
    action: dict
    approval_id: Optional[str]
    steps: list
    llm_retries: int


NODES = {
    "route": agents.route,
    "invoice_extract": agents.invoice_extract,
    "invoice_validate": agents.invoice_validate,
    "invoice_decide": agents.invoice_decide,
    "support_triage": agents.support_triage,
    "support_retrieve": agents.support_retrieve,
    "support_draft": agents.support_draft,
    "support_decide": agents.support_decide,
    "supplier_extract": agents.supplier_extract,
    "supplier_checks": agents.supplier_checks,
    "supplier_decide": agents.supplier_decide,
    "approval_gate": agents.approval_gate,
}


def _safe(ctx: Context, name: str, fn):
    """Wrap a node with audit logging and error handling."""
    def node(state: dict) -> dict:
        try:
            update = fn(ctx, state)
            ctx.audit.log(state["run_id"], name, {k: v for k, v in update.items() if k != "retrieved"}
                          | ({"retrieved": [c["source"] for c in update["retrieved"]]} if "retrieved" in update else {}))
        except Exception as exc:
            update = {"status": "error", "reason": f"{name}: {exc}"}
            ctx.audit.log(state["run_id"], f"{name}_error", {"error": str(exc)})
        return {**update, "steps": state.get("steps", []) + [name]}
    return node


def build_graph(ctx: Context):
    g = StateGraph(AgentState)
    for name, fn in NODES.items():
        g.add_node(name, _safe(ctx, name, fn))

    def ok_or_end(next_node: str):
        return lambda s: END if s.get("status") == "error" else next_node

    def chain(*names: str) -> None:
        for a, b in zip(names, names[1:]):
            g.add_conditional_edges(a, ok_or_end(b), {b: b, END: END})

    g.add_edge(START, "route")
    g.add_conditional_edges(
        "route",
        lambda s: END if s.get("status") == "error" else s["task_type"],
        {"invoice": "invoice_extract", "support": "support_triage", "supplier": "supplier_extract", END: END},
    )
    chain("invoice_extract", "invoice_validate", "invoice_decide")
    chain("support_triage", "support_retrieve", "support_draft", "support_decide")
    chain("supplier_extract", "supplier_checks", "supplier_decide")
    for decide in ("invoice_decide", "support_decide", "supplier_decide"):
        g.add_conditional_edges(decide,
                                lambda s: "approval_gate" if s.get("status") == "needs_approval" else END,
                                {"approval_gate": "approval_gate", END: END})
    g.add_edge("approval_gate", END)
    return g.compile()


def run_task(graph, ctx: Context, text: str, task_type: str | None = None) -> dict:
    run_id = uuid.uuid4().hex[:10]
    ctx.audit.log(run_id, "run_started", {"task_type": task_type, "provider": config.provider(),
                                          "model": config.model_name(), "chars": len(text)})
    initial: AgentState = {
        "run_id": run_id, "input_text": text, "task_type": task_type, "extracted": {}, "triage": {},
        "retrieved": [], "draft": {}, "checks": [], "status": "running", "reason": None, "action": {},
        "approval_id": None, "steps": [], "llm_retries": 0,
    }
    final = graph.invoke(initial)
    ctx.audit.log(run_id, "run_finished", {"status": final.get("status"), "reason": final.get("reason")})
    return final


def outcome(state: dict) -> str:
    """Short label used for evaluation, e.g. 'approval:queue_payment' or 'flagged:amount_mismatch'."""
    if state.get("status") == "awaiting_approval":
        return f"approval:{state['action']['type']}"
    return f"{state.get('status')}:{state.get('reason')}"
