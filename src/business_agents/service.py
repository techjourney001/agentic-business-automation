"""What people can do: submit a document, decide an approval, close a case. Every write happens here, in one transaction."""
from __future__ import annotations

import textwrap
import time
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import Connection, delete, func, insert, select, update

from business_agents import config, reading, rules
from business_agents.graph import State, Workflow
from business_agents.investigation import Toolbox
from business_agents.llm import ModelError, Usage, get_model
from business_agents.policies import Retriever, load_chunks
from business_agents.schemas import Investigation, Invoice, Supplier
from business_agents.store import Store, actions, add_audit, approvals, now, payments, runs, usage, vendors


class NotAllowed(Exception):
    """The person may not do this. The message says why."""


class NotFound(Exception):
    pass


class LimitReached(ModelError):
    """The next call could pass the daily limit. The run stops safely, like after any other model error."""


@dataclass(frozen=True)
class Person:
    name: str
    role: str       # preparer or approver


class Meter:
    """Stops a call that could pass the daily limit, and records what each call cost."""

    def __init__(self, store: Store, model: str, purpose: str):
        self.store, self.model, self.purpose, self.cost = store, model, purpose, 0.0

    def check(self, characters: int) -> None:
        # At least 2 characters for each token, and the longest answer: more than the call can cost
        most = Usage(self.model, characters // 2, config.MAX_OUTPUT_TOKENS).cost_usd
        if most and self.store.spent_today() + most > config.DAILY_LIMIT_USD:
            raise LimitReached(f"The daily limit of ${config.DAILY_LIMIT_USD:.2f} for the language model would be exceeded")

    def add(self, used: Usage) -> None:
        self.cost += used.cost_usd
        with self.store.write() as db:
            db.execute(insert(usage).values(at=now(), model=used.model, purpose=self.purpose, input_tokens=used.input_tokens,
                                            output_tokens=used.output_tokens, cost_usd=used.cost_usd))


def _title(state: State) -> str:
    fields = state.get("fields", {})
    if "invoice_number" in fields:
        return f"{fields['invoice_number']} · {fields['vendor_name']}"
    return fields.get("company_name") or textwrap.shorten(state["text"], 80, placeholder="…")


class Service:
    def __init__(self, store: Store, model=None):
        self.store, self.model = store, model or get_model(config.PROVIDER)
        self.retriever = Retriever(load_chunks())

    # ---------- Submit ----------

    def submit(self, person: Person, text: str, sender: str | None = None, task_type: str | None = None) -> int:
        """Run the workflow, then save the result and its proposal together. Returns the id of the run."""
        meter, start = Meter(self.store, self.model.model, task_type or "document"), time.perf_counter()

        def ask(system: str, user: str, schema: type[BaseModel]) -> BaseModel:
            meter.check(len(system) + len(user) + 3000)
            try:
                answer, used = self.model.generate(system, user, schema)
            except ModelError as error:
                if error.usage:
                    meter.add(error.usage)
                raise
            meter.add(used)
            return answer

        def investigate(system: str, user: str, box: Toolbox, reason: str) -> Investigation:
            return self.model.investigate(system, user, box, meter, reason)

        state = Workflow(self.store, self.retriever, ask, investigate).run(text, sender, task_type)
        with self.store.write() as db:
            return self._save(db, person, state, meter.cost, time.perf_counter() - start)

    def _save(self, db: Connection, person: Person, state: State, cost: float, seconds: float) -> int:
        action, status, reason = state.get("action"), state["status"], state.get("reason")
        if action and action["kind"] == "payment":
            # Another document may have been submitted while the model was working
            if late := rules.first_failure(rules.check_invoice(db, Invoice(**state["fields"]), state["text"])):
                action, status, reason = None, "flagged", late
        if action and action["kind"] == "supplier" and self._supplier_is_waiting(db, action["payload"]["company_name"]):
            action, status, reason = None, "flagged", "already_waiting"
        kept = ("fields", "found_at", "checks", "sections", "reply", "investigation", "searches", "facts", "steps")
        run_id = db.scalar(insert(runs).values(
            at=now(), submitted_by=person.name, sender=state.get("sender"), text=state["text"], task_type=state.get("task_type"),
            title=_title(state), status=status, reason=reason, result={k: state[k] for k in kept if k in state},
            model=self.model.model, cost_usd=cost, seconds=round(seconds, 2)).returning(runs.c.id))
        add_audit(db, person.name, "submitted", run_id, task_type=state.get("task_type"), status=status, reason=reason,
                  model=self.model.model)
        if action:
            self._propose(db, person, run_id, action)
        return run_id

    @staticmethod
    def _supplier_is_waiting(db: Connection, name: str) -> bool:
        waiting = db.scalars(select(approvals.c.payload).where(approvals.c.kind == "supplier", approvals.c.status != "rejected"))
        return any(reading.same_name(p["company_name"], name) for p in waiting)

    @staticmethod
    def _propose(db: Connection, person: Person, run_id: int, action: dict) -> None:
        payload = action["payload"]
        approval_id = db.scalar(insert(approvals).values(
            run_id=run_id, kind=action["kind"], summary=action["summary"], payload=payload, status="waiting",
            requested_by=person.name, at=now()).returning(approvals.c.id))
        if action["kind"] == "payment":
            db.execute(insert(payments).values(
                vendor_id=payload["vendor_id"], invoice_key=reading.key(payload["invoice_number"]),
                invoice_number=payload["invoice_number"], po_number=payload["po_number"],
                amount_pence=payload["amount_pence"], state="waiting", approval_id=approval_id))
        add_audit(db, person.name, "proposed", run_id, approval_id=approval_id, kind=action["kind"])

    # ---------- Decide ----------

    def decide(self, person: Person, approval_id: int, approve: bool, note: str | None = None) -> None:
        """Approve or reject. The decision, the action and the audit line are saved together, or not at all."""
        with self.store.write() as db:
            found = db.execute(select(approvals).where(approvals.c.id == approval_id)).mappings().first()
            if found is None:
                raise NotFound(f"There is no approval {approval_id}")
            if person.role != "approver":
                raise NotAllowed("Your role cannot decide. Ask an approver")
            if found["requested_by"] == person.name:
                raise NotAllowed("Another person must decide: you submitted this document")
            if found["status"] != "waiting":
                raise NotAllowed(f"This was already {found['status']} by {found['decided_by']}")
            if approve:
                self._carry_out(db, found)
            elif found["kind"] == "payment":
                db.execute(delete(payments).where(payments.c.approval_id == approval_id))
            db.execute(update(approvals).where(approvals.c.id == approval_id).values(
                status="approved" if approve else "rejected", decided_by=person.name, decided_at=now(), note=note))
            add_audit(db, person.name, "approved" if approve else "rejected", found["run_id"], approval_id=approval_id,
                      kind=found["kind"])

    @staticmethod
    def _carry_out(db: Connection, approval: dict) -> None:
        payload = approval["payload"]
        if approval["kind"] == "payment":
            run = db.execute(select(runs).where(runs.c.id == approval["run_id"])).mappings().one()
            checks = rules.check_invoice(db, Invoice(**run["result"]["fields"]), run["text"], approval["id"])
            vendor = rules.find_vendor(db, payload["vendor_name"])
            same = vendor and all(vendor[k] == payload[k] for k in ("vendor_id", "sort_code", "account_number"))
            if not same or not all(c.passed for c in checks):
                raise NotAllowed("Our records changed after this was proposed. Reject it and submit the invoice again")
            db.execute(update(payments).where(payments.c.approval_id == approval["id"]).values(state="paid"))
        elif approval["kind"] == "supplier":
            run = db.execute(select(runs).where(runs.c.id == approval["run_id"])).mappings().one()
            if rules.first_failure(rules.check_supplier(db, Supplier(**run["result"]["fields"]), run["text"])):
                raise NotAllowed("Our records changed after this was proposed. Reject it and submit the request again")
        db.execute(insert(actions).values(approval_id=approval["id"], kind=approval["kind"], payload=payload, at=now()))

    def close(self, person: Person, run_id: int, note: str) -> None:
        """A person has dealt with a flagged or escalated case outside the application."""
        with self.store.write() as db:
            done = db.execute(update(runs).where(
                runs.c.id == run_id, runs.c.closed_at.is_(None), runs.c.status.in_(("flagged", "escalated", "error"))).values(
                closed_by=person.name, closed_at=now(), note=note))
            if not done.rowcount:
                raise NotAllowed("Only an open case that needs a person can be closed")
            add_audit(db, person.name, "closed", run_id)

    # ---------- Read ----------

    def overview(self) -> list[dict]:
        """All runs, the newest first, with the state of their approval and without the document."""
        return self.store.rows(
            select(*[c for c in runs.c if c.name not in ("text", "result")], approvals.c.id.label("approval_id"),
                   approvals.c.kind, approvals.c.summary, approvals.c.status.label("approval"))
            .outerjoin(approvals).order_by(runs.c.id.desc()).limit(200))

    def run(self, run_id: int) -> dict:
        found = self.store.rows(select(runs).where(runs.c.id == run_id))
        if not found:
            raise NotFound(f"There is no run {run_id}")
        waiting = self.store.rows(select(approvals).where(approvals.c.run_id == run_id))
        return {**found[0], "approval": waiting[0] if waiting else None}

    def numbers(self) -> dict:
        with self.store.engine.connect() as db:
            suppliers = db.scalar(select(func.count()).select_from(vendors))
        return {"spent_today_usd": round(self.store.spent_today(), 4), "daily_limit_usd": config.DAILY_LIMIT_USD,
                "suppliers": suppliers, "model": self.model.model}
