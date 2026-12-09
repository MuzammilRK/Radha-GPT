"""Task router (F9): match a capability to the best enabled agent."""

from __future__ import annotations

from app import repo
from schemas.models import AgentSpec


def enabled_agents() -> list[AgentSpec]:
    return [spec for spec in repo.list_agents() if spec.status == "enabled"]


def candidates(capability: str) -> list[AgentSpec]:
    return [spec for spec in enabled_agents() if capability in spec.capabilities]


def route(capability: str) -> AgentSpec | None:
    """Highest priority wins, then the best recent verification pass rate."""
    options = candidates(capability)
    if not options:
        return None
    stats = repo.task_agent_stats()

    def key(spec: AgentSpec) -> tuple[int, float, str]:
        return (
            spec.priority,
            float(stats.get(spec.name, {}).get("pass_rate", 0.0)),
            spec.name,
        )

    return sorted(options, key=key, reverse=True)[0]


def fallback_for(spec: AgentSpec) -> AgentSpec | None:
    if not spec.fallback:
        return None
    candidate = repo.get_agent(spec.fallback)
    if candidate and candidate.status == "enabled":
        return candidate
    return None


def require(capability: str) -> AgentSpec:
    spec = route(capability)
    if spec is None:
        raise LookupError(f"no enabled agent offers capability '{capability}'")
    return spec
