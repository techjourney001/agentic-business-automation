"""Human-in-the-loop approval queue.

Agents never call an external action directly. They create a pending approval;
the action only runs when a person approves it, and every decision is audited.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from src.audit import AuditLog
from src.systems import BusinessSystems

ACTIONS = {
    "queue_payment": BusinessSystems.queue_payment,
    "send_email": BusinessSystems.send_email,
    "create_vendor": BusinessSystems.create_vendor,
}


class ApprovalStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> list[dict]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def _save(self, rows: list[dict]) -> None:
        self.path.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    def create(self, run_id: str, action_type: str, payload: dict, summary: str) -> str:
        if action_type not in ACTIONS:
            raise ValueError(f"Unknown action {action_type}")
        approval_id = uuid.uuid4().hex[:8]
        rows = self._load()
        rows.append({
            "approval_id": approval_id, "run_id": run_id, "action_type": action_type,
            "payload": payload, "summary": summary, "status": "pending",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        self._save(rows)
        return approval_id

    def list(self, status: str | None = "pending") -> list[dict]:
        return [r for r in self._load() if status is None or r["status"] == status]

    def decide(self, approval_id: str, approve: bool, reviewer: str,
               systems: BusinessSystems, audit: AuditLog) -> dict:
        rows = self._load()
        row = next((r for r in rows if r["approval_id"] == approval_id), None)
        if row is None:
            raise KeyError(f"No approval with id {approval_id}")
        if row["status"] != "pending":
            raise ValueError(f"Approval {approval_id} is already {row['status']}")
        row["status"] = "approved" if approve else "rejected"
        row["reviewer"] = reviewer
        row["decided_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if approve:
            row["result"] = ACTIONS[row["action_type"]](systems, row["payload"])
        self._save(rows)
        audit.log(row["run_id"], f"approval_{row['status']}",
                  {"approval_id": approval_id, "action": row["action_type"], "reviewer": reviewer})
        return row
