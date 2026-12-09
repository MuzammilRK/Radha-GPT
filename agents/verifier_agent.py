"""Verifier agent entry point. The checks live in app.verifier."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext
from app import verifier
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    target = state.graph.task(task.input.get("verify_task", "")) or task
    evidence = verifier.verify_task(target, state, ctx.spec)
    return evidence.model_dump()
