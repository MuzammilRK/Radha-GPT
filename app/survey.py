"""The onboarding survey and the traits it derives.

The survey is the *declared* half of the digital twin; ``app.twin`` is the
*observed* half. Answers are stored verbatim so they can be shown back and
edited, and ``derive`` turns them into a small, stable trait set that the
persona prompt and the UI both read.
"""

from __future__ import annotations

from typing import Any

QUESTIONS: list[dict[str, Any]] = [
    {
        "id": "name",
        "prompt": "What should I call you?",
        "kind": "text",
        "placeholder": "Aarav",
        "help": "Used when I greet you, and when I write on your behalf.",
    },
    {
        "id": "tone",
        "prompt": "How should I sound?",
        "kind": "choice",
        "options": ["Direct and efficient", "Warm and conversational", "Playful", "Calm and precise"],
    },
    {
        "id": "length",
        "prompt": "How long should my answers be?",
        "kind": "choice",
        "options": ["One line", "A short paragraph", "As long as it needs"],
    },
    {
        "id": "formality",
        "prompt": "Casual or formal?",
        "kind": "choice",
        "options": ["Casual", "Balanced", "Formal"],
    },
    {
        "id": "humour",
        "prompt": "How much humour do you want?",
        "kind": "choice",
        "options": ["Dry one-liners", "None, keep it straight", "Silly"],
    },
    {
        "id": "emoji",
        "prompt": "Emoji in replies?",
        "kind": "choice",
        "options": ["Never", "Rarely", "Freely"],
    },
    {
        "id": "focus",
        "prompt": "What do you mostly use RADHA for?",
        "kind": "multi",
        "options": [
            "Running my computer",
            "Web research",
            "Files and notes",
            "Planning and writing",
            "Coding",
            "Voice conversations",
        ],
    },
    {
        "id": "apps",
        "prompt": "Which apps or sites do you open most?",
        "kind": "text",
        "placeholder": "YouTube, Gmail, VS Code",
    },
    {
        "id": "topics",
        "prompt": "Topics you care about",
        "kind": "text",
        "placeholder": "AI agents, football, markets",
    },
    {
        "id": "proactive",
        "prompt": "Should I suggest the next step before you ask?",
        "kind": "choice",
        "options": ["Yes, offer the next step", "Only when obvious", "No, wait for me"],
    },
    {
        "id": "hours",
        "prompt": "When do you usually work?",
        "kind": "choice",
        "options": ["Morning", "Afternoon", "Evening", "Late night"],
    },
    {
        "id": "words",
        "prompt": "Any words or phrases you use a lot?",
        "kind": "text",
        "placeholder": "yaar, let's ship it",
    },
]

_TONE = {
    "Direct and efficient": "direct",
    "Warm and conversational": "warm",
    "Playful": "playful",
    "Calm and precise": "calm",
}
_LENGTH = {"One line": "short", "A short paragraph": "medium", "As long as it needs": "long"}
_FORMALITY = {"Casual": "casual", "Balanced": "balanced", "Formal": "formal"}
_HUMOUR = {"Dry one-liners": "dry", "None, keep it straight": "none", "Silly": "silly"}
_EMOJI = {"Never": "never", "Rarely": "rarely", "Freely": "freely"}
_PROACTIVE = {
    "Yes, offer the next step": "offer",
    "Only when obvious": "obvious",
    "No, wait for me": "never",
}
_HOURS = {"Morning": "morning", "Afternoon": "afternoon", "Evening": "evening", "Late night": "night"}


def _text(value: Any, limit: int = 120) -> str:
    return str(value or "").strip()[:limit]


def _list(value: Any) -> list[str]:
    if isinstance(value, list):
        items = [str(item).strip()[:40] for item in value if str(item).strip()]
    else:
        items = [part.strip()[:40] for part in str(value or "").split(",") if part.strip()]
    return items[:8]


def derive(answers: dict[str, Any]) -> dict[str, Any]:
    """Turn raw answers into the trait set the rest of the app reads."""
    answers = answers or {}
    return {
        "address_as": _text(answers.get("name"), 40),
        "tone": _TONE.get(_text(answers.get("tone"), 60), "warm"),
        "length": _LENGTH.get(_text(answers.get("length")), "medium"),
        "formality": _FORMALITY.get(_text(answers.get("formality")), "balanced"),
        "humour": _HUMOUR.get(_text(answers.get("humour")), "dry"),
        "emoji": _EMOJI.get(_text(answers.get("emoji")), "never"),
        "focus": _list(answers.get("focus")),
        "apps": _list(answers.get("apps")),
        "topics": _list(answers.get("topics")),
        "proactive": _PROACTIVE.get(_text(answers.get("proactive")), "obvious"),
        "hours": _HOURS.get(_text(answers.get("hours")), ""),
        "phrases": _list(answers.get("words")),
    }


def brief(traits: dict[str, Any]) -> str:
    """A few prompt lines describing what the user asked for."""
    if not traits:
        return ""
    tone = {
        "direct": "direct and efficient",
        "warm": "warm and conversational",
        "playful": "light and playful",
        "calm": "calm and precise",
    }.get(traits.get("tone", ""), "warm")
    length = {
        "short": "one short sentence unless they ask for more",
        "medium": "a short paragraph at most",
        "long": "as much detail as the question really needs",
    }.get(traits.get("length", ""), "a short paragraph at most")
    lines = [f"The user asked you to be {tone}, and to answer in {length}."]
    if traits.get("formality") == "casual":
        lines.append("Keep it casual, use contractions, no honorifics.")
    elif traits.get("formality") == "formal":
        lines.append("Keep it polite and precise; avoid slang.")
    humour = traits.get("humour")
    if humour == "none":
        lines.append("No jokes.")
    elif humour == "silly":
        lines.append("A little silliness is welcome.")
    elif humour == "dry":
        lines.append("At most one dry aside, and only when it fits.")
    emoji = traits.get("emoji")
    if emoji == "never":
        lines.append("Never use emoji.")
    elif emoji == "rarely":
        lines.append("Emoji only rarely.")
    if traits.get("address_as"):
        lines.append(f"They asked to be called {traits['address_as']}.")
    if traits.get("focus"):
        lines.append("They mostly use you for: " + ", ".join(traits["focus"]).lower() + ".")
    if traits.get("apps"):
        lines.append("Apps and sites they use: " + ", ".join(traits["apps"]) + ".")
    if traits.get("topics"):
        lines.append("Topics they care about: " + ", ".join(traits["topics"]) + ".")
    if traits.get("phrases"):
        lines.append("Their own words: " + ", ".join(traits["phrases"]) + ".")
    if traits.get("hours"):
        lines.append(f"They usually work in the {traits['hours']}.")
    if traits.get("proactive") == "never":
        lines.append("Wait to be asked; do not volunteer next steps.")
    elif traits.get("proactive") == "offer":
        lines.append("Offer the obvious next step in one short clause.")
    return " ".join(lines)
