from __future__ import annotations

from agents import registry
from app import repo, router
from schemas.models import AgentSpec, ExtractedData


def test_registry_seeds_every_agent(db):
    names = {spec.name for spec in repo.list_agents()}
    assert {"extractor", "planner", "document", "writer", "scheduler",
            "data", "communication", "verifier", "recovery"} <= names


def test_a_new_agent_is_routable_without_planner_changes(db):
    spec = AgentSpec(
        name="ticketbot",
        version="1.0.0",
        description="Creates support tickets.",
        capabilities=["ticket.create"],
        input_schema="TicketTask",
        output_schema="TicketOutput",
        allowed_tools=["records"],
        status="enabled",
        priority=5,
    )
    repo.save_agent(spec)

    routed = router.route("ticket.create")
    assert routed is not None and routed.name == "ticketbot"
    assert "ticket.create" in registry.capabilities()
    assert "ticket.create" in router.candidates("ticket.create")[0].capabilities


def test_disabled_agent_gets_no_tasks(db):
    spec = repo.get_agent("writer")
    assert spec is not None
    repo.save_agent(spec.model_copy(update={"status": "disabled"}))
    assert router.route("text.write") is None
    assert "text.write" not in registry.capabilities()


def test_higher_priority_wins_and_fallback_is_resolved(db):
    backup = repo.get_agent("document")
    repo.save_agent(
        AgentSpec(
            name="document_pro",
            version="1.0.0",
            description="A higher priority document agent.",
            capabilities=["document.read"],
            input_schema="DocumentTask",
            output_schema="DocumentOutput",
            allowed_tools=["file_reader"],
            priority=99,
            status="enabled",
        )
    )
    assert router.route("document.read").name == "document_pro"
    assert router.fallback_for(backup).name == "writer"


def test_planner_sees_registry_capabilities(db):
    from app import planner

    graph = planner.build_plan(
        "read the document", ExtractedData(), registry.capabilities()
    )
    assert graph.tasks[0].capability == "document.read"
