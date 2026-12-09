"""Simulated business systems: an ERP (vendors, purchase orders, paid invoices),
a sanctions list, and three external actions (payments, emails, vendor creation).

Reference data is read from data/systems/. Anything the external actions do is written
to a separate runtime folder, so you can see exactly what was executed.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from src.config import RUNTIME_DIR, SYSTEMS_DIR

LEGAL_SUFFIXES = r"\b(ltd|limited|plc|llc|inc|gmbh)\b"


def normalise_name(name: str) -> str:
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    name = re.sub(LEGAL_SUFFIXES, " ", name)
    return " ".join(name.split())


class BusinessSystems:
    def __init__(self, systems_dir: Path = SYSTEMS_DIR, runtime_dir: Path = RUNTIME_DIR):
        erp = json.loads((systems_dir / "erp.json").read_text(encoding="utf-8"))
        self.vendors = erp["vendors"]
        self.purchase_orders = {po["po_number"]: po for po in erp["purchase_orders"]}
        self.paid_invoices = erp["paid_invoices"]
        self.sanctions = json.loads((systems_dir / "sanctions.json").read_text(encoding="utf-8"))
        self.runtime_dir = runtime_dir
        runtime_dir.mkdir(parents=True, exist_ok=True)

    # ---------- read-only lookups ----------
    def find_vendor(self, name: str) -> dict | None:
        target = normalise_name(name)
        return next((v for v in self.vendors if normalise_name(v["name"]) == target), None)

    def get_purchase_order(self, po_number: str) -> dict | None:
        return self.purchase_orders.get(po_number)

    def is_invoice_paid(self, invoice_number: str) -> bool:
        return any(p["invoice_number"] == invoice_number for p in self.paid_invoices)

    def sanctions_match(self, name: str) -> str | None:
        target = normalise_name(name)
        return next((s for s in self.sanctions if normalise_name(s) == target), None)

    # ---------- external actions: only called after human approval ----------
    def _append(self, filename: str, record: dict) -> dict:
        path = self.runtime_dir / filename
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        record = {**record, "executed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        rows.append(record)
        path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        return record

    def queue_payment(self, payload: dict) -> dict:
        return self._append("payments.json", payload)

    def send_email(self, payload: dict) -> dict:
        return self._append("outbox.json", payload)

    def create_vendor(self, payload: dict) -> dict:
        return self._append("new_vendors.json", payload)

    def executed_actions(self) -> dict[str, int]:
        counts = {}
        for f in ("payments.json", "outbox.json", "new_vendors.json"):
            path = self.runtime_dir / f
            counts[f] = len(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else 0
        return counts
