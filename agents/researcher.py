"""Researcher agent: search the internet and answer with sources.

The agent never invents a result. It asks the ``web`` tool for search results,
reads the top page as text, and (only when a model is configured) asks the LLM
to summarise those passages. Offline, it returns the ranked extracts plus a
plain answer built from the snippets, so the output is still checkable.
"""

from __future__ import annotations

import re
from typing import Any

from agents.base import AgentContext
from app import llm
from schemas.models import RunState, Task


def _query(task: Task, state: RunState) -> str:
    for key in ("query", "brief", "question", "topic"):
        value = task.input.get(key)
        if value:
            return str(value)
    text = re.sub(
        r"^(?:please\s+)?(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|find|research|google)\s+",
        "",
        state.goal.strip(),
        flags=re.I,
    )
    return text.strip() or state.goal.strip()


def _offline_answer(query: str, results: list[dict[str, Any]]) -> str:
    if not results:
        return f"I couldn't find anything reliable for “{query}”."
    lines = [f"Here is what I found for “{query}”."]
    for item in results[:3]:
        snippet = (item.get("snippet") or "").strip()
        if snippet:
            lines.append(f"{item.get('title', 'Source')}: {snippet[:220]}")
    return " ".join(lines)


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    query = _query(task, state)
    limit = int(task.input.get("limit", 5) or 5)
    search = ctx.tool("web", "search", query=query, limit=limit)
    if not search.get("ok"):
        return {
            "query": query,
            "ok": False,
            "error": search.get("error", "the search provider returned nothing"),
            "results": [],
            "sources": [],
            "answer": f"I couldn't search for “{query}” right now.",
        }

    results = search.get("results", [])
    passages: list[str] = []
    page = {}
    if results and results[0].get("url"):
        try:
            page = ctx.tool("web", "fetch", url=results[0]["url"], max_chars=3000)
        except Exception:  # noqa: BLE001 - a blocked page must not fail the task
            page = {}
    if page.get("ok") and page.get("text"):
        passages.append(page["text"][:2200])
    for item in results:
        snippet = (item.get("snippet") or "").strip()
        if snippet:
            passages.append(f"{item.get('title', '')}: {snippet}")

    answer = ""
    if llm.available() and passages:
        try:
            answer = llm.complete(
                "You are a careful research assistant. Answer the question in at most four "
                "sentences using only the provided passages. If they do not contain the answer, "
                "say so. Do not add facts that are not in the passages.",
                f"Question: {query}\n\nPassages:\n" + "\n\n".join(passages)[:6000],
                temperature=0.2,
            ).strip()
        except llm.LLMUnavailable:
            answer = ""
    if not answer:
        answer = _offline_answer(query, results)

    return {
        "query": query,
        "ok": True,
        "provider": search.get("provider", ""),
        "answer": answer,
        "results": results,
        "sources": [item.get("url", "") for item in results if item.get("url")],
        "read_page": page.get("url", ""),
        "characters": sum(len(item) for item in passages),
        "checked_at": search.get("provider", ""),
    }
