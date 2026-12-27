"""The database: business records, runs, approvals, actions, costs and the audit log. SQLite or PostgreSQL."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    JSON,
    Column,
    Connection,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    insert,
    inspect,
    select,
    text,
)

meta = MetaData()
# ---------- Records of the business systems (simulated) ----------
vendors = Table("vendors", meta, Column("vendor_id", String, primary_key=True), Column("name", String, nullable=False),
                Column("country", String, nullable=False), Column("email", String, nullable=False),
                Column("sort_code", String, nullable=False), Column("account_number", String, nullable=False))
orders = Table("purchase_orders", meta, Column("po_number", String, primary_key=True),
               Column("vendor_id", ForeignKey("vendors.vendor_id"), nullable=False),
               Column("description", String, nullable=False), Column("amount_pence", Integer, nullable=False),
               Column("currency", String, nullable=False))
sanctions = Table("sanctions", meta, Column("name", String, primary_key=True))
# A row is written when a payment is proposed, and removed if it is rejected.
# The unique constraint is what makes a second payment of the same invoice impossible.
payments = Table("payments", meta, Column("id", Integer, primary_key=True),
                 Column("vendor_id", ForeignKey("vendors.vendor_id"), nullable=False),
                 Column("invoice_key", String, nullable=False), Column("invoice_number", String, nullable=False),
                 Column("po_number", String), Column("amount_pence", Integer, nullable=False),
                 Column("state", String, nullable=False), Column("approval_id", Integer),
                 UniqueConstraint("vendor_id", "invoice_key"))
# ---------- What the application adds ----------
runs = Table("runs", meta, Column("id", Integer, primary_key=True), Column("at", String, nullable=False),
             Column("submitted_by", String, nullable=False), Column("sender", String), Column("text", Text, nullable=False),
             Column("task_type", String), Column("title", String, nullable=False),
             Column("status", String, nullable=False), Column("reason", String),
             Column("result", JSON, nullable=False), Column("model", String, nullable=False),
             Column("cost_usd", Float, nullable=False), Column("seconds", Float, nullable=False),
             Column("closed_by", String), Column("closed_at", String), Column("note", Text))
approvals = Table("approvals", meta, Column("id", Integer, primary_key=True),
                  Column("run_id", ForeignKey("runs.id"), nullable=False), Column("kind", String, nullable=False),
                  Column("summary", String, nullable=False), Column("payload", JSON, nullable=False),
                  Column("status", String, nullable=False), Column("requested_by", String, nullable=False),
                  Column("at", String, nullable=False), Column("decided_by", String), Column("decided_at", String),
                  Column("note", Text))
# Written in the same transaction as the approval. A connector sends each row once, with the approval id as its key.
actions = Table("actions", meta, Column("approval_id", ForeignKey("approvals.id"), primary_key=True),
                Column("kind", String, nullable=False), Column("payload", JSON, nullable=False),
                Column("at", String, nullable=False))
usage = Table("usage", meta, Column("id", Integer, primary_key=True), Column("at", String, nullable=False),
              Column("model", String, nullable=False), Column("purpose", String, nullable=False),
              Column("input_tokens", Integer, nullable=False), Column("output_tokens", Integer, nullable=False),
              Column("cost_usd", Float, nullable=False))
audit = Table("audit", meta, Column("id", Integer, primary_key=True), Column("at", String, nullable=False),
              Column("person", String, nullable=False), Column("event", String, nullable=False), Column("run_id", Integer),
              Column("detail", Text, nullable=False), Column("previous_hash", String, nullable=False),
              Column("hash", String, nullable=False))

READ_ONLY_AUDIT = {
    "sqlite": [f"CREATE TRIGGER audit_no_{action} BEFORE {action} ON audit "
               "BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END" for action in ("update", "delete")],
    "postgresql": ["CREATE FUNCTION audit_read_only() RETURNS trigger LANGUAGE plpgsql AS "
                   "$$ BEGIN RAISE EXCEPTION 'the audit log cannot be changed'; END $$",
                   "CREATE TRIGGER audit_read_only BEFORE UPDATE OR DELETE ON audit "
                   "FOR EACH ROW EXECUTE FUNCTION audit_read_only()"]}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, url: str, data: Path):
        self.engine = create_engine(url)
        if self.engine.dialect.name == "sqlite":
            if self.engine.url.database:
                Path(self.engine.url.database).parent.mkdir(parents=True, exist_ok=True)
            event.listen(self.engine, "connect", _sqlite_connect)
            event.listen(self.engine, "begin", _sqlite_begin)
        with self.write() as db:
            if not inspect(db).has_table("audit"):
                meta.create_all(db)
                for statement in READ_ONLY_AUDIT[self.engine.dialect.name]:
                    db.execute(text(statement))
                records = json.loads((data / "systems.json").read_text(encoding="utf-8"))
                for table in (vendors, orders, payments, sanctions):
                    db.execute(insert(table), records[table.name])

    @contextmanager
    def write(self) -> Iterator[Connection]:
        """One writer at a time. Two people who approve in the same second therefore cannot both succeed."""
        with self.engine.connect().execution_options(one_writer=True) as db, db.begin():
            if db.dialect.name == "postgresql":
                db.execute(text("SELECT pg_advisory_xact_lock(7203)"))
            yield db

    def rows(self, query) -> list[dict]:
        with self.engine.connect() as db:
            return [dict(r) for r in db.execute(query).mappings()]

    def spent_today(self) -> float:
        with self.engine.connect() as db:
            return db.scalar(select(func.coalesce(func.sum(usage.c.cost_usd), 0.0)).where(usage.c.at.startswith(now()[:10])))

    def audit_is_intact(self) -> bool:
        previous = ""
        for r in self.rows(select(audit).order_by(audit.c.id)):
            if r["previous_hash"] != previous or r["hash"] != _hash(r):
                return False
            previous = r["hash"]
        return True


def add_audit(db: Connection, person: str, what: str, run_id: int | None = None, **detail) -> None:
    """Add a line, inside a write transaction. It holds no text of a document or message."""
    last = db.scalar(select(audit.c.hash).order_by(audit.c.id.desc()).limit(1))
    line = {"at": now(), "person": person, "event": what, "run_id": run_id,
            "detail": json.dumps(detail, ensure_ascii=False, sort_keys=True), "previous_hash": last or ""}
    db.execute(insert(audit).values(**line, hash=_hash(line)))


def _hash(line: dict) -> str:
    parts = [line[k] for k in ("at", "person", "event", "run_id", "detail", "previous_hash")]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _sqlite_connect(connection, _) -> None:
    connection.isolation_level = None       # SQLAlchemy sends BEGIN itself, see below
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")


def _sqlite_begin(db: Connection) -> None:
    db.exec_driver_sql("BEGIN IMMEDIATE" if db.get_execution_options().get("one_writer") else "BEGIN")
