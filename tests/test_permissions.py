from __future__ import annotations

from app import coordinator, repo
from agents.base import AgentContext
from app.coordinator import load_state
from schemas.models import Task, TaskGraph
from tests.helpers import OFFER_TEXT, make_pdf, wait_for_status  # noqa: F401
from tools import ApprovalRequired, ToolPermissionError


def test_agent_may_not_call_a_tool_outside_its_list(db):
    run_id = repo.create_run("draft a report")
    spec = repo.get_agent("writer")
    ctx = AgentContext(spec=spec, state=load_state(run_id), run_id=run_id)
    try:
        ctx.tool("email", "send", to="a@b.com", subject="s", body="b")
        raise AssertionError("writer should not be allowed to send email")
    except ToolPermissionError as exc:
        assert "may not use tool" in str(exc)


def test_sensitive_action_requires_approval_then_runs(db):
    run_id = repo.create_run("email the student the checklist")
    repo.save_input(run_id, "offer.txt", "text", OFFER_TEXT)
    spec = repo.get_agent("communication")
    ctx = AgentContext(spec=spec, state=load_state(run_id), run_id=run_id)

    try:
        ctx.tool("email", "send", to="ananya.sharma@example.edu", subject="Checklist", body=OFFER_TEXT)
        raise AssertionError("send should need approval")
    except ApprovalRequired as gate:
        assert gate.action == "send"
        assert gate.payload["args"]["to"] == "ananya.sharma@example.edu"

    assert repo.list_outbox(run_id) == [], "nothing may be sent before approval"

    approved = AgentContext(
        spec=spec,
        state=load_state(run_id),
        run_id=run_id,
        approved_actions={"send"},
    )
    result = approved.tool("email", "send", to="ananya.sharma@example.edu", subject="Checklist", body="hi")
    assert result["status"] == "sent"
    assert len(repo.list_outbox(run_id)) == 1


def test_pipeline_pauses_before_sending_and_sends_after_approval(db):
    run_id = repo.create_run("email the student the checklist")
    repo.save_input(run_id, "offer.txt", "text", OFFER_TEXT)
    graph = TaskGraph(
        goal="email the student the checklist",
        tasks=[
            Task(
                id="t01-send",
                description="Send the message",
                capability="message.send",
                success_criterion="sent",
            )
        ],
    )
    repo.save_graph(run_id, graph)
    coordinator.approve_plan(run_id)

    run = wait_for_status(run_id, {"awaiting_approval", "completed", "blocked"}, timeout=15)
    assert run["status"] == "awaiting_approval"
    assert repo.list_outbox(run_id) == []

    approval = repo.list_approvals(run_id, pending_only=True)[0]
    coordinator.decide_approval(approval["id"], "approved")
    run = wait_for_status(run_id, {"completed", "blocked", "failed"}, timeout=15)
    assert run["status"] == "completed"
    assert len(repo.list_outbox(run_id)) == 1


def test_denied_action_never_runs(db):
    run_id = repo.create_run("email the student the checklist")
    repo.save_input(run_id, "offer.txt", "text", OFFER_TEXT)
    repo.save_graph(
        run_id,
        TaskGraph(
            goal="email the student",
            tasks=[Task(id="t01-send", description="send", capability="message.send",
                        success_criterion="sent")],
        ),
    )
    coordinator.approve_plan(run_id)
    wait_for_status(run_id, {"awaiting_approval"}, timeout=15)
    approval = repo.list_approvals(run_id, pending_only=True)[0]
    coordinator.decide_approval(approval["id"], "denied")
    run = wait_for_status(run_id, {"blocked", "completed", "failed"}, timeout=15)
    assert repo.list_outbox(run_id) == []
    assert run["status"] == "blocked"
