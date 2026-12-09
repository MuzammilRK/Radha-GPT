"""FastAPI backend for RADHA GPT."""

from __future__ import annotations

import csv
import base64
import io
import os
import time
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from agents import registry as agent_registry
from agents import runner_for
from agents.base import AgentContext
from app import (
    actions as action_runner,
    admin as admin_module,
    audit,
    config,
    coordinator,
    metrics as metrics_module,
    packs,
    persona,
    privileges,
    repo,
    router,
    survey,
    twin,
    users,
    vault,
    voice,
)
from app.db import init_db
from app.extraction import extract_goal, read_upload
from schemas.models import AgentSpec, ExtractedData, RunState, Task, TaskGraph
from tools import ApprovalRequired, ToolPermissionError, all_tools
from tools import system as web_tools


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    try:
        stored = repo.get_settings().get("device_mode")
        if stored in privileges.MODES:
            os.environ["RADHA_DEVICE_MODE"] = stored
    except Exception:  # noqa: BLE001
        pass
    yield


app = FastAPI(title="RADHA GPT", version="1.0.0", lifespan=lifespan)


# ------------------------------------------------------------------------ payloads


class RunCreate(BaseModel):
    goal: str = Field(min_length=3)
    retry_limit: int | None = None
    inject_failure: str | None = None


class ClarifyRequest(BaseModel):
    answer: str = Field(min_length=1)


class PlanUpdate(BaseModel):
    tasks: list[dict[str, Any]]
    goal: str | None = None


class PlanApproval(BaseModel):
    tasks: list[dict[str, Any]] | None = None


class Decision(BaseModel):
    decision: Literal["approved", "denied"]


class PreferenceDecision(BaseModel):
    decision: Literal["approved", "rejected"]


class AgentPatch(BaseModel):
    status: Literal["draft", "testing", "enabled", "disabled", "retired"] | None = None
    timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    max_retries: int | None = Field(default=None, ge=0, le=10)
    priority: int | None = Field(default=None, ge=-100, le=100)
    fallback: str | None = None


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1)
    run_id: str | None = None
    graph: dict[str, Any] | None = None


class ManualCheck(BaseModel):
    run_id: str
    task_id: str
    verdict: Literal["passed", "failed", "needs_review"]
    note: str = ""


class SettingsUpdate(BaseModel):
    values: dict[str, Any]


# ----------------------------------------------------------------------- serializers


def _meta(run_id: str) -> dict[str, Any]:
    run = repo.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"unknown run {run_id}")
    return run


def run_view(run_id: str) -> dict[str, Any]:
    run = _meta(run_id)
    graph = repo.load_graph(run_id)
    inputs = [
        {"filename": item["filename"], "kind": item["kind"], "characters": len(item["text"])}
        for item in repo.list_inputs(run_id)
        if item["kind"] != "aggregate"
    ]
    aggregated = [item for item in repo.list_inputs(run_id) if item["kind"] == "aggregate"]
    return {
        "run": run,
        "extracted": aggregated[-1]["extracted"] if aggregated else {},
        "tasks": [task.model_dump() for task in graph.tasks],
        "evidence": repo.list_evidence(run_id),
        "approvals": repo.list_approvals(run_id),
        "inputs": inputs,
        "outbox": repo.list_outbox(run_id),
    }


def _bump(version: str) -> str:
    parts = version.split(".")
    try:
        parts[-1] = str(int(parts[-1]) + 1)
    except (IndexError, ValueError):
        return "1.0.1"
    return ".".join(parts)


# ----------------------------------------------------------------------------- runs


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "radha-gpt", "time": time.time()}


# ------------------------------------------------------------------------ accounts


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=200)
    display_name: str = Field(default="", max_length=40)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=200)


class SurveySubmit(BaseModel):
    answers: dict[str, Any]


@app.post("/auth/register")
def auth_register(body: RegisterRequest) -> dict[str, Any]:
    try:
        return users.create(body.username, body.password, body.display_name)
    except users.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.post("/auth/login")
def auth_login(body: LoginRequest) -> dict[str, Any]:
    try:
        return users.authenticate(body.username, body.password)
    except users.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.post("/auth/logout")
def auth_logout(x_radha_user: str | None = Header(default=None)) -> dict[str, Any]:
    return users.logout(x_radha_user)


