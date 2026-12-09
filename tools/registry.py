"""Tool and connector layer with an allowlist and approval gate.

Functional requirement F12: an agent may call only the tools named in its
AgentSpec. Sensitive actions are never executed here directly; they raise
``ApprovalRequired`` so the coordinator can ask the user first (F13).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from schemas.models import AgentSpec, RunState


class ToolPermissionError(PermissionError):
    """The agent tried to use a tool that is not in its allowlist."""


class ApprovalRequired(Exception):
    """A sensitive action needs the user's approval before it can run."""

    def __init__(self, agent: str, tool: str, action: str, args: dict[str, Any], summary: str):
        super().__init__(summary)
        self.agent = agent
        self.tool = tool
        self.action = action
        # ``BaseException.args`` is reserved and coerced to a tuple, so the
        # tool arguments live under their own name.
        self.tool_args = args
        self.summary = summary

    @property
    def payload(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "action": self.action,
            "args": self.tool_args,
            "summary": self.summary,
        }


@dataclass
class ToolDef:
    name: str
    description: str
    handler: Callable[[dict[str, Any], str, str], dict[str, Any]]
    actions: tuple[str, ...] = ("run",)
    sensitive_actions: set[str] = field(default_factory=set)


_TOOLS: dict[str, ToolDef] = {}


def register(tool: ToolDef) -> None:
    _TOOLS[tool.name] = tool


def get_tool(name: str) -> ToolDef | None:
    return _TOOLS.get(name)


def all_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "actions": list(tool.actions),
            "sensitive_actions": sorted(tool.sensitive_actions),
        }
        for tool in sorted(_TOOLS.values(), key=lambda t: t.name)
    ]


def call(
    spec: AgentSpec,
    run_id: str,
    tool_name: str,
    action: str,
    args: dict[str, Any],
    approved_actions: set[str],
) -> dict[str, Any]:
    """Execute a tool for an agent, enforcing its allowlist and approval gate."""
    if tool_name not in spec.allowed_tools:
        raise ToolPermissionError(
            f"agent '{spec.name}' may not use tool '{tool_name}' "
            f"(allowed: {', '.join(spec.allowed_tools) or 'none'})"
        )
    tool = _TOOLS.get(tool_name)
    if tool is None:
        raise ToolPermissionError(f"unknown tool '{tool_name}'")

    action = action or (tool.actions[0] if tool.actions else "run")
    if action not in tool.actions:
        raise ToolPermissionError(f"tool '{tool_name}' has no action '{action}'")

    sensitive = tool.sensitive_actions or set(spec.sensitive_actions)
    if action in spec.sensitive_actions or action in sensitive:
        if action not in approved_actions:
            raise ApprovalRequired(
                agent=spec.name,
                tool=tool_name,
                action=action,
                args=args,
                summary=f"{spec.name} wants to {tool_name}.{action}",
            )

    return tool.handler(args, run_id, action)


def _state_for(run_id: str) -> RunState:
    # Lazy import keeps the tool layer free of coordinator imports.
    from app.coordinator import load_state

    return load_state(run_id)
