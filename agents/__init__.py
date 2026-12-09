"""Agent implementations keyed by registry name."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agents import (
    communication_agent,
    data_agent,
    document_agent,
    extractor,
    planner_agent,
    researcher,
    recovery_agent,
    scheduler_agent,
    sysops,
    verifier_agent,
    writer,
)
from schemas.models import RunState, Task

Runner = Callable[[Task, RunState, Any], dict[str, Any]]

RUNNERS: dict[str, Runner] = {
    "extractor": extractor.run,
    "planner": planner_agent.run,
    "document": document_agent.run,
    "writer": writer.run,
    "scheduler": scheduler_agent.run,
    "data": data_agent.run,
    "communication": communication_agent.run,
    "verifier": verifier_agent.run,
    "recovery": recovery_agent.run,
    "researcher": researcher.run,
    "sysops": sysops.run,
}


def runner_for(name: str) -> Runner | None:
    return RUNNERS.get(name)
