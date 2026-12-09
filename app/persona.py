"""RADHA's conversation: small talk, memory, tools, and an emotional register.

This is the layer that makes the assistant feel like a presence rather than a
query box. It is deliberately deterministic first — greetings, status, system
checks and web lookups work with no model and no network — and only *then*
hands the turn to an LLM for free-form conversation when one is configured.

Three ideas keep it human:

* **Timing and memory.** Greetings follow the clock; a name the user gives is
  remembered and used sparingly, the way a person would.
* **Emotion.** Every reply carries a register (calm, warm, playful, focused,
  empathetic) which the voice layer maps to ElevenLabs settings. The words and
  the delivery agree with each other.
* **Small talk with substance.** Questions about the day, the assistant itself,
  jokes and thanks all get real answers, not "as an AI language model".
"""

from __future__ import annotations

import random
import re
from datetime import datetime
from typing import Any

from app import actions, config, llm, privileges, repo, survey, twin, users, vapi
from tools import system as web_tools

EMOTIONS: dict[str, dict[str, Any]] = {
    "calm": {"stability": 0.66, "style": 0.12, "speed": 0.98, "label": "calm"},
    "warm": {"stability": 0.46, "style": 0.34, "speed": 1.0, "label": "warm"},
    "playful": {"stability": 0.30, "style": 0.62, "speed": 1.05, "label": "playful"},
    "focused": {"stability": 0.55, "style": 0.18, "speed": 1.0, "label": "focused"},
    "empathetic": {"stability": 0.62, "style": 0.40, "speed": 0.94, "label": "gentle"},
    "excited": {"stability": 0.28, "style": 0.72, "speed": 1.10, "label": "excited"},
    "serious": {"stability": 0.74, "style": 0.08, "speed": 0.95, "label": "serious"},
}

PERSONA = (
    "You are RADHA, a composed, quietly warm assistant with a dry sense of humour. "
    "You are speaking out loud, so answer in short natural sentences with contractions. "
    "Never use markdown, bullet points, emoji, headings or code. "
    "Lead with the answer, add one useful detail, then often a brief question or offer. "
    "Stay under seventy words unless the user asks for detail. "
    "Use only the facts in the context block; if you do not know something, say so plainly. "
    "Never say you are a language model. You are RADHA."
)

def _name() -> str:
    return str(repo.get_settings().get("voice_user_name", "") or "").strip()


def _display_name(user: dict[str, Any] | None) -> str:
    """Who the user asked to be called: account name first, survey second."""
    if not user:
        return _name()
    traits = user.get("traits") or {}
    return str(traits.get("address_as") or user.get("display_name") or "").strip()


def remember_name(name: str, user: dict[str, Any] | None = None) -> None:
    repo.set_setting("voice_user_name", name[:40])
    if user:
        users.set_display_name(user["id"], name)


def _greeting() -> str:
    hour = datetime.now().hour
    if hour < 5:
        return "Still up?"
    if hour < 12:
        return "Morning"
    if hour < 17:
        return "Afternoon"
    if hour < 22:
        return "Evening"
    return "Late one"


def _snapshot() -> dict[str, Any]:
    runs = repo.list_runs(6)
    pending = repo.list_approvals(pending_only=True)
    agents = repo.list_agents()
    return {
        "runs": [
            {"id": run["id"], "goal": run["goal"][:160], "status": run["status"]}
            for run in runs
        ],
        "pending_approvals": [
            {"id": item["id"], "agent": item["agent"], "action": item["action"], "run_id": item["run_id"]}
            for item in pending
        ],
        "agents": [{"name": spec.name, "status": spec.status} for spec in agents],
        "voice_engine": "ElevenLabs" if config.elevenlabs_api_key() else "text only",
        "device_mode": privileges.mode(),
        "device_elevated": privileges.is_elevated(),
        "web": config.web_enabled(),
    }