@app.get("/auth/me")
def auth_me(x_radha_user: str | None = Header(default=None)) -> dict[str, Any]:
    user = users.verify(x_radha_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Not signed in.")
    return {
        "user": user,
        "twin": twin.profile(user["id"]),
        "recent": twin.recent(user["id"]),
    }


@app.get("/auth/survey")
def survey_questions(x_radha_user: str | None = Header(default=None)) -> dict[str, Any]:
    user = users.verify(x_radha_user) or {}
    return {
        "questions": survey.QUESTIONS,
        "answers": user.get("survey", {}),
        "traits": user.get("traits", {}),
        "done": bool(user.get("survey")),
    }


@app.post("/auth/survey")
def survey_submit(
    body: SurveySubmit, x_radha_user: str | None = Header(default=None)
) -> dict[str, Any]:
    user = users.verify(x_radha_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to save your survey.")
    try:
        return users.save_survey(user["id"], body.answers)
    except users.AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/twin/profile")
def twin_profile(x_radha_user: str | None = Header(default=None)) -> dict[str, Any]:
    user = users.verify(x_radha_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to see your twin.")
    return {
        "user": user,
        "twin": twin.profile(user["id"]),
        "recent": twin.recent(user["id"]),
    }


@app.get("/twin/export")
def twin_export(x_radha_user: str | None = Header(default=None)) -> Response:
    user = users.verify(x_radha_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in first.")
    return Response(
        content=twin.export_json(user["id"]),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=radha-twin.json"},
    )


@app.post("/twin/forget")
def twin_forget(x_radha_user: str | None = Header(default=None)) -> dict[str, Any]:
    user = users.verify(x_radha_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in first.")
    result = twin.forget(user["id"])
    audit.log("twin.forgotten", f"{result['events_removed']} events", actor="user")
    return result


@app.post("/runs")
def create_run(body: RunCreate) -> dict[str, Any]:
    run_id = repo.create_run(body.goal, body.retry_limit, body.inject_failure)
    audit.log("run.created", body.goal[:300], run_id, actor="user")
    try:
        phase = coordinator.prepare(run_id)
    except Exception as exc:  # noqa: BLE001 - report, do not leak a stack trace
        repo.set_run_status(run_id, "failed")
        audit.log("run.error", str(exc)[:300], run_id)
        raise HTTPException(status_code=500, detail=f"could not prepare the run: {exc}") from exc
    view = run_view(run_id)
    view["phase"] = phase
    return view


@app.post("/runs/{run_id}/clarify")
def clarify(run_id: str, body: ClarifyRequest) -> dict[str, Any]:
    run = _meta(run_id)
    if run["status"] not in ("draft", "awaiting_plan_approval"):
        raise HTTPException(status_code=409, detail="this run can no longer be clarified")
    goal = f"{run['goal']}\n\nClarification: {body.answer.strip()}"
    repo.update_run(run_id, goal=goal, clarification=None)
    audit.log("input.clarified", body.answer[:300], run_id, actor="user")
    phase = coordinator.prepare(run_id)
    view = run_view(run_id)
    view["phase"] = phase
    return view


@app.post("/runs/{run_id}/files")
async def upload_file(run_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    run = _meta(run_id)
    if run["status"] not in ("draft", "planning", "awaiting_plan_approval"):
        raise HTTPException(status_code=409, detail="files can only be added before the plan runs")
    data = await file.read()
    if len(data) > 15_000_000:
        raise HTTPException(status_code=413, detail="file is larger than 15 MB")
    kind, text = read_upload(file.filename or "upload", data)
    repo.save_input(run_id, file.filename or "upload", kind, text)
    audit.log(
        "input.file",
        f"{file.filename} ({kind}, {len(text)} characters)",
        run_id,
        actor="user",
    )
    coordinator.prepare(run_id)
    return run_view(run_id)


@app.get("/runs")
def list_runs(limit: int = 50) -> list[dict[str, Any]]:
    # One joined query instead of one task query per run.
    return repo.runs_overview(limit)


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return run_view(run_id)


@app.get("/runs/{run_id}/plan")
def get_plan(run_id: str) -> dict[str, Any]:
    run = _meta(run_id)
    graph = repo.load_graph(run_id)
    return {"run_id": run_id, "status": run["status"], "goal": graph.goal,
            "tasks": [task.model_dump() for task in graph.tasks]}


@app.put("/runs/{run_id}/plan")
def update_plan(run_id: str, body: PlanUpdate) -> dict[str, Any]:
    run = _meta(run_id)
    if run["status"] not in ("draft", "awaiting_plan_approval"):
        raise HTTPException(status_code=409, detail="the plan can only be edited before it runs")
    try:
        graph = TaskGraph(goal=body.goal or run["goal"], tasks=body.tasks)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not graph.tasks:
        raise HTTPException(status_code=422, detail="a plan needs at least one task")
    repo.save_graph(run_id, graph)
    audit.log("plan.edited", f"{len(graph.tasks)} tasks", run_id, actor="user")
    return get_plan(run_id)


@app.post("/runs/{run_id}/plan/approve")
def approve_plan(run_id: str, body: PlanApproval | None = None) -> dict[str, Any]:
    run = _meta(run_id)
    if run["status"] not in ("draft", "awaiting_plan_approval"):
        raise HTTPException(status_code=409, detail="this plan has already been approved")
    graph = None
    if body and body.tasks:
        try:
            graph = TaskGraph(goal=run["goal"], tasks=body.tasks)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        coordinator.approve_plan(run_id, graph)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return run_view(run_id)


@app.post("/runs/{run_id}/retry")
def retry_run(run_id: str) -> dict[str, Any]:
    run = _meta(run_id)
    if run["status"] not in ("blocked", "failed", "completed"):
        raise HTTPException(status_code=409, detail="only a finished or blocked run can be retried")
    coordinator.retry_run(run_id)
    return run_view(run_id)


@app.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str) -> dict[str, Any]:
    run = _meta(run_id)
    if run["status"] in ("completed", "cancelled"):
        raise HTTPException(status_code=409, detail="this run has already finished")
    graph = repo.load_graph(run_id)
    for task in graph.tasks:
        if task.status not in ("passed", "failed", "cancelled"):
            task.status = "cancelled"
            task.error = "run cancelled by the user"
            repo.update_task(run_id, task)
    repo.set_run_status(run_id, "cancelled")
    audit.log("run.cancelled", "cancelled by the user", run_id, actor="user")
    return run_view(run_id)


@app.get("/runs/{run_id}/outbox")
def get_outbox(run_id: str) -> list[dict[str, Any]]:
    _meta(run_id)
    return repo.list_outbox(run_id)


# ------------------------------------------------------------------------ approvals


@app.get("/approvals")
def list_approvals(run_id: str | None = None, pending: bool = False) -> list[dict[str, Any]]:
    return repo.list_approvals(run_id, pending_only=pending)


@app.post("/approvals/{approval_id}")
def decide_approval(approval_id: int, body: Decision) -> dict[str, Any]:
    try:
        result = coordinator.decide_approval(approval_id, body.decision)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("reason", "already decided"))
    approval = repo.get_approval(approval_id)
    return run_view(approval.run_id) if approval else {"ok": True}


# ---------------------------------------------------------------------------- agents


@app.get("/agents")
def list_agents() -> list[dict[str, Any]]:
    stats = repo.task_agent_stats()
    return [
        {
            **spec.model_dump(),
            "stats": stats.get(
                spec.name,
                {"tasks": 0, "passed": 0, "pass_rate": 0.0, "avg_attempts": 0.0, "timeouts": 0},
            ),
            "routable": any(
                candidate.name == spec.name for candidate in router.candidates(spec.capabilities[0])
            ) if spec.capabilities else False,
        }
        for spec in repo.list_agents()
    ]


@app.patch("/agents/{name}")
def patch_agent(name: str, body: AgentPatch) -> dict[str, Any]:
    spec = repo.get_agent(name)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"unknown agent {name}")
    updates = body.model_dump(exclude_none=True)
    if updates:
        spec = spec.model_copy(update={**updates, "version": _bump(spec.version)})
        repo.save_agent(spec)
        audit.log(
            "agent.updated",
            f"{name} v{spec.version}: {', '.join(updates)}",
            actor="user",
        )
        try:
            vault.write_agent(spec)
            vault.write_index()
        except vault.VaultError:
            pass
    return spec.model_dump()


@app.post("/agents/{name}/test")
def test_agent(name: str) -> dict[str, Any]:
    spec = repo.get_agent(name)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"unknown agent {name}")
    runner = runner_for(name)
    if runner is None:
        raise HTTPException(status_code=400, detail=f"agent {name} has no implementation")

    goal = (
        "Schedule the joining formalities from 2026-12-10 and email the student "
        "the checklist at student@example.edu"
    )
    extracted = extract_goal(goal)
    extracted.passages = [goal]
    extracted.summary = goal
    state = RunState(run_id="agent-test", goal=goal, extracted=extracted)
    task = Task(
        id="test-1",
        description="Sample task for a test-mode agent run",
        capability=spec.capabilities[0] if spec.capabilities else "text.write",
        success_criterion="The output is non-empty.",
        input={"tone": "formal", "format": "checklist"},
    )
    ctx = AgentContext(spec=spec, state=state, run_id="agent-test")
    started = time.perf_counter()
    result: dict[str, Any] = {"ok": True, "agent": name, "output": None, "tools_used": []}
    try:
        result["output"] = runner(task, state, ctx)
    except ApprovalRequired as gate:
        result["requires_approval"] = gate.summary
        result["output"] = {"approval_required": gate.action, "args": gate.args}
    except (ToolPermissionError, RuntimeError) as exc:
        result["ok"] = False
        result["error"] = str(exc)
    result["tools_used"] = ctx.used
    result["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)

    blocked: list[str] = []
    for probe in ("calculator", "email", "calendar", "records"):
        if probe in spec.allowed_tools:
            continue
        try:
            ctx.tool(probe, "", expression="1+1")
        except (ToolPermissionError, ApprovalRequired):
            blocked.append(probe)
    result["blocked_tools"] = blocked

    audit.log("agent.tested", f"{name} v{spec.version}", actor="user")
    return result


@app.get("/tools")
def list_tools() -> list[dict[str, Any]]:
    return all_tools()


# ----------------------------------------------------------------------- preferences


@app.get("/preferences")
def list_preferences(state: str | None = None) -> list[dict[str, Any]]:
    return [pref.model_dump() for pref in repo.list_preferences(state)]


@app.post("/preferences/{preference_id}/approve")
def approve_preference(preference_id: int, body: PreferenceDecision) -> dict[str, Any]:
    pref = repo.set_preference_state(preference_id, body.decision)
    if pref is None:
        raise HTTPException(status_code=404, detail=f"unknown preference {preference_id}")
    audit.log(
        f"preference.{body.decision}",
        f"{pref.key}={pref.value}",
        actor="user",
    )
    return pref.model_dump()


# ----------------------------------------------------------------------------- audit


@app.get("/audit")
def get_audit(
    run_id: str | None = None,
    event: str | None = None,
    limit: int = 200,
    format: str = "json",
) -> Any:
    entries = repo.list_audit(run_id=run_id, event=event, limit=limit)
    entries.reverse()
    if format == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=["id", "run_id", "event", "detail", "actor", "created_at"])
        writer.writeheader()
        writer.writerows(entries)
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=radha-audit.csv"},
        )
    return entries


# --------------------------------------------------------------------------- metrics


@app.get("/metrics")
def get_metrics() -> dict[str, Any]:
    return {
        "summary": metrics_module.summary(),
        "runs": metrics_module.runs_table(),
        "agents": repo.task_agent_stats(),
    }


@app.post("/metrics/manual")
def manual_check(body: ManualCheck) -> dict[str, Any]:
    _meta(body.run_id)
    repo.save_manual_check(body.run_id, body.task_id, body.verdict, body.note)
    audit.log(
        "verification.manual",
        f"{body.task_id}: {body.verdict} {body.note}"[:300],
        body.run_id,
        actor="user",
    )
    return metrics_module.summary()


# ------------------------------------------------------------------------- templates


@app.get("/templates")
def list_templates() -> list[dict[str, Any]]:
    return repo.list_templates()


@app.post("/templates")
def save_template(body: TemplateCreate) -> dict[str, Any]:
    if body.run_id:
        _meta(body.run_id)
        graph = repo.load_graph(body.run_id)
        goal = graph.goal
    elif body.graph:
        try:
            graph = TaskGraph(**body.graph)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        goal = graph.goal
    else:
        raise HTTPException(status_code=422, detail="provide a run_id or a graph")
    template_id = repo.save_template(body.name, goal, graph)
    audit.log("template.saved", f"{body.name} ({len(graph.tasks)} tasks)", actor="user")
    return {"id": template_id, "name": body.name, "tasks": len(graph.tasks)}


# -------------------------------------------------------------------------- settings


@app.get("/settings")
def get_settings() -> dict[str, Any]:
    return {
        "values": repo.get_settings(),
        "llm_configured": bool(config.llm_api_key()),
        "llm_model": config.llm_model(),
        "offline_mode": config.offline_mode(),
        "voice": voice.status(),
        "vault": vault.status(),
        "accessibility": admin_module.accessibility(),
    }


@app.put("/settings")
def update_settings(body: SettingsUpdate) -> dict[str, Any]:
    allowed = {"retry_limit", "max_parallel_tasks", "permission_level", "llm_model"}
    for key, value in body.values.items():
        if key not in allowed:
            raise HTTPException(status_code=422, detail=f"unknown setting {key}")
        repo.set_setting(key, str(value))
    audit.log("settings.updated", ", ".join(sorted(body.values)), actor="user")
    return get_settings()


# ----------------------------------------------------------------------------- voice


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    voice_id: str | None = None
    settings: dict[str, Any] | None = None


class VoiceChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str = "main"
    speak: bool = True
    voice_id: str | None = None
    settings: dict[str, Any] | None = None


def _speech_payload(clip: dict[str, Any]) -> dict[str, Any]:
    data = voice.clip_bytes(clip["key"])
    return {
        "key": clip["key"],
        "characters": clip["characters"],
        "cached": clip["cached"],
        "seconds": voice.estimate_seconds(clip["spoken"]),
        "mime": "audio/mpeg",
        "audio_base64": base64.b64encode(data).decode("ascii"),
    }


@app.get("/voice/status")
def voice_status() -> dict[str, Any]:
    return voice.status()


@app.get("/voice/voices")
def voice_voices() -> list[dict[str, Any]]:
    return voice.list_voices()


@app.post("/voice/transcribe")
async def voice_transcribe(file: UploadFile = File(...)) -> dict[str, Any]:
    data = await file.read()
    if len(data) > 25_000_000:
        raise HTTPException(status_code=413, detail="recording is larger than 25 MB")
    try:
        result = voice.transcribe(
            data, file.filename or "speech.webm", file.content_type or "audio/webm"
        )
    except voice.VoiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    audit.log("voice.transcribed", f"{len(result['text'])} characters", actor="user")
    return result


@app.post("/voice/speak")
def voice_speak(body: SpeakRequest) -> dict[str, Any]:
    try:
        clip = voice.synthesize(body.text, voice_id=body.voice_id, settings=body.settings)
    except voice.VoiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    audit.log("voice.spoken", f"{clip['characters']} characters", actor="system")
    return _speech_payload(clip)


@app.get("/voice/clip/{key}")
def voice_clip_audio(key: str) -> Response:
    try:
        return Response(voice.clip_bytes(key), media_type="audio/mpeg")
    except voice.VoiceUnavailable as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/voice/chat")
def voice_chat(
    body: VoiceChatRequest, x_radha_user: str | None = Header(default=None)
) -> dict[str, Any]:
    history = [
        {"role": turn["role"], "text": turn["text"]}
        for turn in repo.list_voice_turns(body.session_id, limit=10)
    ]
    try:
        result = voice.reply(
            body.message,
            session_id=body.session_id,
            history=history,
            user=users.verify(x_radha_user),
        )
    except voice.VoiceUnavailable as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result.get("speech") and (body.voice_id or body.settings):
        try:
            result["speech"] = voice.synthesize(
                result["text"],
                voice_id=body.voice_id,
                settings=voice.settings_for(result.get("emotion", "warm"), body.settings),
            )
        except voice.VoiceUnavailable:
            pass
    if result.get("speech"):
        result["audio"] = _speech_payload(result.pop("speech"))
    audit.log("voice.reply", f"{result['intent']}: {result['text'][:160]}", actor="radha")
    return result


@app.get("/voice/turns")
def voice_turns(session_id: str = "", limit: int = 50, all_sessions: bool = False) -> list[dict[str, Any]]:
    if all_sessions or not session_id:
        return repo.list_voice_turns(None, limit)
    return repo.list_voice_turns(session_id, limit)


@app.post("/voice/session/clear")
def voice_clear(session_id: str = "main") -> dict[str, Any]:
    cleared = repo.clear_voice_turns(session_id)
    audit.log("voice.session_cleared", f"{cleared} turns", actor="user")
    return {"ok": True, "cleared": cleared}


@app.get("/runs/{run_id}/narrate")
def narrate_run(run_id: str) -> dict[str, Any]:
    _meta(run_id)
    try:
        text = voice.summarise_run(run_id)
        clip = voice.synthesize(text)
    except voice.VoiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"text": text, "audio": _speech_payload(clip)}


