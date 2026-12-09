"""Do what you're told.

A spoken or typed imperative — "open browser", "launch notepad", "open
youtube", "open downloads" — becomes a real action on this computer. Searching
the web is deliberately *not* the default: a sentence is a lookup only when it
opens with an explicit trigger (search / look up / what / tell / why …).

Everything here is audited and goes through ``app.privileges``, so an action
only runs when device mode allows it; the mode is raised explicitly (or by the
autonomy setting) rather than silently.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from app import audit, config, privileges

# Where "open <name>" goes, and how the name is written back to the user.
SITES: dict[str, tuple[str, str]] = {
    "google": ("Google", "https://www.google.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "google drive": ("Google Drive", "https://drive.google.com"),
    "drive": ("Google Drive", "https://drive.google.com"),
    "google maps": ("Google Maps", "https://maps.google.com"),
    "maps": ("Google Maps", "https://maps.google.com"),
    "youtube": ("YouTube", "https://www.youtube.com"),
    "youtube music": ("YouTube Music", "https://music.youtube.com"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"),
    "github": ("GitHub", "https://github.com"),
    "stack overflow": ("Stack Overflow", "https://stackoverflow.com"),
    "stackoverflow": ("Stack Overflow", "https://stackoverflow.com"),
    "wikipedia": ("Wikipedia", "https://www.wikipedia.org"),
    "whatsapp": ("WhatsApp", "https://web.whatsapp.com"),
    "instagram": ("Instagram", "https://www.instagram.com"),
    "facebook": ("Facebook", "https://www.facebook.com"),
    "twitter": ("X", "https://x.com"),
    "x": ("X", "https://x.com"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "reddit": ("Reddit", "https://www.reddit.com"),
    "netflix": ("Netflix", "https://www.netflix.com"),
    "prime video": ("Prime Video", "https://www.primevideo.com"),
    "spotify": ("Spotify", "https://open.spotify.com"),
    "amazon": ("Amazon", "https://www.amazon.in"),
    "flipkart": ("Flipkart", "https://www.flipkart.com"),
    "news": ("Google News", "https://news.google.com"),
    "weather": ("Weather", "https://www.google.com/search?q=weather"),
}

# "open browser" means the user's default browser, on a page they recognise.
DEFAULT_BROWSER_URL = "https://www.google.com"

# Standard folders, relative to the home directory ("" is the home directory).
FOLDERS = {
    "downloads": "Downloads",
    "documents": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
    "home": "",
}

# Verbs that ask for a lookup outright.
_PLAIN_TRIGGERS = (
    r"search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|google|research|"
    r"find\s+out(?:\s+about)?"
)
# Question words: only a lookup once the local intents have had their turn.
_QUESTION_TRIGGERS = (
    r"what(?:'s|\s+is|\s+are|\s+was|\s+were)?|tell\s+me(?:\s+about)?|"
    r"who(?:'s|\s+is|\s+are)?|why|how|when|where|which|explain|define|meaning\s+of"
)
_EXPLICIT_SEARCH = re.compile(rf"^(?:{_PLAIN_TRIGGERS})\b\s*(.*)$", re.I)
_ANY_SEARCH = re.compile(rf"^(?:{_PLAIN_TRIGGERS}|{_QUESTION_TRIGGERS})\b\s*(.*)$", re.I)

_OPEN = re.compile(
    r"^(?:open|launch|start|run|go\s+to|visit|take\s+me\s+to|show\s+me|switch\s+to)\s+(.+)$",
    re.I,
)
_PLAY = re.compile(r"^(?:play|watch)\s+(.+)$", re.I)
_PLAY_ALL = {"youtube", "yt", "video", "music"}

_POLITE = re.compile(
    r"^(?:hey\s+radha|ok\s+radha|radha|please|kindly|can\s+you|could\s+you|"
    r"would\s+you|will\s+you|go\s+ahead\s+and|just)\b[,: ]*",
    re.I,
)
_DOMAIN = re.compile(r"(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?", re.I)


# ------------------------------------------------------------------ classification


def clean(text: str) -> str:
    """Drop politeness and trailing punctuation without touching the target."""
    value = (text or "").strip().strip(" .!?")
    previous = None
    while value and value != previous:
        previous = value
        value = _POLITE.sub("", value).strip().strip(" .!?")
    return re.sub(r"\s+", " ", value)


def search_query(text: str, *, explicit: bool = False) -> str | None:
    """The lookup query when the sentence asks for one, else ``None``.

    ``explicit`` limits the check to ``search / look up / google …``, which
    should win over topic keywords ("search for agent frameworks"); the
    question words are only consulted after the local intents have answered.
    """
    value = clean(text)
    match = (_EXPLICIT_SEARCH if explicit else _ANY_SEARCH).match(value)
    if not match:
        return None
    query = match.group(1).strip(" .?!'\"")
    query = re.sub(r"^(?:about|for|on)\s+", "", query, flags=re.I).strip()
    return query or value


def _clean_target(text: str) -> str:
    value = text.strip().strip(" .!?")
    value = re.sub(r"^(?:the|my|a|an)\s+", "", value, flags=re.I)
    value = re.sub(r"^(?:folder|directory)\s+", "", value, flags=re.I)
    value = re.sub(r"\s+(?:for\s+me|please|now|right\s+now)$", "", value, flags=re.I)
    value = re.sub(
        r"\s+(?:app|application|website|site|page|folder|directory|window)$",
        "",
        value,
        flags=re.I,
    )
    return value.strip().strip(" .!?")


def _resolve(target: str) -> dict[str, Any] | None:
    """Map a spoken target to a URL, an allowlisted app or a path."""
    key = re.sub(r"\s+", " ", _clean_target(target).lower()).strip()
    if not key:
        return None
    if key == "internet" or key.endswith("browser"):
        return {"kind": "url", "url": DEFAULT_BROWSER_URL, "label": "your browser"}
    if key in SITES:
        label, url = SITES[key]
        return {"kind": "url", "url": url, "label": label}
    if key.startswith(("http://", "https://")):
        return {"kind": "url", "url": key, "label": key}
    if _DOMAIN.fullmatch(key):
        return {"kind": "url", "url": f"https://{key}", "label": key}
    if key in privileges.APPS:
        return {"kind": "app", "app": key, "label": key}
    if key in FOLDERS:
        return {"kind": "path", "path": str(Path.home() / FOLDERS[key]), "label": key}
    # An absolute or home-relative path the user typed directly.
    if key.startswith(("/", "~", "c:\\", "d:\\", "e:\\")):
        path = Path(_clean_target(target)).expanduser()
        return {"kind": "path", "path": str(path), "label": path.name or str(path)}
    return None


def parse(text: str) -> dict[str, Any] | None:
    """Turn an imperative into an action, or ``None`` when it is not one."""
    value = clean(text)
    if not value:
        return None

    opened = _OPEN.match(value)
    if opened:
        return _resolve(opened.group(1))

    played = _PLAY.match(value)
    if played:
        subject = _clean_target(played.group(1))
        if subject.lower() in _PLAY_ALL:
            return _resolve("youtube")
        return {
            "kind": "url",
            "url": "https://www.youtube.com/results?search_query=" + quote_plus(subject),
            "label": f"YouTube results for {subject}",
        }
    return None


# ---------------------------------------------------------------------- execution


def _failure(action: dict[str, Any], label: str, text: str) -> dict[str, Any]:
    return {"ok": False, "kind": action["kind"], "label": label, "text": text}


def _run(action: dict[str, Any]) -> dict[str, Any]:
    from tools import system as web_tools

    label = action["label"]
    if not privileges.ensure_control(f"open {label}"):
        return _failure(
            action,
            label,
            "Device control is off, so I can't touch this computer. Turn on control "
            "mode on the Device page (or set RADHA_DEVICE_MODE=control).",
        )
    try:
        if action["kind"] == "url":
            result = web_tools.open_url(action["url"])
        elif action["kind"] == "app":
            result = privileges.open_app(action["app"])
        else:
            result = privileges.open_path(action["path"])
    except privileges.DevicePermissionError as exc:
        return _failure(action, label, str(exc))
    except OSError as exc:
        return _failure(action, label, f"I couldn't do that — {exc}")

    if not result.get("ok"):
        detail = result.get("error") or result.get("reason") or "the launch failed"
        return _failure(action, label, f"I couldn't open {label} — {detail}.")
    return {
        "ok": True,
        "kind": action["kind"],
        "label": label,
        "detail": result,
        "text": f"Opening {label} now.",
    }


def execute(text: str) -> dict[str, Any] | None:
    """Run an imperative. Returns ``None`` when the sentence is not a command."""
    action = parse(text)
    if action is None:
        return None
    outcome = _run(action)
    audit.log(
        "action.run",
        f"open {outcome['label']} -> {'ok' if outcome['ok'] else 'failed'}"
        f" ({config.device_mode()})",
        actor="user",
    )
    return outcome
