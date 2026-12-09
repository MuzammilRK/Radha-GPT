"""The LangGraph workflow: plan -> execute -> verify -> recover -> finalize."""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, StateGraph

from app import coordinator


class PipelineState(TypedDict, total=False):
    run_id: str
    phase: str


def _plan(state: PipelineState) -> dict:
    return {"phase": coordinator.phase_plan(state["run_id"])}


def _execute(state: PipelineState) -> dict:
    return {"phase": coordinator.phase_execute(state["run_id"])}


def _verify(state: PipelineState) -> dict:
    return {"phase": coordinator.phase_verify(state["run_id"])}


def _recover(state: PipelineState) -> dict:
    return {"phase": coordinator.phase_recover(state["run_id"])}


def _finalize(state: PipelineState) -> dict:
    return {"phase": coordinator.phase_finalize(state["run_id"])}


def _after_plan(state: PipelineState) -> str:
    return "execute" if state.get("phase") == "ok" else "end"


def _after_execute(state: PipelineState) -> str:
    phase = state.get("phase")
    if phase == "awaiting_approval":
        return "end"
    if phase == "blocked":
        return "finalize"
    return "verify"


def _after_verify(state: PipelineState) -> str:
    return "recover" if coordinator.has_failures(state["run_id"]) else "finalize"


def _after_recover(state: PipelineState) -> str:
    return "execute" if state.get("phase") == "retry" else "finalize"


def build():
    workflow = StateGraph(PipelineState)
    workflow.add_node("plan", _plan)
    workflow.add_node("execute", _execute)
    workflow.add_node("verify", _verify)
    workflow.add_node("recover", _recover)
    workflow.add_node("finalize", _finalize)
    workflow.set_entry_point("plan")
    workflow.add_conditional_edges("plan", _after_plan, {"execute": "execute", "end": END})
    workflow.add_conditional_edges(
        "execute", _after_execute, {"verify": "verify", "finalize": "finalize", "end": END}
    )
    workflow.add_conditional_edges(
        "verify", _after_verify, {"recover": "recover", "finalize": "finalize"}
    )
    workflow.add_conditional_edges(
        "recover", _after_recover, {"execute": "execute", "finalize": "finalize"}
    )
    workflow.add_edge("finalize", END)
    return workflow.compile()


_COMPILED = None


def run_pipeline(run_id: str) -> None:
    global _COMPILED
    if _COMPILED is None:
        _COMPILED = build()
    _COMPILED.invoke({"run_id": run_id, "phase": ""}, config={"recursion_limit": 100})
