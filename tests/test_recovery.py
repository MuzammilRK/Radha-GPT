from __future__ import annotations

import json
import time

from app import audit, coordinator, repo
from schemas.models import Task, TaskGraph
from tests.helpers import GOAL, OFFER_TEXT, wait_for_status


def _graph() -> TaskGraph:
    return TaskGraph(
        goal=GOAL,
        tasks=[
            Task(id="t1", description="read", capability="document.read", success_criterion="cited"),
            Task(id="t2", description="draft", capability="text.write",
                 depends_on=["t1"], success_criterion="draft"),
            Task(id="t3", description="send", capability="message.send",
                 depends_on=["t2"], success_criterion="sent"),
            Task(id="t4", description="table", capability="data.query",
                 success_criterion="rows"),
        ],
    )


def test_selective_recovery_only_resets_failed_task_and_dependents(db):
    run_id = repo.create_run(GOAL, retry_limit=2)
    repo.save_graph(run_id, _graph())
    tasks = {task.id: task for task in repo.list_tasks(run_id)}
    tasks["t2"].status = "failed"
    tasks["t2"].attempts = 1
    tasks["t2"].failure_kind = "wrong_output"
    repo.update_task(run_id, tasks["t2"])
    tasks["t4"].status = "passed"
    repo.update_task(run_id, tasks["t4"])

    assert coordinator.phase_recover(run_id) == "retry"

    after = {task.id: task for task in repo.list_tasks(run_id)}
    assert after["t2"].status == "pending"
    assert after["t3"].status == "pending"
    assert after["t4"].status == "passed", "an independent passed task must not be re-run"

    entry = repo.list_audit(run_id=run_id, event="recovery.rerun")[0]
    detail = json.loads(entry["detail"])
    assert detail["rerun"] == ["t2", "t3"]
    assert detail["skipped"] == 2
    assert detail["full_replan"] == 4


def test_recovery_stops_at_the_retry_limit(db):
    run_id = repo.create_run(GOAL, retry_limit=2)
    repo.save_graph(run_id, _graph())
    tasks = {task.id: task for task in repo.list_tasks(run_id)}
    tasks["t2"].status = "failed"
    tasks["t2"].attempts = 3
    repo.update_task(run_id, tasks["t2"])
    assert coordinator.phase_recover(run_id) == "gave_up"
    assert repo.list_audit(run_id=run_id, event="recovery.exhausted")


def test_injected_failure_is_repaired_and_untouched_tasks_do_not_rerun(db):
    run_id = repo.create_run(GOAL, retry_limit=2, inject_failure="capability:text.write")
    audit.log("run.created", GOAL, run_id, actor="user")
    repo.save_input(run_id, "offer.txt", "text", OFFER_TEXT)
    coordinator.prepare(run_id)
    coordinator.approve_plan(run_id)

    run: dict = {}
    deadline = time.time() + 40
    while time.time() < deadline:
        run = repo.get_run(run_id) or {}
        for approval in repo.list_approvals(run_id, pending_only=True):
            coordinator.decide_approval(approval["id"], "approved")
        if run.get("status") in ("completed", "blocked", "failed"):
            break
        time.sleep(0.2)
    assert run["status"] == "completed"

    tasks = {task.id: task for task in repo.list_tasks(run_id)}
    write = next(task for task in tasks.values() if task.capability == "text.write")
    read = next(task for task in tasks.values() if task.capability == "document.read")

    assert write.attempts == 2, "the failed draft should be retried once"
    assert read.attempts == 1, "the untouched read task must not be re-run"
    verdicts = [
        item["verdict"]
        for item in repo.list_evidence(run_id)
        if item["task_id"] == write.id
    ]
    assert verdicts == ["failed", "passed"], "the first attempt fails verification, the second passes"
    assert repo.list_audit(run_id=run_id, event="recovery.succeeded")