# ----------------------------------------------------------------------------- vault


class VaultSync(BaseModel):
    runs: int = Field(default=25, ge=0, le=200)
    import_agents: bool = False


@app.get("/vault/status")
def vault_status() -> dict[str, Any]:
    return vault.status()


@app.get("/vault/notes")
def vault_notes() -> list[dict[str, Any]]:
    return vault.list_notes()


@app.get("/vault/note")
def vault_note(path: str) -> dict[str, Any]:
    try:
        return vault.read_note(path)
    except vault.VaultError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/vault/sync")
def vault_sync(body: VaultSync | None = None) -> dict[str, Any]:
    payload = body or VaultSync()
    try:
        result = vault.sync_all(runs=payload.runs, import_agents=payload.import_agents)
    except vault.VaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    audit.log(
        "vault.synced",
        f"{result['agents']} agents, {result['runs']} runs, {result['notes']} notes",
        actor="user",
    )
    return result


# ----------------------------------------------------------------------------- admin


class AdminLogin(BaseModel):
    key: str = Field(min_length=1)
    label: str = "admin"


class MaintenanceRequest(BaseModel):
    action: str = Field(min_length=1)


@app.post("/admin/bootstrap")
def admin_bootstrap() -> dict[str, Any]:
    key, created = admin_module.bootstrap_key()
    return {"key": key, "created": created, "configured": True}


