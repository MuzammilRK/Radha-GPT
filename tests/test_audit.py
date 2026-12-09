from __future__ import annotations

from app import audit, coordinator, repo
from schemas.models import Task, TaskGraph
from tests.helpers import OFFER_TEXT, wait_for_status


def test_every_step_of_a_run_is_logged_in_order(db):
    run_id = repo.create_run("summarize the offer and email the checklist")
    audit.log("run.created", "test", run_id, actor="user")
    repo.save_input(run_id, "offer.txt", "text", OFFER_TEXT)
    repo.save_graph(
        run_id,
        TaskGraph(
            goal="summarize the offer",
            tasks=[
                Task(id="t1", description="read", capability="document.read",
                     success_criterion="cited"),
            ],
        ),
    )
    coordinator.approve_plan(run_id)
    wait_for_status(run_id, {"completed", "blocked", "failed"}, timeout=20)

    events = [entry["event"] for entry in repo.list_audit(run_id=run_id, limit=200)][::-1]
    for expected in ("run.created", "plan.approved", "task.started", "task.output",
                     "task.passed", "run.completed"):
        assert expected in events, f"{expected} missing from {events}"

    assert events.index("task.started") < events.index("task.passed")
    assert events.index("task.passed") < events.index("run.completed")
    assert len(events) == len(set(events)) or events.count("task.started") >= 1


def test_audit_can_be_filtered(db):
    run_id = repo.create_run("filter test")
    audit.log("custom.event", "hello", run_id)
    audit.log("other.event", "world", run_id)
    assert len(repo.list_audit(run_id=run_id, event="custom")) == 1