def detect_emotion(message: str, base: str = "warm") -> str:
    text = (message or "").lower()
    if re.search(r"\b(sorry|sad|tired|exhausted|frustrat|angry|worried|anxious|stressed)\b", text):
        return "empathetic"
    if re.search(r"\b(thanks|thank you|please|kind)\b", text):
        return "warm"
    if re.search(r"(haha|lol|joke|fun|funny|yay|awesome|great|amazing|love)", text) or "!" in text:
        return "playful"
    if re.search(r"(excited|can't wait|finally|hooray)", text):
        return "excited"
    if re.search(r"(urgent|critical|important|must|deadline)", text):
        return "serious"
    if re.search(r"\b(status|error|failed|check|report|analyse|analyze)\b", text):
        return "focused"
    return base if base in EMOTIONS else "warm"


# ------------------------------------------------------------------- small talk

_JOKES = [
    "A SQL query walks into a bar, sees two tables and asks, may I join you?",
    "I told my computer I needed a break, and it said, no problem, I'll go to sleep.",
    "There are two hard problems in computing: cache invalidation, naming things, and off-by-one errors.",
    "I would tell you a UDP joke, but you might not get it.",
]

_SMALL_TALK = {
    "how_are_you": [
        "I'm good, and genuinely glad you asked. Everything's running quietly in the background. How's your day going?",
        "Running well — the queue's calm and nothing's on fire. What about you?",
    ],
    "who": [
        "I'm RADHA — a small operations team that happens to live in one window. I plan work, run it through specialist agents, and check the result before I hand it over.",
    ],
    "thanks": [
        "Any time. That's what I'm here for.",
        "Of course. Say the word if you want me to take the next step.",
    ],
    "goodbye": [
        "I'll be here. Call me when you need something.",
        "Take care. I'll keep an eye on things.",
    ],
    "compliment": [
        "That's kind of you. I'll try to keep earning it.",
        "Thank you — I'll take that as permission to keep being nosy about your runs.",
    ],
}

_FOLLOW_UPS = [
    "Anything else on your mind?",
    "Want me to dig into that?",
    "Should I take the next step?",
]


# ------------------------------------------------------------------ device / web


def _device_summary(info: dict[str, Any]) -> str:
    memory = info.get("memory") or {}
    disk = info.get("disk") or {}
    battery = info.get("battery") or {}
    parts = [f"You're on {info.get('hostname', 'this machine')}."]
    if info.get("cpu_count"):
        parts.append(f"{info['cpu_count']} cores.")
    if memory.get("percent") is not None:
        parts.append(f"Memory's at {memory['percent']:.0f} percent.")
    if disk.get("free"):
        parts.append(f"{disk['free'] / 1024 ** 3:.0f} gigabytes free on disk.")
    if battery.get("percent") is not None:
        parts.append(f"Battery's at {battery['percent']:.0f} percent.")
    if info.get("elevated"):
        parts.append("And I'm running with administrator rights.")
    return " ".join(parts)


def _clean_snippet(value: str, limit: int = 240) -> str:
    """Search snippets often start with a page's navigation; keep the prose."""
    text = re.sub(r"\s+", " ", value or "").strip()
    text = re.sub(r"^(?:#+\s*)?(?:overview|home|menu|skip to content)\s*", "", text, flags=re.I)
    if len(text) > limit:
        cut = text[:limit]
        boundary = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = cut[: boundary + 1] if boundary > 60 else cut.rstrip() + "…"
    return text


def _speakable_results(query: str, results: list[dict[str, Any]]) -> str:
    if not results:
        return f"I looked, but I couldn't find anything solid on {query}."
    top = results[0]
    snippet = _clean_snippet(top.get("snippet") or "")
    lead = f"Here's the short version on {query}. "
    if snippet:
        sentence = lead + snippet
    else:
        sentence = lead + f"The top result is {top.get('title', 'a page')}."
    if len(results) > 1:
        sentence += " I can read you the next source if you want."
    return sentence


