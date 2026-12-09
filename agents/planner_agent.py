"""Planner agent: turns the goal into a task graph over registry capabilities."""

from __future__ import annotations

from typing import Any

from agents import registry
from agents.base import AgentContext
from app import planner as planner_module
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    available = registry.capabilities()
    graph = planner_module.build_plan(
        state.goal,
        state.extracted,
        available,
        preferences=task.input.get("preferences", {}),
    )
    return graph.model_dump()