@app.post("/admin/login")
def admin_login(body: AdminLogin) -> dict[str, Any]:
    try:
        return admin_module.login(body.key, body.label)
    except admin_module.AdminError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.post("/admin/logout")
def admin_logout(x_radha_admin: str | None = Header(default=None)) -> dict[str, Any]:
    return admin_module.logout(x_radha_admin)


@app.get("/admin/overview")
def admin_overview(x_radha_admin: str | None = Header(default=None)) -> dict[str, Any]:
    try:
        admin_module.require(x_radha_admin, "viewer")
    except admin_module.AdminError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return admin_module.overview()


@app.post("/admin/maintenance")
def admin_maintenance(
    body: MaintenanceRequest, x_radha_admin: str | None = Header(default=None)
) -> dict[str, Any]:
    try:
        return admin_module.maintenance(body.action, x_radha_admin)
    except admin_module.AdminError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.put("/admin/accessibility")
def admin_accessibility(
    body: SettingsUpdate, x_radha_admin: str | None = Header(default=None)
) -> dict[str, Any]:
    try:
        admin_module.require(x_radha_admin, "admin")
        return admin_module.set_accessibility(body.values)
    except admin_module.AdminError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


# ----------------------------------------------------------------------- packs


class PackAdoptIn(BaseModel):
    adopted: bool = True


