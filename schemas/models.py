"""Typed schemas shared by every RADHA GPT module.

Everything that crosses a module boundary (API, database, agents, verifier)
is one of these models. LLM output is parsed into them, so malformed agent
output fails loudly instead of leaking into the run state.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

TaskStatus = Literal[
    "pending",
    "ready",
    "running",
    "awaiting_approval",
    "passed",
    "failed",
    "needs_review",
    "skipped",
    "cancelled",
]
RunStatus = Literal[
    "draft",
    "planning",
    "awaiting_plan_approval",
    "running",
    "awaiting_approval",
    "verifying",
    "recovering",
    "completed",
    "failed",
    "cancelled",
    "blocked",
]
Verdict = Literal["passed", "failed", "needs_review"]
FailureKind = Literal["tool_error", "wrong_output", "missing_input", "timeout", "unknown"]
AgentStatus = Literal["draft", "testing", "enabled", "disabled", "retired"]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class OutputField(BaseModel):
    """One field extracted from the user's goal or files."""

    name: str
    value: Any = None
    confidence: float = 1.0
    source: str = ""  # where it came from: "goal", filename, "user"
    uncertain: bool = False


class ExtractedData(BaseModel):
    """Structured data extracted from the goal and any uploaded files."""

    fields: list[OutputField] = Field(default_factory=list)
    passages: list[str] = Field(default_factory=list)  # verbatim source snippets
    unclear: list[str] = Field(default_factory=list)  # reasons a clarification is needed
    summary: str = ""

    def value(self, name: str, default: Any = None) -> Any:
        for field in self.fields:
            if field.name == name:
                return field.value
        return default

    def uncertain_fields(self) -> list[OutputField]:
        return [f for f in self.fields if f.uncertain or f.confidence < 0.6]

    def as_dict(self) -> dict[str, Any]:
        return {f.name: f.value for f in self.fields}


