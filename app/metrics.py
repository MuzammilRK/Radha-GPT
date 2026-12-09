"""Evaluation metrics (F23) computed from stored runs."""

from __future__ import annotations

from app import repo
from schemas.models import Metrics


def compute() -> Metrics:
    return repo.compute_metrics()


def summary() -> dict:
    metrics = compute()
    return {
        "runs_attempted": metrics.runs_attempted,
        "runs_completed": metrics.runs_completed,
        "task_success_rate": round(metrics.task_success_rate, 3),
        "verification_rate": round(metrics.verification_rate, 3),
        "verification_accuracy": round(
            (metrics.manual_matches / metrics.manual_checks) if metrics.manual_checks else 1.0,
            3,
        ),
        "recovery_rate": round(metrics.recovery_rate, 3),
        "reexecution_saving": round(metrics.reexecution_saving, 3),
        "permission_compliance": round(metrics.permission_compliance, 3),
        "tasks_total": metrics.tasks_total,
        "tasks_passed": metrics.tasks_passed,
    }


def runs_table(limit: int = 30) -> list[dict]:
    rows = []
    for run in repo.list_runs(limit):
        evidence = repo.list_evidence(run["id"])
        tasks = repo.list_tasks(run["id"])
        rows.append(
            {
                "run_id": run["id"],
                "goal": run["goal"][:80],
                "status": run["status"],
                "tasks": len(tasks),
                "passed": sum(1 for task in tasks if task.status == "passed"),
                "verdicts": len(evidence),
                "created_at": run["created_at"],
            }
        )
    return rows
