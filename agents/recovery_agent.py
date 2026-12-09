"""Recovery agent: classify a failure and choose the re-run set."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext
from app import recovery
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    failed_id = task.input.get("failed_task", "")
    failed = state.graph.task(failed_id)
    kind = recovery.classify(failed) if failed else "unknown"
    rerun = sorted({failed_id} | state.graph.dependents_of(failed_id)) if failed else []
    untouched = [t.id for t in state.graph.tasks if t.id not in rerun]
    return {
        "failed_task": failed_id,
        "kind": kind,
        "rerun": rerun,
        "skipped": untouched,
        "advice": recovery.advice(kind),
    }