class Task(BaseModel):
    """One unit of work in a run's task graph."""

    id: str
    description: str
    capability: str
    depends_on: list[str] = Field(default_factory=list)
    success_criterion: str = ""
    agent: str | None = None
    agent_version: str | None = None
    status: TaskStatus = "pending"
    attempts: int = 0
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] | None = None
    error: str | None = None
    failure_kind: FailureKind | None = None
    tools_used: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id_clean(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("task id must not be empty")
        return value.strip()


class TaskGraph(BaseModel):
    """A plan: a set of tasks connected by dependencies."""

    goal: str
    tasks: list[Task] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="after")
    def _validate_graph(self) -> "TaskGraph":
        ids = [t.id for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("task ids must be unique")
        known = set(ids)
        for task in self.tasks:
            for dep in task.depends_on:
                if dep not in known:
                    raise ValueError(f"task {task.id} depends on unknown task {dep}")
                if dep == task.id:
                    raise ValueError(f"task {task.id} depends on itself")
        if self._has_cycle():
            raise ValueError("task graph contains a cycle")
        return self

    def _has_cycle(self) -> bool:
        deps = {t.id: list(t.depends_on) for t in self.tasks}
        state: dict[str, int] = {}

        def visit(node: str) -> bool:
            if state.get(node) == 1:
                return True
            if state.get(node) == 2:
                return False
            state[node] = 1
            for parent in deps.get(node, []):
                if visit(parent):
                    return True
            state[node] = 2
            return False

        return any(visit(node) for node in deps)

    def task(self, task_id: str) -> Task | None:
        for task in self.tasks:
            if task.id == task_id:
                return task
        return None

    def dependents_of(self, task_id: str) -> set[str]:
        """All tasks that transitively depend on ``task_id``."""
        found: set[str] = set()
        frontier = [task_id]
        while frontier:
            current = frontier.pop()
            for task in self.tasks:
                if current in task.depends_on and task.id not in found:
                    found.add(task.id)
                    frontier.append(task.id)
        return found

    def topological_order(self) -> list[str]:
        remaining = {t.id: set(t.depends_on) for t in self.tasks}
        order: list[str] = []
        while remaining:
            ready = sorted([tid for tid, deps in remaining.items() if not deps])
            if not ready:
                raise ValueError("task graph contains a cycle")
            for tid in ready:
                order.append(tid)
                remaining.pop(tid)
            for deps in remaining.values():
                deps.difference_update(ready)
        return order


class Evidence(BaseModel):
    """Why the verifier gave a task its verdict."""

    task_id: str
    verdict: Verdict
    checks: list[dict[str, Any]] = Field(default_factory=list)
    source_passages: list[str] = Field(default_factory=list)
    reason: str = ""
    created_at: str = Field(default_factory=utcnow)

    def passed(self) -> bool:
        return self.verdict == "passed"


class Preference(BaseModel):
    id: int | None = None
    key: str
    value: str
    state: Literal["suggested", "approved", "rejected"] = "suggested"
    rationale: str = ""
    created_at: str = Field(default_factory=utcnow)


class AuditEntry(BaseModel):
    id: int | None = None
    run_id: str | None = None
    event: str
    detail: str = ""
    actor: str = "system"
    created_at: str = Field(default_factory=utcnow)


class AgentSpec(BaseModel):
    """The one record that describes an agent to the registry, router and UI."""

    name: str
    version: str
    description: str
    capabilities: list[str]
    input_schema: str
    output_schema: str
    allowed_tools: list[str] = Field(default_factory=list)
    sensitive_actions: list[str] = Field(default_factory=list)
    verification_criteria: list[str] = Field(default_factory=list)
    timeout_seconds: int = 60
    max_retries: int = 2
    priority: int = 0
    fallback: str | None = None
    status: AgentStatus = "draft"

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not value or " " in value:
            raise ValueError("agent name must be a non-empty slug")
        return value


class RunState(BaseModel):
    """The single record every agent reads and writes for one run."""

    run_id: str
    goal: str
    status: RunStatus = "draft"
    extracted: ExtractedData = Field(default_factory=ExtractedData)
    clarification: str | None = None
    graph: TaskGraph = Field(default_factory=lambda: TaskGraph(goal=""))
    evidence: list[Evidence] = Field(default_factory=list)
    pending_approval: int | None = None
    recovery_notes: list[str] = Field(default_factory=list)
    retry_limit: int = 2
    created_at: str = Field(default_factory=utcnow)

    def task(self, task_id: str) -> Task | None:
        return self.graph.task(task_id)

    def source_text(self) -> str:
        parts = [self.goal, self.extracted.summary, *self.extracted.passages]
        for field in self.extracted.fields:
            parts.append(f"{field.name}: {field.value}")
        return "\n".join(p for p in parts if p)


class ToolCall(BaseModel):
    """A request from an agent to run one tool."""

    agent: str
    tool: str
    action: str = ""
    args: dict[str, Any] = Field(default_factory=dict)


class Approval(BaseModel):
    id: int | None = None
    run_id: str
    task_id: str | None = None
    agent: str
    action: str
    payload: dict[str, Any] = Field(default_factory=dict)
    decision: Literal["pending", "approved", "denied"] = "pending"
    created_at: str = Field(default_factory=utcnow)
    decided_at: str | None = None


class Metrics(BaseModel):
    runs_attempted: int = 0
    runs_completed: int = 0
    tasks_total: int = 0
    tasks_passed: int = 0
    verdicts_checked: int = 0
    recovery_attempts: int = 0
    recovery_successes: int = 0
    tasks_skipped_on_recovery: int = 0
    tasks_in_full_replans: int = 0
    approvals_total: int = 0
    approvals_gated: int = 0
    manual_checks: int = 0
    manual_matches: int = 0

    @property
    def task_success_rate(self) -> float:
        return self.runs_completed / self.runs_attempted if self.runs_attempted else 0.0

    @property
    def verification_rate(self) -> float:
        return self.tasks_passed / self.tasks_total if self.tasks_total else 0.0

    @property
    def recovery_rate(self) -> float:
        return self.recovery_successes / self.recovery_attempts if self.recovery_attempts else 0.0

    @property
    def reexecution_saving(self) -> float:
        if not self.tasks_in_full_replans:
            return 0.0
        return self.tasks_skipped_on_recovery / self.tasks_in_full_replans

    @property
    def permission_compliance(self) -> float:
        return self.approvals_gated / self.approvals_total if self.approvals_total else 1.0
