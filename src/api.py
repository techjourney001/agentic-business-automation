"""REST API.  Run:  uvicorn src.api:app --reload   then open http://localhost:8000/docs"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from src import config
from src.agents import Context, make_context
from src.graph import build_graph, outcome, run_task


class TaskIn(BaseModel):
    text: str
    task_type: Optional[Literal["invoice", "support", "supplier"]] = None


class Decision(BaseModel):
    reviewer: str = "api-user"


def create_app(ctx: Context | None = None) -> FastAPI:
    ctx = ctx or make_context()
    graph = build_graph(ctx)
    app = FastAPI(title="Agentic Business Automation", version="1.0")

    @app.get("/health")
    def health():
        return {"status": "ok", "provider": config.provider(), "model": config.model_name()}

    @app.post("/tasks")
    def create_task(task: TaskIn):
        state = run_task(graph, ctx, task.text, task.task_type)
        return {
            "run_id": state["run_id"], "outcome": outcome(state), "status": state["status"],
            "reason": state.get("reason"), "steps": state["steps"], "extracted": state.get("extracted"),
            "checks": state.get("checks"), "draft": state.get("draft"), "approval_id": state.get("approval_id"),
        }

    @app.get("/approvals")
    def list_approvals(status: Optional[str] = "pending"):
        return ctx.approvals.list(status)

    def _decide(approval_id: str, approve: bool, reviewer: str):
        try:
            return ctx.approvals.decide(approval_id, approve, reviewer, ctx.systems, ctx.audit)
        except KeyError as exc:
            raise HTTPException(404, str(exc))
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.post("/approvals/{approval_id}/approve")
    def approve(approval_id: str, decision: Decision):
        return _decide(approval_id, True, decision.reviewer)

    @app.post("/approvals/{approval_id}/reject")
    def reject(approval_id: str, decision: Decision):
        return _decide(approval_id, False, decision.reviewer)

    @app.get("/runs/{run_id}/audit")
    def audit(run_id: str):
        return ctx.audit.read(run_id)

    return app


app = create_app()
