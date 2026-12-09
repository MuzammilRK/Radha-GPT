from __future__ import annotations

from app import planner
from schemas.models import ExtractedData

CAPABILITIES = {
    "document.read",
    "document.summarize",
    "schedule.plan",
    "schedule.create",
    "text.write",
    "message.send",
    "data.query",
    "data.update",
}


def _extracted() -> ExtractedData:
    return ExtractedData(
        summary="Joining date 2026-12-10, student@example.edu",
        passages=["Joining date 2026-12-10, student@example.edu"],
    )


def test_goal_becomes_ordered_graph_with_dependencies():
    graph = planner.build_plan(
        "schedule the joining formalities and email the student the checklist",
        _extracted(),
        CAPABILITIES,
    )
    capabilities = [task.capability for task in graph.tasks]
    assert capabilities[0] == "document.read"
    assert "schedule.plan" in capabilities
    assert "text.write" in capabilities
    assert "message.send" in capabilities
    assert graph.topological_order()[0] == graph.tasks[0].id

    send = next(task for task in graph.tasks if task.capability == "message.send")
    write = next(task for task in graph.tasks if task.capability == "text.write")
    assert write.id in send.depends_on


def test_missing_capabilities_are_skipped():
    graph = planner.build_plan(
        "schedule the joining formalities and email the student the checklist",
        _extracted(),
        {"text.write"},
    )
    assert [task.capability for task in graph.tasks] == ["text.write"]


def test_empty_intent_still_plans_a_writer_task():
    graph = planner.build_plan("produce something useful", ExtractedData(), CAPABILITIES)
    assert graph.tasks
    assert graph.tasks[0].capability == "text.write"


def test_independent_tasks_can_run_side_by_side():
    graph = planner.build_plan(
        "read the document and build a data table",
        _extracted(),
        CAPABILITIES,
    )
    by_capability = {task.capability: task for task in graph.tasks}
    assert by_capability["document.read"].depends_on == []
    assert by_capability["data.query"].depends_on == []
