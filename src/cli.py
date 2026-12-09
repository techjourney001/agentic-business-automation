"""Command-line interface.

    python -m src.cli run data/inputs/invoices/01_INV-2026-0141.txt
    python -m src.cli approvals
    python -m src.cli approve <approval_id>
    python -m src.cli reject <approval_id>
    python -m src.cli audit <run_id>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src import config
from src.agents import make_context
from src.graph import build_graph, outcome, run_task


def main() -> None:
    parser = argparse.ArgumentParser(description="Agentic business automation")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="process a document or message")
    run.add_argument("file", type=Path)
    run.add_argument("--type", choices=["invoice", "support", "supplier"], default=None)
    sub.add_parser("approvals", help="list pending approvals")
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("approval_id")
        p.add_argument("--reviewer", default="cli-user")
    audit = sub.add_parser("audit", help="show the audit trail of a run")
    audit.add_argument("run_id")
    args = parser.parse_args()

    ctx = make_context()
    if args.command == "run":
        state = run_task(build_graph(ctx), ctx, args.file.read_text(encoding="utf-8"), args.type)
        print(f"Provider: {config.provider()}  Run: {state['run_id']}")
        print(f"Steps:    {' -> '.join(state['steps'])}")
        print(f"Outcome:  {outcome(state)}")
        if state.get("extracted"):
            print("Extracted:", json.dumps(state["extracted"], indent=2))
        for c in state.get("checks", []):
            print(f"  [{'PASS' if c['passed'] else 'FAIL'}] {c['check']}: {c['detail']}")
        if state.get("draft"):
            print("Draft reply:", state["draft"]["reply"], "\nSources:", state["draft"]["sources"])
        if state.get("approval_id"):
            print(f"Waiting for approval {state['approval_id']}: {state['action']['summary']}")
    elif args.command == "approvals":
        for a in ctx.approvals.list():
            print(f"{a['approval_id']}  {a['action_type']:<14} {a['summary']}")
    elif args.command in ("approve", "reject"):
        row = ctx.approvals.decide(args.approval_id, args.command == "approve", args.reviewer, ctx.systems, ctx.audit)
        print(f"{row['approval_id']} {row['status']}")
    elif args.command == "audit":
        for r in ctx.audit.read(args.run_id):
            print(r["ts"], r["event"], json.dumps(r["detail"])[:150])


if __name__ == "__main__":
    main()
