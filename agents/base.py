"""Shared agent plumbing: the context every agent receives."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from schemas.models import AgentSpec, RunState, Task
from tools import registry as tools


@dataclass
class AgentContext:
    """What an agent may touch: its spec, the run state and its approved tools."""

    spec: AgentSpec
    state: RunState
    run_id: str
    approved_actions: set[str] = field(default_factory=set)
    used: list[str] = field(default_factory=list)

    def tool(self, name: str, action: str = "", **args: Any) -> dict[str, Any]:
        label = f"{name}.{action or 'run'}"
        if name not in self.spec.allowed_tools:
            raise tools.ToolPermissionError(
                f"agent '{self.spec.name}' may not use tool '{name}'"
            )
        result = tools.call(
            self.spec, self.run_id, name, action, args, self.approved_actions
        )
        self.used.append(label)
        return result

    def approved(self, action: str) -> bool:
        return action in self.approved_actions


AgentRunner = "callable"
