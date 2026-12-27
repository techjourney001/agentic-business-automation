"""REST API, and the web page if it was built. The documentation is at /docs."""
from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from business_agents import config
from business_agents.service import NotAllowed, NotFound, Person, Service
from business_agents.store import Store, actions, audit

ROLES = ("preparer", "approver")


def read_keys(text: str) -> dict[str, Person]:
    """name:role:key, separated by commas."""
    people = {}
    for entry in filter(None, (e.strip() for e in text.split(","))):
        parts = [p.strip() for p in entry.split(":", 2)]
        if len(parts) != 3 or parts[1] not in ROLES or not all(parts):
            raise ValueError("API_KEYS must have the form name:role:key, with the role preparer or approver")
        people[parts[2]] = Person(parts[0], parts[1])
    if len({p.name for p in people.values()}) != len(people):
        raise ValueError("API_KEYS has the same name twice: names decide who may approve")
    return people


@asynccontextmanager
async def start(app: FastAPI):
    if not hasattr(app.state, "service"):
        app.state.service = Service(Store(config.DATABASE_URL, config.DATA))
    app.state.people = read_keys(config.API_KEYS)
    yield


app = FastAPI(title="Agentic business automation", version="2.0.0", lifespan=start)


def service(request: Request) -> Service:
    return request.app.state.service


def person(request: Request, authorization: Annotated[str, Header()] = "",
           x_demo_person: Annotated[str, Header()] = "") -> Person:
    given = authorization.removeprefix("Bearer ").encode()
    for key, found in request.app.state.people.items():
        if secrets.compare_digest(key.encode(), given):
            return found
    if config.DEMO_SIGN_IN and not authorization and x_demo_person in config.DEMO_PEOPLE:
        return Person(x_demo_person, config.DEMO_PEOPLE[x_demo_person])
    raise HTTPException(401, "A valid key is needed")


Work = Annotated[Service, Depends(service)]
Who = Annotated[Person, Depends(person)]


@app.exception_handler(NotAllowed)
def not_allowed(_, error: NotAllowed) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 409)


@app.exception_handler(NotFound)
def not_found(_, error: NotFound) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 404)


class Document(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_DOCUMENT_CHARACTERS)
    sender: str | None = Field(None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$", description="Address it came from")
    task_type: Literal["invoice", "support", "supplier"] | None = Field(None, description="Leave out to let the model decide")


class Note(BaseModel):
    note: str | None = Field(None, max_length=1000)


class Closing(BaseModel):
    note: str = Field(min_length=1, max_length=1000, description="How the case was solved")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/sign-in")
def sign_in_options() -> dict:
    return {"demo_people": config.DEMO_PEOPLE if config.DEMO_SIGN_IN else {}}


@app.get("/api/me")
def me(who: Who, work: Work) -> dict:
    return {"name": who.name, "role": who.role, **work.numbers()}


@app.get("/api/samples")
def samples(_: Who) -> list[dict]:
    """The sample documents, for the demo."""
    path = config.ROOT / "evals" / "cases.json"
    cases = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return [{"id": c["id"], "type": c["type"], "scenario": c["scenario"], "sender": c["sender"],
             "text": (config.DATA / c["file"]).read_text(encoding="utf-8")} for c in cases]


@app.post("/api/runs", status_code=201)
def submit(document: Document, who: Who, work: Work) -> dict:
    return work.run(work.submit(who, document.text, document.sender, document.task_type))


@app.get("/api/runs")
def list_runs(_: Who, work: Work) -> list[dict]:
    return work.overview()


@app.get("/api/runs/{run_id}")
def one_run(run_id: int, _: Who, work: Work) -> dict:
    return work.run(run_id)


@app.post("/api/runs/{run_id}/close")
def close(run_id: int, closing: Closing, who: Who, work: Work) -> dict:
    work.close(who, run_id, closing.note)
    return work.run(run_id)


@app.post("/api/approvals/{approval_id}/{decision}")
def decide(approval_id: int, decision: Literal["approve", "reject"], note: Note, who: Who, work: Work) -> dict:
    work.decide(who, approval_id, decision == "approve", note.note)
    return {"approval_id": approval_id, "status": "approved" if decision == "approve" else "rejected"}


@app.get("/api/actions")
def list_actions(_: Who, work: Work) -> list[dict]:
    """Approved actions for the connectors. The approval id is the key that stops a second delivery."""
    return work.store.rows(select(actions).order_by(actions.c.approval_id.desc()).limit(200))


@app.get("/api/audit")
def audit_log(_: Who, work: Work) -> dict:
    return {"intact": work.store.audit_is_intact(),
            "lines": work.store.rows(select(audit).order_by(audit.c.id.desc()).limit(200))}


if config.WEB.is_dir():
    app.mount("/assets", StaticFiles(directory=config.WEB / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(config.WEB / "index.html", headers={
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"})
