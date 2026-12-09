"""Failure detection and selective recovery (F17, F18)."""

from __future__ import annotations

from schemas.models import FailureKind, Task, TaskGraph

ADVICE = {
    "tool_error": "A tool or connector failed. Check the connector settings, then retry.",
    "wrong_output": "The result did not match the source. The task and anything using it will be re-run.",
    "missing_input": "Required input was missing. Attach the file or add the detail, then retry.",
    "timeout": "The agent ran out of time. Retry, or raise its timeout in the agent manager.",
    "unknown": "The failure could not be classified. Retry once, then review the run.",
}


def classify(task: Task | None) -> FailureKind:
    if task is None:
        return "unknown"
    if task.failure_kind:
        return task.failure_kind
    error = (task.error or "").lower()
    if "timed out" in error or "timeout" in error:
        return "timeout"
    if "permission" in error or "tool" in error or "connector" in error:
        return "tool_error"
    if "missing" in error or "empty" in error or "no input" in error:
        return "missing_input"
    if "verif" in error or "wrong" in error or "did not match" in error:
        return "wrong_output"
    return "unknown"


def advice(kind: FailureKind) -> str:
    return ADVICE.get(kind, ADVICE["unknown"])


def rerun_set(graph: TaskGraph, failed_ids: list[str]) -> set[str]:
    """The failed tasks plus everything that depends on them, nothing else."""
    selected: set[str] = set()
    for task_id in failed_ids:
        selected.add(task_id)
        selected |= graph.dependents_of(task_id)
    return selected