class PackRunIn(BaseModel):
    brief: str = ""
    timeout: int = Field(60, ge=5, le=600)


@app.get("/packs")
def packs_list(refresh: bool = False) -> list[dict[str, Any]]:
    if refresh:
        packs.sync()
    else:
        packs.ensure_synced()
    return packs.list_packs()


@app.post("/packs/scan")
def packs_scan() -> dict[str, Any]:
    result = packs.sync()
    audit.log("packs.scanned", f"{result['count']} packs", actor="user")
    return result


@app.get("/packs/{slug}")
def packs_one(slug: str) -> dict[str, Any]:
    pack = repo.get_pack(slug)
    if pack is None:
        raise HTTPException(status_code=404, detail="unknown pack")
    return pack


@app.post("/packs/{slug}/adopt")
def packs_adopt(slug: str, body: PackAdoptIn) -> dict[str, Any]:
    try:
        if body.adopted:
            result = packs.adopt(slug)
        else:
            repo.set_pack_adopted(slug, False)
            result = {"slug": slug, "adopted": False}
    except packs.PackError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.log("packs.adopted" if body.adopted else "packs.released", slug, actor="user")
    return result


@app.get("/packs/{slug}/manifest")
def packs_manifest(slug: str) -> dict[str, Any]:
    try:
        return packs.manifest(slug)
    except packs.PackError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/packs/{slug}/run")
