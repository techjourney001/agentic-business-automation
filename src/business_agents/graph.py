"""The workflow, as a LangGraph graph. No step can write to the database: a run only returns a result.

route -> invoice:  read -> check -> investigate (only if a check failed)
      -> supplier: read -> check
      -> support:  sort -> find policy -> draft -> check
      -> other:    a person looks at it
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from business_agents import investigation, prompts, reading, rules
from business_agents.llm import ModelError
from business_agents.policies import Retriever
from business_agents.reading import pence, pounds
from business_agents.schemas import Invoice, Reply, Route, Supplier, Triage
from business_agents.store import Store


class State(TypedDict, total=False):
    text: str
    sender: str | None
    task_type: str | None
    status: str                 # running, proposed, flagged, rejected, escalated, error
    reason: str | None
    fields: dict                # what the model read
    found_at: dict              # where each field stands in the text
    checks: list[dict]
    sections: list[dict]        # policy sections
    reply: dict
    investigation: dict
    searches: list[dict]        # what the agent looked up
    facts: dict[str, str]
    action: dict                # proposed: kind, summary, payload
    steps: list[dict]


class Workflow:
    """`ask` calls the model once and `investigate` runs the agent. Both check the spending limit and record the cost."""

    def __init__(self, store: Store, retriever: Retriever, ask: Callable[[str, str, type[BaseModel]], Any],
                 investigate: Callable):
        self.store, self.retriever, self.ask, self.run_agent = store, retriever, ask, investigate
        graph = StateGraph(State)
        steps = {"route": ("AI", self.route), "read_invoice": ("AI", self.read_invoice),
                 "check_invoice": ("Rules", self.check_invoice), "investigate": ("Agent", self.investigate),
                 "sort_message": ("AI", self.sort_message), "find_policy": ("Search", self.find_policy),
                 "draft_reply": ("AI", self.draft_reply), "read_supplier": ("AI", self.read_supplier),
                 "check_supplier": ("Rules", self.check_supplier)}
        for name, (actor, function) in steps.items():
            graph.add_node(name, _recorded(name, actor, function))
        starts = {"invoice": "read_invoice", "support": "sort_message", "supplier": "read_supplier"}
        graph.add_edge(START, "route")
        graph.add_conditional_edges("route", lambda s: starts[s["task_type"]] if s["status"] == "running" else END,
                                    [*starts.values(), END])
        for step, following in (("read_invoice", "check_invoice"), ("sort_message", "find_policy"),
                                ("find_policy", "draft_reply"), ("read_supplier", "check_supplier")):
            graph.add_conditional_edges(step, lambda s, n=following: n if s["status"] == "running" else END, [following, END])
        graph.add_conditional_edges("check_invoice", lambda s: "investigate" if s["status"] == "flagged" else END,
                                    ["investigate", END])
        for last in ("investigate", "draft_reply", "check_supplier"):
            graph.add_edge(last, END)
        self.graph = graph.compile()

    def run(self, text: str, sender: str | None, task_type: str | None) -> State:
        return self.graph.invoke({"text": text, "sender": sender, "task_type": task_type, "status": "running",
                                  "reason": None, "steps": []})

    def route(self, state: State) -> dict:
        kind = state.get("task_type") or self.ask(prompts.ROUTE, state["text"], Route).task_type
        if kind == "other":
            return {"task_type": None, "status": "escalated", "reason": "not_recognised"}
        return {"task_type": kind}

    # ---------- Invoices ----------

    def read_invoice(self, state: State) -> dict:
        invoice = self.ask(prompts.INVOICE, state["text"], Invoice)
        written = reading.dates(state["text"])
        if invoice.invoice_date and invoice.invoice_date not in written:
            year, month, day = (invoice.invoice_date.split("-") + ["", ""])[:3]
            if f"{year}-{day}-{month}" in written:         # the model read a British date the American way
                invoice.invoice_date = f"{year}-{day}-{month}"
        return {"fields": invoice.model_dump(), "found_at": rules.locate_invoice(invoice, state["text"])}

    def check_invoice(self, state: State) -> dict:
        invoice = Invoice(**state["fields"])
        with self.store.engine.connect() as db:
            checks = rules.check_invoice(db, invoice, state["text"])
            vendor = rules.find_vendor(db, invoice.vendor_name)
        result = {"checks": [c.as_dict() for c in checks]}
        if reason := rules.first_failure(checks):
            if reason == "bank_details_changed":
                other = reading.other_bank_details(vendor["sort_code"], vendor["account_number"], state["text"])
                result["found_at"] = state["found_at"] | {f"other_bank_details_{i}": span for i, span in enumerate(other)}
            return {**result, "status": "flagged", "reason": reason}
        total = pence(invoice.total_amount)
        return {**result, "status": "proposed", "action": {
            "kind": "payment", "summary": f"Pay {pounds(total)} to {vendor['name']} for {invoice.invoice_number}",
            "payload": {"vendor_id": vendor["vendor_id"], "vendor_name": vendor["name"],
                        "invoice_number": invoice.invoice_number, "po_number": invoice.po_number, "amount_pence": total,
                        # Always the account in our records, never the one on the document
                        "sort_code": vendor["sort_code"], "account_number": vendor["account_number"]}}}

    def investigate(self, state: State) -> dict:
        invoice, reason = Invoice(**state["fields"]), state["reason"]
        with self.store.engine.connect() as db:
            checks = rules.check_invoice(db, invoice, state["text"])
            vendor = rules.find_vendor(db, invoice.vendor_name)
        box = investigation.Toolbox(self.store, invoice, checks)
        note = None
        try:
            answer = self.run_agent(prompts.INVESTIGATE, _case(state["text"], reason, box.facts), box, reason)
            if wrong := investigation.problems(answer, reason, box.facts):
                note = f"The agent's answer failed the checks, so a template was used: {'; '.join(wrong)}"
        except ModelError as error:
            note = f"The agent gave no answer, so a template was used: {error}"
        if note:
            answer = investigation.template(reason, box)
        result = {"investigation": {**answer.model_dump(), "note": note}, "searches": box.calls, "facts": box.facts}
        if answer.email_body and vendor:
            result["action"] = {
                "kind": "email", "summary": f"Ask {vendor['name']} about invoice {invoice.invoice_number}",
                # The address in our records, not the sender of the document
                "payload": {"to": vendor["email"], "subject": answer.email_subject, "body": answer.email_body}}
        return result

    # ---------- Suppliers ----------

    def read_supplier(self, state: State) -> dict:
        supplier = self.ask(prompts.SUPPLIER, state["text"], Supplier)
        return {"fields": supplier.model_dump(), "found_at": rules.locate_supplier(supplier, state["text"])}

    def check_supplier(self, state: State) -> dict:
        supplier = Supplier(**state["fields"])
        with self.store.engine.connect() as db:
            checks = rules.check_supplier(db, supplier, state["text"])
        result = {"checks": [c.as_dict() for c in checks]}
        if reason := rules.first_failure(checks):
            return {**result, "status": "rejected" if reason in rules.REJECTED else "flagged", "reason": reason}
        return {**result, "status": "proposed", "action": {
            "kind": "supplier", "summary": f"Add supplier {supplier.company_name} ({supplier.country})",
            "payload": {**supplier.model_dump(), "email": state.get("sender")}}}

    # ---------- Customer messages ----------

    def sort_message(self, state: State) -> dict:
        return {"fields": self.ask(prompts.TRIAGE, state["text"], Triage).model_dump()}

    def find_policy(self, state: State) -> dict:
        sections = rules.relevant(self.retriever.search(state["text"]))
        reason = rules.escalation(Triage(**state["fields"]), state["text"], sections, state.get("sender"))
        return {"sections": sections} | ({"status": "escalated", "reason": reason} if reason else {})

    def draft_reply(self, state: State) -> dict:
        sections = state["sections"]
        policy = "\n\n".join(f"[{s['source']}]\n{s['text']}" for s in sections)
        request = f"<message>\n{state['text']}\n</message>\n\nPolicy sections:\n\n{policy}"
        reply = self.ask(prompts.REPLY, request, Reply)
        reply.sources = [s.strip("[] ") for s in reply.sources]
        wrong = rules.reply_problems(reply, state["text"], sections) if reply.answered else []
        if wrong:                                          # one correction, then a person answers
            reply = self.ask(prompts.REPLY, f"{request}\n\nYour last draft was rejected:\n{reply.reply}\n\nProblems: "
                             f"{'; '.join(wrong)}\nWrite it again without them.", Reply)
            reply.sources = [s.strip("[] ") for s in reply.sources]
        still = rules.reply_problems(reply, state["text"], sections) if reply.answered else []
        checks = [{"name": "Sources and figures", "passed": not still, "detail": "; ".join(still) or (
            f"Passed after one correction: {'; '.join(wrong)}" if wrong else "Every figure is in the message or the policy")}]
        result = {"reply": reply.model_dump(), "checks": checks}
        if not reply.answered or still:
            return {**result, "status": "escalated", "reason": "reply_failed_checks" if still else "no_policy_match"}
        return {**result, "status": "proposed", "action": {
            "kind": "email", "summary": f"Reply to {state['sender']} ({state['fields']['category'].replace('_', ' ')})",
            "payload": {"to": state["sender"], "subject": "Your message to us", "body": reply.reply}}}


def _case(text: str, reason: str, facts: dict[str, str]) -> str:
    known = "\n".join(f"{i}: {fact}" for i, fact in facts.items())
    return (f"Reason: {reason}\nAllowed next steps: {', '.join(investigation.ALLOWED[reason])}\n\nFacts:\n{known}\n\n"
            f"<document>\n{text}\n</document>")


def _recorded(name: str, actor: str, function: Callable[[State], dict]) -> Callable[[State], dict]:
    """Records every step and its time. A model error ends the run; any other error is a bug and is raised."""
    def node(state: State) -> dict:
        start = time.perf_counter()
        try:
            update = function(state)
        except ModelError as error:
            update = {"status": "error", "reason": str(error)}
        step = {"name": name, "actor": actor, "seconds": round(time.perf_counter() - start, 2)}
        return {**update, "steps": [*state["steps"], step]}
    return node
