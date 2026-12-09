"""Run coordinator: scheduler, executor, verifier and recovery in one place.

The LangGraph pipeline in ``app.graph`` calls these phase methods. State lives
in SQLite, so an approval can pause a run and the same phases resume it later.
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from agents import registry as agent_registry
from agents import runner_for
from agents.base import AgentContext
from app import audit, config, recovery, repo, router
from app import planner as planner_module
from app import preferences, verifier
from app.extraction import extract_all
from schemas.models import ExtractedData, RunState, Task, TaskGraph
from tools import ApprovalRequired, ToolPermissionError

_RUN_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class AgentTimeout(RuntimeError):
    pass


def _run_lock(run_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _RUN_LOCKS.setdefault(run_id, threading.Lock())


def load_state(run_id: str) -> RunState:
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(f"unknown run {run_id}")
    aggregated = [item for item in repo.list_inputs(run_id) if item["kind"] == "aggregate"]
    extracted = (
        ExtractedData(**aggregated[-1]["extracted"])
        if aggregated and aggregated[-1]["extracted"]
        else ExtractedData(summary=run["goal"])
    )
    return RunState(
        run_id=run_id,
        goal=run["goal"],
        status=run["status"],
        extracted=extracted,
        clarification=run["clarification"],
        graph=repo.load_graph(run_id),
        retry_limit=run["retry_limit"],
    )


def has_failures(run_id: str) -> bool:
    return any(task.status == "failed" for task in repo.list_tasks(run_id))


# ------------------------------------------------------------------------ planning


def prepare(run_id: str) -> str:
    """Extract inputs and produce a plan. Returns a phase name."""
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(f"unknown run {run_id}")

    repo.set_run_status(run_id, "planning")
    extracted = extract_all(run_id, run["goal"])
    repo.save_extracted_state(run_id, extracted)
    audit.log(
        "input.extracted",
        f"{len(extracted.fields)} fields, {len(extracted.passages)} passages, "
        f"{len(extracted.unclear)} unclear",
        run_id,
    )

    if extracted.unclear:
        message = "\n".join(dict.fromkeys(extracted.unclear))
        repo.update_run(run_id, clarification=message)
        repo.set_run_status(run_id, "draft")
        audit.log("input.clarification", message, run_id)
        return "needs_input"

    repo.update_run(run_id, clarification=None)
    prefs = repo.approved_preferences()
    spec = router.route("plan.create")
    graph: TaskGraph | None = None
    if spec and runner_for(spec.name):
        state = load_state(run_id)
        plan_task = Task(
            id="plan",
            description="Create the task plan",
            capability="plan.create",
            input={"preferences": prefs},
        )
        ctx = AgentContext(spec=spec, state=state, run_id=run_id)
        try:
            result = _call_with_timeout(
                runner_for(spec.name), (plan_task, state, ctx), spec.timeout_seconds
            )
            graph = TaskGraph(**result)
            audit.log("plan.routed", f"{spec.name} v{spec.version}", run_id)
        except Exception as exc:  # noqa: BLE001 - planner fallback is deliberate
            audit.log("plan.fallback", str(exc)[:300], run_id)
            graph = None

    if graph is None or not graph.tasks:
        graph = planner_module.build_plan(
            run["goal"], extracted, agent_registry.capabilities(), prefs
        )

    repo.save_graph(run_id, graph)
    audit.log(
        "plan.created",
        f"{len(graph.tasks)} tasks: {', '.join(t.id for t in graph.tasks)}",
        run_id,
    )
    repo.set_run_status(run_id, "awaiting_plan_approval")
    return "awaiting_plan_approval"


def _ensure_extraction(run_id: str) -> None:
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(f"unknown run {run_id}")
    aggregated = [item for item in repo.list_inputs(run_id) if item["kind"] == "aggregate"]
    if aggregated:
        return
    extracted = extract_all(run_id, run["goal"])
    repo.save_extracted_state(run_id, extracted)
    if extracted.unclear:
        repo.update_run(run_id, clarification="\n".join(dict.fromkeys(extracted.unclear)))
    audit.log("input.extracted", "extraction created for an approved plan", run_id)


def phase_plan(run_id: str) -> str:
    graph = repo.load_graph(run_id)
    if graph.tasks:
        _ensure_extraction(run_id)
        return "ok"
    return prepare(run_id)


def approve_plan(run_id: str, graph: TaskGraph | None = None) -> None:
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(f"unknown run {run_id}")
    if graph is not None:
        repo.save_graph(run_id, graph)
    elif not repo.load_graph(run_id).tasks:
        raise ValueError("this run has no plan yet")
    repo.update_run(run_id, clarification=None)
    audit.log("plan.approved", f"run {run_id}", run_id)
    repo.set_run_status(run_id, "running")
    start(run_id)


def start(run_id: str) -> None:
    thread = threading.Thread(target=_run_pipeline_guarded, args=(run_id,), daemon=True)
    thread.start()


def _run_pipeline_guarded(run_id: str) -> None:
    lock = _run_lock(run_id)
    if not lock.acquire(blocking=False):
        return  # a pipeline for this run is already active
    try:
        from app.graph import run_pipeline

        run_pipeline(run_id)
    except Exception as exc:  # noqa: BLE001 - surface the failure in the audit log
        audit.log("run.error", f"{type(exc).__name__}: {exc}"[:500], run_id)
        repo.set_run_status(run_id, "failed")
    finally:
        lock.release()
        # Mirror the finished run into the Obsidian vault. A vault problem must
        # never change the outcome of a run, so failures are swallowed here.
        try:
            from app import vault

            run = repo.get_run(run_id)
            if run and run["status"] in {"completed", "failed", "blocked", "cancelled"}:
                vault.write_run(run_id)
                vault.write_index()
        except Exception:  # noqa: BLE001 - mirroring is best effort
            pass


# ---------------------------------------------------------------------- execution


def _call_with_timeout(runner, args: tuple, timeout: float):
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(runner, *args)
    try:
        result = future.result(timeout=timeout)
    except FutureTimeout as exc:
        pool.shutdown(wait=False, cancel_futures=True)
        raise AgentTimeout(f"agent timed out after {timeout}s") from exc
    pool.shutdown(wait=True)
    return result


def _attempt(run_id: str, task: Task, state: RunState, spec) -> tuple[dict, list[str]]:
    runner = runner_for(spec.name)
    if runner is None:
        raise ToolPermissionError(f"no implementation registered for agent '{spec.name}'")
    approved = repo.task_approved_actions(run_id, task.id)
    ctx = AgentContext(spec=spec, state=state, run_id=run_id, approved_actions=approved)
    output = _call_with_timeout(runner, (task, state, ctx), spec.timeout_seconds)
    return output, ctx.used


def _execute_task(run_id: str, task_id: str) -> None:
    graph = repo.load_graph(run_id)
    task = graph.task(task_id)
    if task is None or task.status not in ("pending", "ready"):
        return
    state = load_state(run_id)
    run = repo.get_run(run_id)
    if run is None:
        return

    spec = router.route(task.capability)
    if spec is None:
        task.status = "failed"
        task.error = f"no enabled agent offers capability '{task.capability}'"
        task.failure_kind = "tool_error"
        repo.update_task(run_id, task)
        audit.log("task.failed", f"{task.id}: {task.error}", run_id)
        return

    task.agent = spec.name
    task.agent_version = spec.version
    task.attempts += 1
    task.status = "running"
    task.input = {
        **task.input,
        "upstream": {
            other.id: other.output
            for other in graph.tasks
            if other.output is not None and other.id != task.id
        },
    }
    repo.update_task(run_id, task)
    audit.log(
        "task.started",
        f"{task.id} -> {spec.name} v{spec.version} (attempt {task.attempts})",
        run_id,
    )

    attempts: list = [spec]
    fallback = router.fallback_for(spec)
    if fallback is not None:
        attempts.append(fallback)

    last_error: Exception | None = None
    for current in attempts:
        if current is not spec:
            audit.log(
                "task.fallback",
                f"{spec.name} failed ({last_error}); trying {current.name}",
                run_id,
            )
            task.agent = current.name
            task.agent_version = current.version
            repo.update_task(run_id, task)
        try:
            output, used = _attempt(run_id, task, state, current)
        except ApprovalRequired as gate:
            approval_id = repo.create_approval(
                run_id,
                task.id,
                gate.agent,
                gate.action,
                {**gate.payload, "task": task.id, "task_description": task.description},
            )
            task.status = "awaiting_approval"
            task.error = gate.summary
            repo.update_task(run_id, task)
            audit.log(
                "approval.requested",
                f"{gate.summary} (approval {approval_id})",
                run_id,
            )
            repo.set_run_status(run_id, "awaiting_approval")
            return
        except AgentTimeout as exc:
            last_error = exc
            continue
        except ToolPermissionError as exc:
            task.failure_kind = "tool_error"
            last_error = exc
            continue
        except Exception as exc:  # noqa: BLE001 - any agent error becomes a failed task
            last_error = exc
            continue
        else:
            task.output = output
            task.tools_used = used
            task.error = None
            task.failure_kind = None
            if _should_inject(run, task):
                task.output = _corrupt(output)
                task.failure_kind = "wrong_output"
                audit.log("demo.fault_injected", f"{task.id} produced wrong output", run_id)
            repo.update_task(run_id, task)
            audit.log(
                "task.output",
                f"{task.id} returned {len(json.dumps(output, default=str))} characters",
                run_id,
            )
            return

    task.status = "failed"
    task.error = f"{type(last_error).__name__}: {last_error}" if last_error else "agent failed"
    if task.failure_kind is None:
        task.failure_kind = recovery.classify(task)
    repo.update_task(run_id, task)
    audit.log("task.failed", f"{task.id}: {task.error}", run_id)


def _should_inject(run: dict, task: Task) -> bool:
    marker = (run.get("inject_failure") or "").strip()
    if not marker or task.attempts != 1:
        return False
    if task.capability in {"plan.create", "input.extract", "result.verify", "run.recover"}:
        return False
    if marker == "any":
        return True
    if marker.startswith("capability:"):
        return task.capability == marker.split(":", 1)[1]
    if marker.startswith("task:"):
        return task.id == marker.split(":", 1)[1]
    return marker in {task.id, task.capability}


def _corrupt(output: dict) -> dict:
    data = json.loads(json.dumps(output, default=str))

    def walk(value):
        if isinstance(value, str):
            return re.sub(r"\d{4}-\d{2}-\d{2}", "1999-01-01", value)
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value

    data = walk(data)
    data["_injected"] = "wrong_output"
    return data


def phase_execute(run_id: str) -> str:
    while True:
        run = repo.get_run(run_id)
        if run is None or run["status"] == "cancelled":
            return "blocked"
        graph = repo.load_graph(run_id)
        if any(task.status == "awaiting_approval" for task in graph.tasks):
            repo.set_run_status(run_id, "awaiting_approval")
            return "awaiting_approval"

        ready: list[Task] = []
        for task in graph.tasks:
            if task.status not in ("pending", "ready"):
                continue
            deps = [graph.task(dep) for dep in task.depends_on]
            if all(dep is not None and dep.status == "passed" for dep in deps):
                ready.append(task)

        if not ready:
            return "ok"

        if len(ready) == 1:
            _execute_task(run_id, ready[0].id)
        else:
            workers = min(len(ready), config.max_parallel_tasks())
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(lambda item: _execute_task(run_id, item.id), ready))

        # A dependency only releases its dependents once it is verified, so
        # verify finished tasks before looking for the next ready batch.
        state = load_state(run_id)
        for task in repo.list_tasks(run_id):
            if task.status == "running" and task.output is not None:
                _verify_one(run_id, state, task)

        if any(task.status == "awaiting_approval" for task in repo.list_tasks(run_id)):
            repo.set_run_status(run_id, "awaiting_approval")
            return "awaiting_approval"


# --------------------------------------------------------------------- verification


def _verify_one(run_id: str, state: RunState, task: Task):
    spec = agent_registry.get(task.agent) if task.agent else None
    evidence = verifier.verify_task(task, state, spec)
    repo.save_evidence(run_id, evidence, attempt=task.attempts)
    task.status = evidence.verdict
    if evidence.verdict == "passed":
        task.error = None
    else:
        task.error = evidence.reason
        if task.failure_kind is None:
            task.failure_kind = "wrong_output"
    repo.update_task(run_id, task)
    audit.log(f"task.{evidence.verdict}", f"{task.id}: {evidence.reason}", run_id)
    return evidence


def phase_verify(run_id: str) -> str:
    state = load_state(run_id)
    repo.set_run_status(run_id, "verifying")
    for task in repo.list_tasks(run_id):
        if task.status != "running" or task.output is None:
            continue
        _verify_one(run_id, state, task)
    return "ok"


# ------------------------------------------------------------------------- recovery


def phase_recover(run_id: str) -> str:
    graph = repo.load_graph(run_id)
    run = repo.get_run(run_id)
    if run is None:
        return "gave_up"
    failed = [task for task in graph.tasks if task.status == "failed"]
    if not failed:
        return "ok"

    limit = int(run["retry_limit"])
    attemptable = [task for task in failed if task.attempts <= limit]
    if not attemptable:
        audit.log(
            "recovery.exhausted",
            f"{len(failed)} task(s) failed after the retry limit of {limit}",
            run_id,
        )
        return "gave_up"

    rerun = recovery.rerun_set(graph, [task.id for task in attemptable])
    full_replan = len(graph.tasks)
    skipped = full_replan - len(rerun)
    repo.set_run_status(run_id, "recovering")
    audit.log("recovery.started", f"{len(attemptable)} failed task(s)", run_id)
    for task in attemptable:
        audit.log(
            "task.retry",
            f"{task.id} classified as {recovery.classify(task)}; {recovery.advice(recovery.classify(task))}",
            run_id,
        )
    audit.log(
        "recovery.rerun",
        json.dumps({"rerun": sorted(rerun), "skipped": skipped, "full_replan": full_replan}),
        run_id,
    )
    for task_id in rerun:
        task = graph.task(task_id)
        if task is None or task.status in ("passed", "awaiting_approval"):
            continue
        task.status = "pending"
        task.output = None
        task.error = None
        task.failure_kind = None
        repo.update_task(run_id, task)
    return "retry"


# ------------------------------------------------------------------------ finalize


def phase_finalize(run_id: str) -> str:
    graph = repo.load_graph(run_id)
    state = load_state(run_id)
    agents_used = {task.agent: task.agent_version for task in graph.tasks if task.agent}
    repo.update_run(run_id, agent_versions=agents_used)

    unresolved = [
        task
        for task in graph.tasks
        if task.status in ("failed", "cancelled", "awaiting_approval", "pending", "ready", "running")
    ]
    if unresolved:
        for task in graph.tasks:
            if task.status in ("pending", "ready"):
                task.status = "skipped"
                repo.update_task(run_id, task)
        reason = "; ".join(f"{task.id}: {task.error or task.status}" for task in unresolved[:3])
        question = (
            "Some tasks could not be verified. "
            + reason
            + "\n\nWhat would you like to do: retry the failed tasks, change the input, or cancel this run?"
        )
        repo.update_run(run_id, clarification=question)
        audit.log("run.blocked", reason, run_id)
        repo.set_run_status(run_id, "blocked")
        return "blocked"

    recovered = repo.list_audit(run_id=run_id, event="recovery.rerun", limit=1)
    repo.update_run(run_id, clarification=None)
    audit.log("run.completed", f"{len(graph.tasks)} tasks verified", run_id)
    repo.set_run_status(run_id, "completed")
    if recovered:
        audit.log("recovery.succeeded", "the re-run tasks passed verification", run_id)
    preferences.suggest_from_run(run_id, state)
    return "completed"


# ------------------------------------------------------------------- user actions


def decide_approval(approval_id: int, decision: str) -> dict:
    approval = repo.get_approval(approval_id)
    if approval is None:
        raise KeyError(f"unknown approval {approval_id}")
    if approval.decision != "pending":
        return {"ok": False, "reason": "already decided"}
    if decision not in ("approved", "denied"):
        raise ValueError("decision must be approved or denied")

    repo.decide_approval(approval_id, decision)
    audit.log(f"approval.{decision}", f"approval {approval_id} by user", approval.run_id, actor="user")
    run_id = approval.run_id
    graph = repo.load_graph(run_id)
    task = graph.task(approval.task_id) if approval.task_id else None

    if decision == "approved":
        if task is not None:
            task.status = "pending"
            task.error = None
            repo.update_task(run_id, task)
        repo.set_run_status(run_id, "running")
        start(run_id)
        return {"ok": True, "decision": decision}

    if task is not None:
        task.status = "cancelled"
        task.error = "denied by the user"
        repo.update_task(run_id, task)
        for dependent in graph.dependents_of(task.id):
            child = graph.task(dependent)
            if child is not None and child.status not in ("passed", "failed"):
                child.status = "cancelled"
                child.error = "a dependency was denied"
                repo.update_task(run_id, child)
    repo.set_run_status(run_id, "running")
    start(run_id)
    return {"ok": True, "decision": decision}


def retry_run(run_id: str, extra_retries: int = 2) -> None:
    run = repo.get_run(run_id)
    if run is None:
        raise KeyError(f"unknown run {run_id}")
    repo.update_run(
        run_id,
        retry_limit=int(run["retry_limit"]) + max(1, extra_retries),
        clarification=None,
    )
    graph = repo.load_graph(run_id)
    failed = [task for task in graph.tasks if task.status in ("failed", "cancelled", "skipped")]
    rerun = recovery.rerun_set(graph, [task.id for task in failed])
    for task_id in rerun:
        task = graph.task(task_id)
        if task is None:
            continue
        task.status = "pending"
        task.output = None
        task.error = None
        task.failure_kind = None
        repo.update_task(run_id, task)
    audit.log("run.retried", f"{len(rerun)} task(s) reset by the user", run_id, actor="user")
    repo.set_run_status(run_id, "running")
    start(run_id)