def packs_run(slug: str, body: PackRunIn) -> dict[str, Any]:
    try:
        return packs.run(slug, body.brief, timeout=body.timeout)
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except packs.PackError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ----------------------------------------------------------------- device & web


class DeviceOpenIn(BaseModel):
    name: str = ""


class DevicePathIn(BaseModel):
    path: str = ""


class DeviceCommandIn(BaseModel):
    command: str = ""


class SearchIn(BaseModel):
    query: str
    limit: int = Field(5, ge=1, le=10)


class FetchIn(BaseModel):
    url: str
    max_chars: int = Field(4000, ge=500, le=20000)


@app.get("/privileges")
def privileges_status() -> dict[str, Any]:
    return privileges.status()


@app.post("/privileges/mode")
def privileges_mode(mode: str) -> dict[str, Any]:
    if mode not in privileges.MODES:
        raise HTTPException(status_code=400, detail="mode must be off, read or control")
    privileges.set_mode(mode)
    audit.log("privileges.mode", mode, actor="user")
    return privileges.status()


@app.get("/device/info")
def device_info() -> dict[str, Any]:
    try:
        return {**privileges.info(), **privileges.status()}
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/device/processes")
def device_processes(limit: int = 15) -> dict[str, Any]:
    try:
        return {"processes": privileges.processes(max(1, min(limit, 100)))}
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/device/open-app")
def device_open_app(body: DeviceOpenIn) -> dict[str, Any]:
    try:
        result = privileges.open_app(body.name)
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    audit.log("device.open_app", body.name, actor="user")
    return result


