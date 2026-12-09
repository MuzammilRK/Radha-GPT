"""The agent registry: every agent is one AgentSpec record.

F8. The planner, router, manager page and verifier all read from here, so
adding an agent never means editing the planner or the router.
"""

from __future__ import annotations

from app import repo
from schemas.models import AgentSpec

SEED: list[AgentSpec] = [
    AgentSpec(
        name="extractor",
        version="1.0.0",
        description="Turns text, documents, PDFs and images into structured data.",
        capabilities=["input.extract"],
        input_schema="ExtractionRequest",
        output_schema="ExtractedData",
        allowed_tools=["file_reader", "vision"],
        verification_criteria=["every uncertain field is listed as unclear"],
        timeout_seconds=60,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="planner",
        version="1.0.0",
        description="Turns a goal into a task graph using the capabilities in the registry.",
        capabilities=["plan.create"],
        input_schema="PlanRequest",
        output_schema="TaskGraph",
        allowed_tools=[],
        verification_criteria=["the graph has at least one task", "the graph has no cycles"],
        timeout_seconds=45,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="document",
        version="1.0.0",
        description="Summarizes documents and pulls out specific fields or answers.",
        capabilities=["document.read", "document.summarize"],
        input_schema="DocumentTask",
        output_schema="DocumentOutput",
        allowed_tools=["file_reader", "llm"],
        verification_criteria=[
            "the summary cites at least one passage from the source",
            "every date in the output appears in the source",
        ],
        timeout_seconds=60,
        priority=20,
        fallback="writer",
        status="enabled",
    ),
    AgentSpec(
        name="writer",
        version="1.0.0",
        description="Drafts emails, notices, reports and marketing text in the preferred style.",
        capabilities=["text.write"],
        input_schema="WriteTask",
        output_schema="WriteOutput",
        allowed_tools=["llm", "speak"],
        verification_criteria=[
            "the draft is at least 40 characters",
            "the draft uses the approved tone",
            "every date in the draft appears in the source",
        ],
        timeout_seconds=60,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="scheduler",
        version="1.0.0",
        description="Builds schedules, finds free slots and creates calendar entries.",
        capabilities=["schedule.plan", "schedule.create"],
        input_schema="ScheduleTask",
        output_schema="ScheduleOutput",
        allowed_tools=["calendar"],
        sensitive_actions=["create_event"],
        verification_criteria=[
            "each step has an owner and a date",
            "every date in the schedule appears in the source",
        ],
        timeout_seconds=60,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="data",
        version="1.0.0",
        description="Builds tables and lists, runs calculations and updates records.",
        capabilities=["data.query", "data.update"],
        input_schema="DataTask",
        output_schema="DataOutput",
        allowed_tools=["records", "calculator"],
        sensitive_actions=["update"],
        verification_criteria=[
            "the table has at least one row",
            "the totals equal the sum of the rows",
        ],
        timeout_seconds=60,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="communication",
        version="1.0.0",
        description="Sends emails and messages that other agents drafted.",
        capabilities=["message.send"],
        input_schema="SendTask",
        output_schema="SendOutput",
        allowed_tools=["email", "speak"],
        sensitive_actions=["send"],
        verification_criteria=[
            "the message has a recipient, a subject and a body",
            "every date in the message appears in the source",
        ],
        timeout_seconds=60,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="verifier",
        version="1.0.0",
        description="Checks each result against the source and the task criteria.",
        capabilities=["result.verify"],
        input_schema="VerifyRequest",
        output_schema="Evidence",
        allowed_tools=["file_reader"],
        verification_criteria=[],
        timeout_seconds=30,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="recovery",
        version="1.0.0",
        description="Diagnoses a failure and decides which tasks must run again.",
        capabilities=["run.recover"],
        input_schema="RecoveryRequest",
        output_schema="RecoveryPlan",
        allowed_tools=[],
        verification_criteria=[],
        timeout_seconds=30,
        priority=10,
        status="enabled",
    ),
    AgentSpec(
        name="researcher",
        version="1.0.0",
        description="Searches the internet, reads pages and answers with sources.",
        capabilities=["web.research"],
        input_schema="ResearchTask",
        output_schema="ResearchOutput",
        allowed_tools=["web", "llm"],
        verification_criteria=[
            "the answer cites at least one source URL",
            "every quoted snippet appears in the search results",
        ],
        timeout_seconds=90,
        priority=10,
        fallback="writer",
        status="enabled",
    ),
    AgentSpec(
        name="sysops",
        version="1.0.0",
        description="Inspects this computer and, with approval, opens apps or runs commands.",
        capabilities=["device.inspect", "device.control"],
        input_schema="DeviceTask",
        output_schema="DeviceOutput",
        allowed_tools=["device"],
        sensitive_actions=["open_app", "open_path", "command"],
        verification_criteria=[
            "reported figures come from the device tool",
            "no command runs without an approval",
        ],
        timeout_seconds=60,
        priority=10,
        status="enabled",
    ),
]


def ensure_seeded() -> None:
    existing = {spec.name for spec in repo.list_agents()}
    for spec in SEED:
        if spec.name not in existing:
            repo.save_agent(spec)


def all_specs() -> list[AgentSpec]:
    return repo.list_agents()


def get(name: str) -> AgentSpec | None:
    return repo.get_agent(name)


def capabilities(include_disabled: bool = False) -> set[str]:
    caps: set[str] = set()
    for spec in repo.list_agents():
        if include_disabled or spec.status == "enabled":
            caps.update(spec.capabilities)
    return caps
