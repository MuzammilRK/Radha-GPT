"""The digital twin: observe how the user writes, and answer like them.

Two halves, deliberately separate:

* **declared** — the onboarding survey (``app.survey``), what the user says they
  want. It never changes on its own.
* **observed** — this module. Every message the user sends is measured: length,
  casing, punctuation, contractions, formality, emoji, the words and two-word
  phrases they repeat, the intents they ask for, and which intent tends to
  follow which. Those counters live in ``users.traits`` and never leave the
  machine.

From that, ``profile`` explains the user back to them and ``brief`` gives the
model a short description to mirror, while ``predict`` guesses the next
request from the last intent and the time of day. Prediction is a suggestion
in the conversation — it never runs anything by itself, so the approval gate
still holds.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from app import survey, users
from app.db import session
from schemas.models import utcnow

_KEEP_EVENTS = 600
_KEEP_TERMS = 40

_STOPWORDS = {
    "the", "and", "for", "you", "your", "with", "that", "this", "have", "has",
    "was", "were", "are", "is", "but", "not", "can", "could", "would", "should",
    "will", "just", "now", "then", "than", "from", "about", "into", "out", "get",
    "got", "want", "need", "please", "hey", "radha", "what", "how", "why", "who",
    "when", "where", "which", "tell", "give", "make", "let", "its", "it's", "im",
    "i'm", "my", "me", "we", "our", "they", "them", "there", "here", "some",
    "any", "all", "one", "two", "use", "using", "open", "search", "look", "like",
    "know", "think", "more", "much", "very", "also", "still", "again", "then",
    "does", "did", "doing", "done", "been", "being", "off", "on", "in", "to",
}

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")
_CONTRACTION = re.compile(r"\b\w+'(?:s|t|re|ve|ll|d|m)\b", re.I)
_FORMAL = re.compile(
    r"\b(please|kindly|thank you|would you|could you|may i|regards|sir|madam)\b", re.I
)
_CASUAL = re.compile(
    r"\b(hey|hi|yeah|yep|lol|gonna|wanna|dude|bro|yaar|nah|ok)\b", re.I
)
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]{2,}")

_SUGGEST = {
    "greeting": "Say hello",
    "status": "Check the latest run",
    "approvals": "Review what's waiting",
    "web_search": "Look something up",
    "weather": "Check the weather",
    "news": "Read the headlines",
    "device": "Check this machine",
    "device_action": "Open something for you",
    "action_blocked": "Retry a blocked action",
    "time": "Ask the time",
    "help": "Explain what I can do",
    "agents": "Look at the agent team",
    "plan": "Ask for the next step",
    "history": "Review recent runs",
    "small_talk": "Chat for a moment",
    "joke": "Hear a joke",
    "thanks": "Wrap up",
    "goodbye": "Sign off",
    "memory": "Update your name",
}


# ------------------------------------------------------------------- observation


def _counters(traits: dict[str, Any]) -> dict[str, Any]:
    counters = traits.get("learned") or {}
    counters.setdefault("messages", 0)
    counters.setdefault("words", 0)
    counters.setdefault("sentences", 0)
    counters.setdefault("lowercase_starts", 0)
    counters.setdefault("questions", 0)
    counters.setdefault("exclaims", 0)
    counters.setdefault("emojis", 0)
    counters.setdefault("contractions", 0)
    counters.setdefault("formal_hits", 0)
    counters.setdefault("casual_hits", 0)
    counters.setdefault("hours", {})
    counters.setdefault("last_intent", "")
    counters.setdefault("topics", [])
    traits["learned"] = counters
    return counters


def _bump(user_id: str, term: str, kind: str, amount: int = 1) -> None:
    term = (term or "").strip()[:80].lower()
    if not term:
        return
    with session() as conn:
        conn.execute(
            "INSERT INTO twin_terms (user_id, term, kind, count, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id, term, kind) DO UPDATE SET count = count + excluded.count, "
            "updated_at = excluded.updated_at",
            (user_id, term, kind, amount, utcnow()),
        )


def _prune(user_id: str, kinds: set[str]) -> None:
    """Keep only the strongest terms per kind so a user row stays small."""
    with session() as conn:
        for kind in kinds:
            conn.execute(
                "DELETE FROM twin_terms WHERE user_id = ? AND kind = ? AND term NOT IN "
                "(SELECT term FROM twin_terms WHERE user_id = ? AND kind = ? "
                "ORDER BY count DESC, updated_at DESC LIMIT ?)",
                (user_id, kind, user_id, kind, _KEEP_TERMS),
            )


def _terms(text: str) -> list[str]:
    words = [w.lower() for w in _WORD.findall(text or "")]
    picked = [w for w in words if w not in _STOPWORDS][:24]
    phrases = [
        f"{a} {b}"
        for a, b in zip(picked, picked[1:])
        if a not in _STOPWORDS and b not in _STOPWORDS
    ][:10]
    return picked + phrases


def observe(
    user_id: str | None,
    text: str,
    *,
    kind: str = "message",
    intent: str = "",
) -> None:
    """Learn one turn: its shape, its words, and the intent it led to."""
    text = (text or "").strip()
    if not user_id or not text:
        return

    words = _WORD.findall(text)
    sentences = [part for part in re.split(r"[.!?]+", text) if part.strip()] or [text]
    hour = str(datetime.now().hour)

    traits = users.traits(user_id)
    counters = _counters(traits)
    counters["messages"] += 1
    counters["words"] += len(words)
    counters["sentences"] += len(sentences)
    counters["lowercase_starts"] += 1 if text[:1].islower() else 0
    counters["questions"] += 1 if "?" in text else 0
    counters["exclaims"] += 1 if "!" in text else 0
    counters["emojis"] += len(_EMOJI.findall(text))
    counters["contractions"] += len(_CONTRACTION.findall(text))
    counters["formal_hits"] += len(_FORMAL.findall(text))
    counters["casual_hits"] += len(_CASUAL.findall(text))
    counters["hours"][hour] = int(counters["hours"].get(hour, 0)) + 1

    prev = str(counters.get("last_intent") or "")
    if intent:
        if prev and prev != intent:
            _bump(user_id, f"{prev}->{intent}", "transition")
        counters["last_intent"] = intent
        _bump(user_id, intent, "intent")
    users.set_traits(user_id, traits)

    now = utcnow()
    with session() as conn:
        conn.execute(
            "INSERT INTO twin_events (user_id, kind, text, intent, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, kind[:20], text[:2000], intent[:40], now),
        )
        conn.execute(
            "DELETE FROM twin_events WHERE user_id = ? AND id NOT IN "
            "(SELECT id FROM twin_events WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
            (user_id, user_id, _KEEP_EVENTS),
        )

    touched = {"transition", "intent"} if intent else set()
    for term in _terms(text):
        term_kind = "phrase" if " " in term else "word"
        _bump(user_id, term, term_kind)
        touched.add(term_kind)
    if kind == "command":
        _bump(user_id, text, "command")
        touched.add("command")
    if touched:
        _prune(user_id, touched)


def note_topics(user_id: str | None, topics: list[str]) -> None:
    """Remember a topic the user raised (used by search and goals)."""
    if not user_id:
        return
    traits = users.traits(user_id)
    counters = _counters(traits)
    known = [str(item) for item in counters.get("topics", [])]
    for topic in topics:
        topic = (topic or "").strip()[:40]
        if topic and topic.lower() not in {item.lower() for item in known}:
            known.append(topic)
    counters["topics"] = known[-12:]
    users.set_traits(user_id, traits)


# --------------------------------------------------------------------- prediction


def _terms_for(user_id: str, kind: str, limit: int) -> list[tuple[str, int]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT term, count FROM twin_terms WHERE user_id = ? AND kind = ? "
            "ORDER BY count DESC, updated_at DESC LIMIT ?",
            (user_id, kind, limit),
        ).fetchall()
    return [(row["term"], int(row["count"])) for row in rows]


def _hour_today() -> str:
    return str(datetime.now().hour)


def predict(user_id: str | None, limit: int = 3) -> list[dict[str, Any]]:
    """The most likely next requests, from habit — never executed by itself."""
    if not user_id:
        return []
    traits = users.traits(user_id)
    counters = _counters(traits)
    last = str(counters.get("last_intent") or "")

    scores: dict[str, float] = {}
    total = 0.0
    for term, count in _terms_for(user_id, "transition", 20):
        source, _, target = term.partition("->")
        if source == last and target:
            scores[target] = scores.get(target, 0.0) + float(count)
            total += float(count)
    source = "pattern" if scores else "intent"
    if not scores:
        for term, count in _terms_for(user_id, "intent", 8):
            if term != last:
                scores[term] = float(count)
                total += float(count)

    hour = int(_hour_today())
    habit = counters.get("hours") or {}
    habit_note = ""
    if int(habit.get(str(hour), 0)) >= 3:
        habit_note = "a usual hour for you"

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
    predictions = [
        {
            "intent": intent,
            "label": _SUGGEST.get(intent, intent.replace("_", " ")),
            "confidence": round(count / total, 2) if total else 0.0,
            "basis": source,
        }
        for intent, count in ranked
    ]
    if predictions and habit_note:
        predictions[0]["note"] = habit_note
    if not predictions:
        for command, count in _terms_for(user_id, "command", limit):
            predictions.append(
                {
                    "intent": "command",
                    "label": f"Run “{command}” again",
                    "confidence": 0.3,
                    "basis": "command",
                }
            )
    return predictions


# ------------------------------------------------------------------------ profile


def _habit(hours: dict[str, Any]) -> str:
    if not hours:
        return ""
    best = max(hours.items(), key=lambda item: int(item[1]))
    hour = int(best[0])
    if hour < 5:
        return "late night"
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    if hour < 22:
        return "evening"
    return "late night"


def profile(user_id: str | None) -> dict[str, Any]:
    """Everything learned about one user, in a shape the UI can draw."""
    if not user_id:
        return {"messages": 0, "style": {}, "top_words": [], "top_phrases": [],
                "top_commands": [], "predictions": [], "summary": ""}
    traits = users.traits(user_id)
    counters = _counters(traits)
    messages = max(1, int(counters["messages"]))
    formal = int(counters["formal_hits"])
    casual = int(counters["casual_hits"])
    style = {
        "avg_words": round(counters["words"] / messages, 1),
        "sentences_per_message": round(counters["sentences"] / messages, 1),
        "lowercase_start": round(counters["lowercase_starts"] / messages, 2),
        "questions": round(counters["questions"] / messages, 2),
        "exclamations": round(counters["exclaims"] / messages, 2),
        "emoji_per_message": round(counters["emojis"] / messages, 2),
        "contractions_per_message": round(counters["contractions"] / messages, 2),
        "formality": round(formal / (formal + casual + 1), 2),
    }
    declared = traits.get("survey") or {}
    learned_habit = _habit(counters.get("hours") or {})
    summary = _summary(style, declared, messages)
    return {
        "messages": int(counters["messages"]),
        "confidence": round(min(1.0, int(counters["messages"]) / 25), 2),
        "style": style,
        "habit": learned_habit or declared.get("hours", ""),
        "declared": declared,
        "top_words": _terms_for(user_id, "word", 12),
        "top_phrases": _terms_for(user_id, "phrase", 8),
        "top_commands": _terms_for(user_id, "command", 6),
        "top_intents": _terms_for(user_id, "intent", 6),
        "topics": (counters.get("topics") or [])[:8],
        "predictions": predict(user_id, 4),
        "summary": summary,
    }


def _summary(style: dict[str, Any], declared: dict[str, Any], messages: int) -> str:
    if messages <= 1:
        return "Not enough messages yet — one or two more and I'll start noticing your patterns."
    parts: list[str] = []
    average = style["avg_words"]
    if average <= 5:
        parts.append("you write in short bursts")
    elif average <= 14:
        parts.append("you write in short, complete sentences")
    else:
        parts.append("you write in longer, detailed messages")
    if style["lowercase_start"] >= 0.6:
        parts.append("usually without capitals")
    if style["questions"] >= 0.4:
        parts.append("often as a question")
    if style["emoji_per_message"] >= 0.3:
        parts.append("with the odd emoji")
    if style["formality"] >= 0.45:
        parts.append("politely")
    elif style["formality"] <= 0.1:
        parts.append("casually")
    if declared.get("tone"):
        parts.append(f"and you asked me to stay {declared['tone']}")
    return "From " + str(messages) + " messages, " + ", ".join(parts) + "."


def brief(user_id: str | None) -> str:
    """A compact prompt block describing the user, or ``""`` when unknown."""
    if not user_id:
        return ""
    profile_data = profile(user_id)
    declared = profile_data["declared"]
    lines = [survey.brief(declared)] if declared else []
    if profile_data["messages"] >= 3:
        style = profile_data["style"]
        observed = [
            f"They average {style['avg_words']} words per message",
            "start lowercase" if style["lowercase_start"] >= 0.6 else "capitalise normally",
        ]
        if style["questions"] >= 0.4:
            observed.append("and usually ask rather than instruct")
        if style["emoji_per_message"] < 0.1:
            observed.append("and never use emoji")
        lines.append("Observed from their own messages: " + ", ".join(observed) + ".")
        words = [term for term, _ in profile_data["top_words"][:6] if " " not in term]
        if words:
            lines.append("Words they reach for: " + ", ".join(words) + ".")
        phrases = [term for term, _ in profile_data["top_phrases"][:3]]
        if phrases:
            lines.append("Phrases they use: " + ", ".join(phrases) + ".")
        commands = [term for term, _ in profile_data["top_commands"][:3]]
        if commands:
            lines.append("Things they ask for often: " + ", ".join(commands) + ".")
        if profile_data["habit"]:
            lines.append(f"They are usually active in the {profile_data['habit']}.")
        if declared.get("proactive") != "never" and profile_data["predictions"]:
            likely = profile_data["predictions"][0]["label"].lower()
            lines.append(f"Likely next: {likely}. Offer it in one short clause, never act unprompted.")
    return " ".join(line for line in lines if line)


def recent(user_id: str | None, limit: int = 12) -> list[dict[str, Any]]:
    if not user_id:
        return []
    with session() as conn:
        rows = conn.execute(
            "SELECT kind, text, intent, created_at FROM twin_events WHERE user_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def export_json(user_id: str) -> str:
    """Everything learned about the user, for transparency and portability."""
    payload = {
        "user_id": user_id,
        "traits": users.traits(user_id),
        "profile": profile(user_id),
        "events": recent(user_id, 200),
        "terms": {
            kind: _terms_for(user_id, kind, 100)
            for kind in ("word", "phrase", "command", "intent", "transition")
        },
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def forget(user_id: str) -> dict[str, Any]:
    """Delete everything observed; the survey answers stay."""
    with session() as conn:
        events = conn.execute(
            "DELETE FROM twin_events WHERE user_id = ?", (user_id,)
        ).rowcount
        conn.execute("DELETE FROM twin_terms WHERE user_id = ?", (user_id,))
    traits = users.traits(user_id)
    traits.pop("learned", None)
    users.set_traits(user_id, traits)
    return {"events_removed": int(events or 0)}
