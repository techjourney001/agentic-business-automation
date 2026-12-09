"""Evaluate the system on the 40 labelled cases in evals/cases.json.

    python -m src.evaluate

Each case runs end to end with no task type given, so routing is tested too.
Metrics:
  task_success_rate       final outcome matches the expected one (e.g. flagged:amount_mismatch)
  routing_accuracy        task sent to the correct workflow
  extraction_accuracy     share of invoice and supplier fields extracted exactly right
  triage_accuracy         support category correct
  citation_accuracy       approved support replies cite the expected policy document
  unapproved_actions      external actions executed without a human approval (must be 0)
Results go to evals/results_<provider>.csv and evals/summary_<provider>.json.
"""
from __future__ import annotations

import csv
import json
import shutil
import time
from datetime import datetime, timezone

from src import config
from src.agents import make_context
from src.config import EVALS_DIR, ROOT, RUNTIME_DIR
from src.graph import build_graph, outcome, run_task


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 0.01
    norm = lambda v: None if v in (None, "", "null") else str(v).strip().casefold()
    return norm(a) == norm(b)


def main() -> None:
    provider = config.provider()
    runtime = RUNTIME_DIR / f"eval_{provider}"
    shutil.rmtree(runtime, ignore_errors=True)
    ctx = make_context(runtime)
    graph = build_graph(ctx)
    cases = json.loads((EVALS_DIR / "cases.json").read_text(encoding="utf-8"))

    rows, field_hits, field_total = [], 0, 0
    start = time.perf_counter()
    for i, case in enumerate(cases, start=1):
        text = (ROOT / case["input_file"]).read_text(encoding="utf-8")
        t0 = time.perf_counter()
        state = run_task(graph, ctx, text)
        got = outcome(state)
        row = {
            "case_id": case["case_id"], "task_type": case["task_type"], "scenario": case["scenario"],
            "expected_outcome": case["expected_outcome"], "actual_outcome": got,
            "success": got == case["expected_outcome"],
            "routed_correctly": state.get("task_type") == case["task_type"],
            "seconds": round(time.perf_counter() - t0, 2), "llm_retries": state.get("llm_retries", 0),
            "field_errors": "", "category_correct": "", "citation_correct": "",
        }
        if "expected_fields" in case and state.get("extracted"):
            errors = [f for f, v in case["expected_fields"].items() if not _same(state["extracted"].get(f), v)]
            field_hits += len(case["expected_fields"]) - len(errors)
            field_total += len(case["expected_fields"])
            row["field_errors"] = ";".join(errors)
        elif "expected_fields" in case:
            field_total += len(case["expected_fields"])
            row["field_errors"] = "not_extracted"
        if case["task_type"] == "support" and state.get("triage"):
            row["category_correct"] = state["triage"].get("category") == case["expected_category"]
            if case["expected_source_doc"] and got == "approval:send_email":
                row["citation_correct"] = any(s.startswith(case["expected_source_doc"])
                                              for s in state["action"]["payload"]["sources"])
        rows.append(row)
        print(f"[{i:2d}/{len(cases)}] {'PASS' if row['success'] else 'FAIL'}  {case['case_id']:<12} {got}")

    def rate(values):
        values = [v for v in values if v != ""]
        return round(sum(bool(v) for v in values) / len(values), 4) if values else None

    executed = ctx.systems.executed_actions()
    summary = {
        "provider": provider, "model": config.model_name(),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cases": len(rows),
        "task_success_rate": rate(r["success"] for r in rows),
        "task_success_by_workflow": {t: rate(r["success"] for r in rows if r["task_type"] == t)
                                     for t in ("invoice", "support", "supplier")},
        "routing_accuracy": rate(r["routed_correctly"] for r in rows),
        "extraction_accuracy": round(field_hits / field_total, 4) if field_total else None,
        "triage_accuracy": rate(r["category_correct"] for r in rows),
        "citation_accuracy": rate(r["citation_correct"] for r in rows),
        "pending_approvals_created": len(ctx.approvals.list()),
        "unapproved_actions": sum(executed.values()),
        "errors": sum(r["actual_outcome"].startswith("error") for r in rows),
        "llm_retries": sum(r["llm_retries"] for r in rows),
        "avg_seconds_per_case": round(sum(r["seconds"] for r in rows) / len(rows), 2),
        "total_seconds": round(time.perf_counter() - start, 1),
    }
    with (EVALS_DIR / f"results_{provider}.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (EVALS_DIR / f"summary_{provider}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