def _try_search(query: str) -> tuple[str | None, list[str]]:
    if not config.web_enabled():
        return "Web access is switched off right now, so I can't look that up.", []
    result = web_tools.search(query, 4)
    if not result.get("ok"):
        return f"I couldn't reach the internet just now — {result.get('error', 'no response')}.", []
    return _speakable_results(query, result.get("results", [])), [
        item.get("url", "") for item in result.get("results", []) if item.get("url")
    ]


# --------------------------------------------------------------- deterministic


def _answer(message: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    text = message.strip()
    lower = text.lower()
    name = _display_name(user)
    snapshot = _snapshot()
    latest = snapshot["runs"][0] if snapshot["runs"] else None

    # Remembering a name.
    match = re.search(r"(?:call me|my name is|i am|i'm)\s+([A-Za-z][A-Za-z .'-]{1,30})", text, re.I)
    if match and not re.search(r"\b(not|fine|good|okay|ok|tired|busy)\b", match.group(1), re.I):
        remember_name(match.group(1).strip().title(), user)
        return {
            "text": f"Noted — I'll call you {match.group(1).strip().title()}. What are we working on?",
            "intent": "memory",
            "emotion": "warm",
        }

    # "search / look up / google …" beats the topic keywords below.
    query = actions.search_query(text, explicit=True)
    if query:
        answer, sources = _try_search(query)
        return {"text": answer, "intent": "web_search", "emotion": "focused", "sources": sources}

    if re.search(r"\bweather\b", lower):
        place = re.search(r"weather (?:in|at|for) ([A-Za-z ,.'-]+)", text, re.I)
        query = f"weather {place.group(1).strip()}" if place else "weather today"
        answer, sources = _try_search(query)
        return {"text": answer, "intent": "weather", "emotion": "calm", "sources": sources}

    if re.search(r"\b(news|headlines|what'?s happening in the world)\b", lower):
        answer, sources = _try_search("top news today")
        return {"text": answer, "intent": "news", "emotion": "focused", "sources": sources}

    # Device questions.
    if re.search(r"\b(battery|power level|charge)\b", lower):
        info = privileges.info()
        battery = info.get("battery") or {}
        if battery.get("percent") is None:
            return {"text": "I can't read a battery on this machine.", "intent": "device", "emotion": "calm"}
        state = "plugged in" if battery.get("plugged") else "on battery"
        return {
            "text": f"Battery's at {battery['percent']:.0f} percent, {state}.",
            "intent": "device",
            "emotion": "calm",
        }
    if re.search(r"\b(cpu|memory|ram|disk|storage|system|computer|machine)\b", lower):
        try:
            info = privileges.info()
        except privileges.DevicePermissionError as exc:
            return {"text": str(exc), "intent": "device", "emotion": "calm"}
        return {"text": _device_summary(info), "intent": "device", "emotion": "focused"}
    if re.search(r"\b(admin|administrator|elevat|privilege)\b", lower):
        state = "already elevated" if privileges.is_elevated() else "not elevated"
        return {
            "text": f"I'm {state}, in {privileges.mode()} mode. You can raise it from the Device page — "
                    "Windows will ask for permission.",
            "intent": "device",
            "emotion": "focused",
        }

    # Time.
    if re.search(r"\b(time|date|what day)\b", lower):
        now = datetime.now()
        return {
            "text": f"It's {now.strftime('%I:%M %p').lstrip('0')} on {now.strftime('%A, %B ')}{now.day}.",
            "intent": "time",
            "emotion": "calm",
        }

    # Small talk.
    if re.search(r"\bhow are you|how'?s it going|how do you feel|you ok\b", lower):
        return {"text": random.choice(_SMALL_TALK["how_are_you"]), "intent": "small_talk", "emotion": "warm"}
    if re.search(r"\b(who are you|what are you|your name|tell me about yourself)\b", lower):
        return {"text": _SMALL_TALK["who"][0], "intent": "small_talk", "emotion": "warm"}
    if re.search(r"\b(tell me a joke|make me laugh|something funny)\b", lower):
        return {"text": random.choice(_JOKES), "intent": "joke", "emotion": "playful"}
    if re.search(r"\b(thank|thanks|appreciate)\b", lower):
        return {"text": random.choice(_SMALL_TALK["thanks"]), "intent": "thanks", "emotion": "warm"}
    if re.search(r"\b(bye|goodbye|see you|good night|that'?s all)\b", lower):
        return {"text": random.choice(_SMALL_TALK["goodbye"]), "intent": "goodbye", "emotion": "warm"}
    if re.search(r"\b(you'?re (great|good|amazing|helpful)|well done|nice work)\b", lower):
        return {"text": random.choice(_SMALL_TALK["compliment"]), "intent": "compliment", "emotion": "warm"}

    greeting = re.match(r"^(hi|hey|hello|yo|namaste|morning|evening)\b", lower)
    if greeting:
        who = f", {name}" if name else ""
        count = len(snapshot["runs"])
        if latest:
            tail = (
                f"There's 1 run in memory and it's {latest['status'].replace('_', ' ')}."
                if count == 1
                else f"There are {count} runs in memory and the newest is "
                     f"{latest['status'].replace('_', ' ')}."
            )
        else:
            tail = "Give me a goal and I'll take it from there."
        return {
            "text": f"{_greeting()}{who}. {tail} What do you need?",
            "intent": "greeting",
            "emotion": "warm",
        }

    # App questions.
    if re.search(r"\b(approv|permission|waiting|authoris|authoriz)\b", lower):
        pending_items = snapshot["pending_approvals"]
        if not pending_items:
            return {"text": "Nothing's waiting on you. The approval gate is clear.", "intent": "approvals", "emotion": "calm"}
        first = pending_items[0]
        return {
            "text": f"Yes, {len(pending_items)} waiting. The {first['agent']} agent wants to "
                    f"{first['action'].replace('_', ' ')} on run {first['run_id']}.",
            "intent": "approvals",
            "emotion": "focused",
        }
    if re.search(r"\b(status|progress|how('s| is) (it|the run)|update)\b", lower):
        if not latest:
            return {"text": "Nothing has run yet. Say the word and I'll set up the first run.", "intent": "status", "emotion": "calm"}
        counts = repo.run_task_counts(latest["id"])
        return {
            "text": f"The latest run is {latest['status'].replace('_', ' ')}. "
                    f"{counts['passed']} of {counts['total']} tasks verified"
                    + (f", {counts['failed']} failed." if counts["failed"] else "."),
            "intent": "status",
            "emotion": "focused",
        }
    if re.search(r"\b(agent|agents|team|who works)\b", lower):
        names = ", ".join(item["name"] for item in snapshot["agents"][:7])
        return {
            "text": f"I've got {len(snapshot['agents'])} agents registered, including {names}. "
                    "Each one only gets the tools you gave it.",
            "intent": "agents",
            "emotion": "calm",
        }
    if re.search(r"\b(plan|next step|what'?s next|do first)\b", lower):
        if not latest:
            return {"text": "There's no plan yet. Tell me the goal and I'll draft one.", "intent": "plan", "emotion": "calm"}
        graph = repo.load_graph(latest["id"])
        ready = [task for task in graph.tasks if task.status in ("pending", "ready")]
        if ready:
            return {
                "text": f"Next up is {ready[0].description.lower()}. {len(ready)} still to run.",
                "intent": "plan",
                "emotion": "focused",
            }
        return {"text": f"Run {latest['id']} has nothing left to run.", "intent": "plan", "emotion": "calm"}
    if re.search(r"\b(what can you do|help|capabilit|feature|can you)\b", lower):
        return {
            "text": "I plan a goal into tasks, run them through specialist agents, check the results, "
                    "and stop for approval before anything sensitive. I can also search the web, "
                    "read this machine's health, and run the packs you added.",
            "intent": "help",
            "emotion": "warm",
        }
    if re.search(r"\b(voice|speak|microphone|hear|listen)\b", lower):
        return {
            "text": "You're hearing ElevenLabs. I transcribe with Scribe, answer from live state, "
                    "and match my tone to the moment. Interrupt me any time.",
            "intent": "voice",
            "emotion": "playful",
        }
    if latest and re.search(r"\b(run|last|recent|history|result)\b", lower):
        counts = repo.run_task_counts(latest["id"])
        return {
            "text": f"The most recent run was, {latest['goal'][:140]}. It's "
                    f"{latest['status'].replace('_', ' ')} with {counts['passed']} of {counts['total']} verified.",
            "intent": "history",
            "emotion": "calm",
        }

    # A lookup only when the sentence asks for one (search / what / tell …).
    query = actions.search_query(text)
    if query:
        answer, sources = _try_search(query)
        return {
            "text": answer,
            "intent": "web_search",
            "emotion": "focused",
            "sources": sources,
            "search_query": query,
        }

    # Everything else that is an imperative is done, not searched.
    outcome = actions.execute(text)
    if outcome is not None:
        return {
            "text": outcome["text"],
            "intent": "device_action" if outcome.get("ok") else "action_blocked",
            "emotion": "playful" if outcome.get("ok") else "calm",
            "action": outcome,
        }

    return {"text": "", "intent": "fallback", "emotion": detect_emotion(message)}


# ----------------------------------------------------------------------- public


def _system_for(user: dict[str, Any] | None) -> str:
    """The base persona plus what the user told us and what we observed."""
    parts = [PERSONA]
    if user:
        declared = survey.brief(user.get("traits") or {})
        if declared:
            parts.append(declared)
        observed = twin.brief(user.get("id"))
        if observed:
            parts.append(observed)
    return "\n\n".join(parts)


def _model_reply(prompt: str, system: str = PERSONA) -> tuple[str, str]:
    """Prefer the Vapi brain; fall back to the configured chat model."""
    if vapi.available():
        try:
            return vapi.chat(system, prompt), "vapi"
        except vapi.VapiUnavailable:
            pass
    if llm.available():
        try:
            return llm.complete(system, prompt, temperature=0.65).strip(), "llm"
        except llm.LLMUnavailable:
            pass
    return "", ""


def answer(
    message: str,
    *,
    history: list[dict[str, str]] | None = None,
    user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message = (message or "").strip()
    local = _answer(message, user)
    emotion = local.get("emotion") or detect_emotion(message)
    text = local.get("text") or ""

    # The twin learns from the user's own words, every turn, signed in or not.
    user_id = (user or {}).get("id")
    if user_id:
        kind = "command" if local["intent"] in {"device_action", "action_blocked"} else "message"
        twin.observe(user_id, message, kind=kind, intent=local["intent"])
    predictions = twin.predict(user_id) if user_id else []

    # Only a turn that nothing local could answer is worth a model call.
    if local["intent"] == "fallback" and (vapi.available() or llm.available()):
        snapshot = _snapshot()
        transcript = "\n".join(
            f"{turn.get('role', 'user')}: {turn.get('text', '')}" for turn in (history or [])[-8:]
        )
        context = {
            "user_name": _display_name(user) or None,
            "time": datetime.now().strftime("%A %H:%M"),
            "runs": snapshot["runs"][:4],
            "pending_approvals": snapshot["pending_approvals"],
            "device": privileges.status(),
            "likely_next": [item["label"] for item in predictions[:2]],
        }
        prompt = (
            "Context (JSON):\n" + str(context)
            + ("\n\nConversation so far:\n" + transcript if transcript else "")
            + f"\n\nUser: {message}\n\nTone: {emotion}."
        )
        reply, origin = _model_reply(prompt, _system_for(user))
        if reply:
            text = reply
            local["source"] = origin

    if not text:
        text = (
            "I can help with runs, approvals, the agents and the packs, or look something up "
            "on the web. What would you like to do?"
        )
    if not text.endswith((".", "!", "?")):
        text += "."
    return {
        "text": text,
        "intent": local["intent"],
        "emotion": emotion,
        "sources": local.get("sources", []),
        "action": local.get("action"),
        "source": local.get("source", "context"),
        "predictions": predictions,
        "user": (user or {}).get("display_name"),
    }
