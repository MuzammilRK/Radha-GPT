"""The tools agents may call: files, calculator, records, calendar, email, LLM."""

from __future__ import annotations

import ast
import operator
import re
from typing import Any

from app import audit, llm, repo
from app.extraction import find_dates
from tools.registry import ToolDef, register


# --------------------------------------------------------------------- file reader


def _file_reader(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    name = args.get("filename")
    inputs = repo.list_inputs(run_id)
    if name:
        inputs = [item for item in inputs if item["filename"] == name]
    text = "\n\n".join(item["text"] for item in inputs if item["text"])
    return {
        "filenames": [item["filename"] for item in inputs],
        "text": text,
        "dates": sorted(find_dates(text)),
        "characters": len(text),
    }


# --------------------------------------------------------------------- calculator

_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        return _BINARY[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval_node(node.operand))
    raise ValueError("unsupported expression")


def _calculator(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    expression = str(args.get("expression", "")).strip()
    if not expression:
        return {"ok": False, "error": "no expression"}
    value = _eval_node(ast.parse(expression, mode="eval"))
    return {"ok": True, "expression": expression, "value": value}


# ------------------------------------------------------------------------ records


def _records(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    kind = str(args.get("kind", "student"))
    if action == "query":
        rows = repo.record_query(kind)
        return {"kind": kind, "rows": rows, "count": len(rows)}
    if action == "update":
        key = str(args.get("key", "")).strip()
        if not key:
            return {"ok": False, "error": "update needs a key"}
        record_id = repo.record_upsert(
            run_id, kind, key, dict(args.get("value", {})), 
        )
        audit.log(
            "tool.records.update",
            f"kind={kind} key={key}",
            run_id=run_id,
            actor="tool",
        )
        return {"ok": True, "id": record_id, "kind": kind, "key": key}
    return {"ok": False, "error": f"unknown records action {action}"}


# ----------------------------------------------------------------------- calendar


def _calendar(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    dates = [str(d) for d in args.get("dates", [])]
    if action == "find_slots":
        slots = [{"date": date, "slots": ["09:00", "11:00", "15:00"]} for date in dates]
        return {"ok": True, "slots": slots, "count": len(slots)}
    if action == "create_event":
        title = str(args.get("title", "Untitled"))
        events = [{"title": title, "date": date} for date in dates]
        audit.log("tool.calendar.create", f"{title} on {', '.join(dates)}", run_id=run_id, actor="tool")
        return {"ok": True, "created": events}
    return {"ok": False, "error": f"unknown calendar action {action}"}


# -------------------------------------------------------------------------- email


def _email(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    to_addr = str(args.get("to", "")).strip()
    subject = str(args.get("subject", "")).strip()
    body = str(args.get("body", ""))
    if action == "draft":
        return {"ok": True, "status": "draft", "to": to_addr, "subject": subject, "body": body}
    if action == "send":
        outbox_id = repo.add_outbox(run_id, to_addr, subject, body, status="sent")
        audit.log("tool.email.sent", f"to={to_addr} subject={subject}", run_id=run_id, actor="tool")
        return {"ok": True, "status": "sent", "outbox_id": outbox_id, "to": to_addr}
    if action == "outbox":
        return {"ok": True, "messages": repo.list_outbox(run_id)}
    return {"ok": False, "error": f"unknown email action {action}"}


# ---------------------------------------------------------------------- llm tools


def _llm(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    prompt = str(args.get("prompt", ""))
    system = str(args.get("system", "You are a careful assistant. Answer concisely."))
    if not llm.available():
        return {"ok": False, "error": "offline", "text": ""}
    try:
        return {"ok": True, "text": llm.complete(system, prompt)}
    except llm.LLMUnavailable as exc:
        return {"ok": False, "error": str(exc), "text": ""}


def _vision(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    """Image understanding. Without a vision model the app flags the field instead."""
    return {
        "ok": False,
        "error": "no vision model configured",
        "text": "",
        "note": "Set OPENAI_API_KEY and RADHA_VISION_MODEL to extract image text.",
    }


def _speak(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    """Voice the result through ElevenLabs so a run can be heard, not just read."""
    from app import voice

    text = str(args.get("text", "")).strip()
    if not text:
        return {"ok": False, "error": "nothing to say"}
    if not voice.available():
        return {"ok": False, "error": "voice is not configured", "text": text}
    try:
        clip = voice.synthesize(text[:1200])
    except voice.VoiceUnavailable as exc:
        return {"ok": False, "error": str(exc), "text": text}
    audit.log("tool.voice.speak", f"{clip['characters']} characters", run_id=run_id, actor="tool")
    return {
        "ok": True,
        "text": clip["spoken"],
        "characters": clip["characters"],
        "audio_key": clip["key"],
    }


def register_builtins() -> None:
    register(
        ToolDef(
            name="file_reader",
            description="Read the text of this run's uploaded files.",
            handler=_file_reader,
            actions=("read",),
        )
    )
    register(
        ToolDef(
            name="calculator",
            description="Evaluate a safe arithmetic expression.",
            handler=_calculator,
            actions=("evaluate",),
        )
    )
    register(
        ToolDef(
            name="records",
            description="Query or update records stored in SQLite.",
            handler=_records,
            actions=("query", "update"),
            sensitive_actions={"update"},
        )
    )
    register(
        ToolDef(
            name="calendar",
            description="Find free slots or create calendar entries.",
            handler=_calendar,
            actions=("find_slots", "create_event"),
            sensitive_actions={"create_event"},
        )
    )
    register(
        ToolDef(
            name="email",
            description="Draft or send an email through the email connector.",
            handler=_email,
            actions=("draft", "send", "outbox"),
            sensitive_actions={"send"},
        )
    )
    register(
        ToolDef(
            name="llm",
            description="Ask the language model to rewrite or summarize text.",
            handler=_llm,
            actions=("generate",),
        )
    )
    register(
        ToolDef(
            name="vision",
            description="Read the content of an uploaded image.",
            handler=_vision,
            actions=("describe",),
        )
    )
    register(
        ToolDef(
            name="speak",
            description="Speak a result out loud through the ElevenLabs voice.",
            handler=_speak,
            actions=("say",),
        )
    )


register_builtins()
