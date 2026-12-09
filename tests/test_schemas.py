from __future__ import annotations

import pytest
from pydantic import ValidationError

from schemas.models import AgentSpec, Task, TaskGraph


def _task(task_id: str, depends_on: list[str] | None = None) -> Task:
    return Task(
        id=task_id,
        description=f"task {task_id}",
        capability="text.write",
        depends_on=depends_on or [],
        success_criterion="non-empty",
    )


def test_valid_graph_orders_tasks_and_finds_dependents():
    graph = TaskGraph(
        goal="g",
        tasks=[_task("a"), _task("b", ["a"]), _task("c", ["b"]), _task("d")],
    )
    order = graph.topological_order()
    assert sorted(order) == ["a", "b", "c", "d"]
    assert order.index("a") < order.index("b") < order.index("c")
    assert graph.dependents_of("a") == {"b", "c"}
    assert graph.dependents_of("d") == set()


def test_cycle_is_rejected():
    with pytest.raises(ValidationError):
        TaskGraph(goal="g", tasks=[_task("a", ["b"]), _task("b", ["a"])])


def test_unknown_dependency_is_rejected():
    with pytest.raises(ValidationError):
        TaskGraph(goal="g", tasks=[_task("a", ["missing"])])


def test_duplicate_ids_are_rejected():
    with pytest.raises(ValidationError):
        TaskGraph(goal="g", tasks=[_task("a"), _task("a")])


def test_self_dependency_is_rejected():
    with pytest.raises(ValidationError):
        TaskGraph(goal="g", tasks=[_task("a", ["a"])])


def test_agent_spec_defaults_and_name_validation():
    spec = AgentSpec(
        name="tester",
        version="1.0.0",
        description="A test agent.",
        capabilities=["test.run"],
        input_schema="In",
        output_schema="Out",
    )
    assert spec.status == "draft"
    assert spec.timeout_seconds == 60
    with pytest.raises(ValidationError):
        AgentSpec(
            name="has space",
            version="1.0.0",
            description="bad",
            capabilities=[],
            input_schema="In",
            output_schema="Out",
        )