@app.post("/device/open-path")
def device_open_path(body: DevicePathIn) -> dict[str, Any]:
    try:
        result = privileges.open_path(body.path)
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    audit.log("device.open_path", body.path, actor="user")
    return result


@app.post("/device/command")
def device_command(body: DeviceCommandIn) -> dict[str, Any]:
    try:
        result = privileges.run_command(body.command)
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    audit.log("device.command", body.command[:200], actor="user")
    return result


@app.post("/device/elevate")
def device_elevate() -> dict[str, Any]:
    try:
        result = privileges.elevate()
    except privileges.DevicePermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    audit.log("device.elevate", str(result), actor="user")
    return result


class ActionIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@app.post("/actions/run")
def actions_run(
    body: ActionIn, x_radha_user: str | None = Header(default=None)
) -> dict[str, Any]:
    """Do one imperative — open an app, a site or a folder."""
    outcome = action_runner.execute(body.text)
    user = users.verify(x_radha_user)
    if user and outcome is not None:
        twin.observe(
            user["id"],
            body.text,
            kind="command",
            intent="device_action" if outcome.get("ok") else "action_blocked",
        )
    if outcome is None:
        raise HTTPException(
            status_code=400,
            detail="I didn't find a command there. Try 'open browser', 'open notepad', "
                   "or start a lookup with 'search …'.",
        )
    return outcome


@app.get("/actions/status")
def actions_status() -> dict[str, Any]:
    return {
        "mode": privileges.mode(),
        "autonomy": config.autonomy_enabled(),
        "sites": sorted(action_runner.SITES),
        "apps": sorted(privileges.APPS),
    }


@app.get("/web/search")
def web_search(q: str, limit: int = 5) -> dict[str, Any]:
    result = web_tools.search(q, max(1, min(limit, 10)))
    audit.log("web.search", f"{q[:120]} ({len(result.get('results', []))})", actor="user")
    return result


@app.post("/web/search")
def web_search_post(body: SearchIn) -> dict[str, Any]:
    result = web_tools.search(body.query, body.limit)
    audit.log("web.search", f"{body.query[:120]} ({len(result.get('results', []))})", actor="user")
    return result


@app.post("/web/fetch")
def web_fetch(body: FetchIn) -> dict[str, Any]:
    return web_tools.fetch(body.url, body.max_chars)


@app.get("/web/status")
def web_status() -> dict[str, Any]:
    return {"enabled": config.web_enabled(), "voice_emotion": list(persona.EMOTIONS)}
