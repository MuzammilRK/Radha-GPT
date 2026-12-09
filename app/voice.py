"""Voice for RADHA GPT: speech in, speech out, and a conversation that flows.

Design notes
------------
* ElevenLabs does the hard part (Scribe for listening, Turbo v2.5 for speaking).
  Everything else here exists to make the result sound *spoken* rather than
  read out loud: dates become words, markdown disappears, long answers are cut
  at a sentence boundary, and cached clips make repeats instant.
* The assistant never depends on the network: ``available()`` is checked first
  and the UI degrades to text with a clear explanation.
* Replies are grounded in the app's own state, so "what is waiting for me?"
  is answered from the database, not invented. When an LLM key exists the
  answer is rewritten by the model in RADHA's voice; otherwise the grounded
  deterministic answer is used as-is.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from app import config, llm, persona, repo, vapi

DEFAULT_SETTINGS = {
    "stability": 0.4,
    "similarity_boost": 0.8,
    "style": 0.3,
    "use_speaker_boost": True,
}

# Used when the account's voice list cannot be fetched (offline, bad key).
VOICE_CATALOG = [
    {"voice_id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah", "labels": {"accent": "American", "gender": "female", "use case": "narration"}},
    {"voice_id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah", "labels": {"accent": "American", "gender": "female", "use case": "news"}},
    {"voice_id": "TxGEqnHWrfWFTfGW9XjX", "name": "Josh", "labels": {"accent": "American", "gender": "male", "use case": "narration"}},
    {"voice_id": "pNInz6obpgDQGcFmaJgB", "name": "Adam", "labels": {"accent": "American", "gender": "male", "use case": "narration"}},
]


_VOICE_CACHE: dict[str, Any] = {"at": 0.0, "voices": []}


class VoiceUnavailable(RuntimeError):
    """ElevenLabs is not configured, or the request failed."""


# --------------------------------------------------------------------------- http


def _http_post(url: str, **kwargs: Any) -> httpx.Response:
    """Single seam for tests; never called when no key is configured."""
    return httpx.post(url, **kwargs)


def _http_get(url: str, **kwargs: Any) -> httpx.Response:
    return httpx.get(url, **kwargs)


def _key() -> str:
    key = config.elevenlabs_api_key()
    if not key:
        raise VoiceUnavailable(
            "ELEVENLABS_API_KEY is not set. Add it to .env and restart the API."
        )
    return key


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            detail = body.get("detail")
            if isinstance(detail, dict):
                return str(detail.get("message") or detail)[:300]
            if detail:
                return str(detail)[:300]
            return str(body)[:300]
    except ValueError:
        pass
    return (response.text or f"HTTP {response.status_code}")[:300]


# ------------------------------------------------------------------------- status


def available() -> bool:
    return bool(config.elevenlabs_api_key())


def status() -> dict[str, Any]:
    clips = repo.voice_clip_stats()
    vapi_info = vapi.status()
    return {
        "engine": "elevenlabs" if available() else "text-only",
        "configured": available(),
        "voice_id": config.elevenlabs_voice_id(),
        "model": config.elevenlabs_model(),
        "stt_model": config.elevenlabs_stt_model(),
        "approvals_by_voice": config.voice_approvals_enabled(),
        "clips": clips.get("clips", 0),
        "clip_bytes": clips.get("bytes", 0),
        "seconds_cached": round(clips.get("bytes", 0) / 16000, 1),
        "brain": "vapi"
        if vapi_info["configured"] and not vapi_info["error"]
        else ("llm" if llm.available() else "local"),
        "vapi": vapi_info,
    }


def list_voices() -> list[dict[str, Any]]:
    """Account voices, with a small built-in catalogue as fallback."""
    if not available():
        return VOICE_CATALOG
    # The list rarely changes and the UI asks for it on every rerun, so keep it
    # for ten minutes instead of round-tripping to ElevenLabs each time.
    if _VOICE_CACHE["at"] and time.time() - _VOICE_CACHE["at"] < 600:
        return list(_VOICE_CACHE["voices"])
    try:
        response = _http_get(
            f"{config.elevenlabs_base_url()}/voices",
            headers={"xi-api-key": _key()},
            timeout=15,
        )
        response.raise_for_status()
        voices = response.json().get("voices", [])
    except (httpx.HTTPError, ValueError, KeyError):
        return VOICE_CATALOG
    catalogue = []
    for voice in voices:
        if not voice.get("voice_id"):
            continue
        catalogue.append(
            {
                "voice_id": voice["voice_id"],
                "name": voice.get("name") or voice["voice_id"],
                "labels": voice.get("labels") or {},
                "category": voice.get("category", ""),
            }
        )
    result = catalogue or VOICE_CATALOG
    _VOICE_CACHE["at"] = time.time()
    _VOICE_CACHE["voices"] = result
    return list(result)


# ------------------------------------------------------------------ text-to-speech


def _clip_key(text: str, voice_id: str, model: str, settings: dict[str, Any]) -> str:
    payload = json.dumps(
        {"t": text, "v": voice_id, "m": model, "s": settings}, sort_keys=True
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:28]


def synthesize(
    text: str,
    *,
    voice_id: str | None = None,
    model: str | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a cached MP3 for ``text``; speaks the naturalised version."""
    spoken = normalize_for_speech(text)
    if not spoken:
        raise VoiceUnavailable("There is nothing to say.")
    voice_id = voice_id or config.elevenlabs_voice_id()
    model = model or config.elevenlabs_model()
    merged = {**DEFAULT_SETTINGS, **(settings or {})}
    key = _clip_key(spoken, voice_id, model, merged)

    cached = repo.voice_clip_get(key)
    if cached and Path(cached["path"]).exists():
        return {
            "key": key,
            "path": cached["path"],
            "cached": True,
            "characters": len(spoken),
            "spoken": spoken,
        }

    response = _http_post(
        f"{config.elevenlabs_base_url()}/text-to-speech/{voice_id}",
        params={"output_format": "mp3_44100_128"},
        headers={
            "xi-api-key": _key(),
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        },
        json={
            "text": spoken,
            "model_id": model,
            "voice_settings": merged,
        },
        timeout=config.elevenlabs_timeout(),
    )
    if response.status_code >= 400:
        raise VoiceUnavailable(f"ElevenLabs refused the request: {_detail(response)}")

    path = config.voice_dir() / f"{key}.mp3"
    path.write_bytes(response.content)
    repo.voice_clip_put(key, spoken, str(path), voice_id, model)
    return {
        "key": key,
        "path": str(path),
        "cached": False,
        "characters": len(spoken),
        "spoken": spoken,
    }


def clip_bytes(key: str) -> bytes:
    clip = repo.voice_clip_get(key)
    if clip is None:
        raise VoiceUnavailable(f"unknown voice clip {key}")
    path = Path(clip["path"]).resolve()
    root = config.voice_dir().resolve()
    if root not in path.parents and path.parent != root:
        raise VoiceUnavailable("clip path is outside the voice store")
    if not path.exists():
        raise VoiceUnavailable("the cached clip file is gone; speak it again")
    return path.read_bytes()


# ---------------------------------------------------------------- speech-to-text


def transcribe(
    data: bytes, filename: str = "speech.webm", content_type: str = "audio/webm"
) -> dict[str, Any]:
    if not data:
        raise VoiceUnavailable("The recording was empty.")
    response = _http_post(
        f"{config.elevenlabs_base_url()}/speech-to-text",
        headers={"xi-api-key": _key()},
        files={"file": (filename or "speech.webm", data, content_type)},
        data={
            "model_id": config.elevenlabs_stt_model(),
            "tag_audio_events": "false",
            "diarize": "false",
        },
        timeout=config.elevenlabs_timeout(),
    )
    if response.status_code >= 400:
        raise VoiceUnavailable(f"ElevenLabs could not transcribe that: {_detail(response)}")
    body = response.json()
    text = (body.get("text") or "").strip()
    if not text:
        raise VoiceUnavailable("I heard audio but no words. Try again a little closer to the mic.")
    return {
        "text": text,
        "language": body.get("language_code") or body.get("language") or "",
        "confidence": body.get("language_probability"),
        "duration_seconds": body.get("audio_duration_secs"),
    }


# --------------------------------------------------------------- spoken wording

_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _ordinal(day: int) -> str:
    if 10 <= day % 100 <= 20:
        return f"{day}th"
    return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th') }"


def _spoken_date(match: re.Match[str]) -> str:
    try:
        value = datetime.strptime(match.group(0), "%Y-%m-%d")
    except ValueError:
        return match.group(0)
    return f"{_MONTHS[value.month - 1]} {_ordinal(value.day)}, {value.year}"


def _spoken_time(match: re.Match[str]) -> str:
    hour = int(match.group(1))
    minute = int(match.group(2))
    suffix = "AM" if hour < 12 else "PM"
    display = hour % 12 or 12
    if minute == 0:
        return f"{display} {suffix}"
    return f"{display}:{minute:02d} {suffix}"


def normalize_for_speech(text: str, limit: int = 900) -> str:
    """Turn written output into something a voice can say naturally."""
    value = text or ""
    value = re.sub(r"```.*?```", " ", value, flags=re.S)
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"https?://\S+", "the link", value)
    value = re.sub(r"^[#>\s]*(?:[-*+]|\d+[.)])\s+", "", value, flags=re.M)
    value = re.sub(r"[#*_]{1,3}([^*_#]+)[#*_]{1,3}", r"\1", value)
    value = value.replace("&", " and ").replace("%", " percent ")
    value = value.replace("→", " to ").replace("—", ", ").replace("–", ", ")
    value = value.replace("e.g.", "for example").replace("i.e.", "that is")
    value = value.replace("approx.", "about").replace("vs.", "versus")
    value = value.replace("+", " plus ")
    value = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _spoken_date, value)
    value = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*[AP]M)", _spoken_time, value)
    value = re.sub(r"[|]", ", ", value)
    value = re.sub(r"[*_#>]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"\s+([,.!?])", r"\1", value)
    if len(value) <= limit:
        return value
    # Cut on a sentence or clause boundary so the voice never stops mid-thought.
    window = value[:limit]
    for pattern in (r"[.!?]\s", r"[,;:]\s", r"\s"):
        matches = list(re.finditer(pattern, window))
        if matches:
            cut = matches[-1].start()
            if cut > limit * 0.55:
                return window[:cut].rstrip() + ("." if pattern.startswith("[.!?]") else "")
    return window.rstrip() + "."


def estimate_seconds(text: str) -> float:
    words = len(re.findall(r"\S+", text or ""))
    return round(max(0.8, words / 2.7), 1)


# --------------------------------------------------------------------- the persona

PERSONA = (
    "You are RADHA, a calm, warm, quietly confident operations assistant. "
    "You are speaking out loud, so answer in short natural sentences with contractions. "
    "Never use markdown, bullet points, emoji, headings or code. "
    "Lead with the answer, then one useful detail, then a short offer to go further. "
    "Stay under seventy words unless the user asks for detail. "
    "Use only the facts in the context block; if something is unknown, say so plainly."
)


def context_snapshot() -> dict[str, Any]:
    """Cheap, grounded facts the persona is allowed to use."""
    runs = repo.list_runs(6)
    pending = repo.list_approvals(pending_only=True)
    agents = repo.list_agents()
    return {
        "runs": [
            {
                "id": run["id"],
                "goal": run["goal"][:160],
                "status": run["status"],
                "created_at": run["created_at"],
            }
            for run in runs
        ],
        "pending_approvals": [
            {
                "id": item["id"],
                "agent": item["agent"],
                "action": item["action"],
                "run_id": item["run_id"],
            }
            for item in pending
        ],
        "agents": [
            {"name": spec.name, "status": spec.status, "capabilities": spec.capabilities}
            for spec in agents
        ],
        "enabled_agents": sum(1 for spec in agents if spec.status == "enabled"),
        "voice_engine": "ElevenLabs" if available() else "text only",
        "llm": "configured" if llm.available() else "offline",
    }


def _latest_run(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    return snapshot["runs"][0] if snapshot["runs"] else None


def _deterministic(message: str, snapshot: dict[str, Any]) -> tuple[str, str]:
    text = message.lower().strip()
    latest = _latest_run(snapshot)
    pending = snapshot["pending_approvals"]

    if re.search(r"\b(hi|hey|hello|namaste|good (morning|evening|afternoon))\b", text):
        count = len(snapshot["runs"])
        if count:
            return (
                f"Hey, I'm RADHA. I've got {count} run{'s' if count != 1 else ''} in memory, "
                f"and the newest one is {latest['status'].replace('_', ' ')}. "
                "What would you like me to look at?",
                "greeting",
            )
        return (
            "Hey, I'm RADHA. Give me a goal and I'll plan it, run it, and check the result "
            "before I call it done. What are we working on?",
            "greeting",
        )

    if re.search(r"\b(status|how('s| is) it|progress|going|update)\b", text):
        if latest is None:
            return ("Nothing has run yet. Say the word and I'll set up the first run.", "status")
        passed = repo.run_task_counts(latest["id"])
        return (
            f"The latest run is {latest['status'].replace('_', ' ')}. "
            f"{passed['passed']} of {passed['total']} tasks are verified"
            + (f", and {passed['failed']} failed." if passed["failed"] else ".")
            + (f" {len(pending)} sensitive action{'s are' if len(pending) != 1 else ' is'} waiting on your approval." if pending else ""),
            "status",
        )

    if re.search(r"\b(approv|permission|waiting|authoris|authoriz)\b", text):
        if not pending:
            return ("Nothing is waiting for approval right now. Everything sensitive is clear.", "approvals")
        first = pending[0]
        return (
            f"Yes, {len(pending)} thing{'s are' if len(pending) != 1 else ' is'} waiting. "
            f"The {first['agent']} agent wants to {first['action'].replace('_', ' ')} "
            f"on run {first['run_id']}. I can read you the details, or you can approve it "
            "from the Approvals page.",
            "approvals",
        )

    if re.search(r"\b(agent|agents|team|who)\b", text):
        names = ", ".join(agent["name"] for agent in snapshot["agents"][:6])
        return (
            f"I have {len(snapshot['agents'])} agents registered, and "
            f"{snapshot['enabled_agents']} are enabled right now. "
            f"That includes {names}. Each one only gets the tools you gave it.",
            "agents",
        )

    if re.search(r"\b(plan|next|step|do first)\b", text):
        if latest is None:
            return ("There's no plan yet. Tell me the goal and I'll draft one for you.", "plan")
        graph = repo.load_graph(latest["id"])
        ready = [task for task in graph.tasks if task.status in ("pending", "ready")]
        if ready:
            return (
                f"Next up is {ready[0].description.lower()}. "
                f"{len(ready)} task{'s' if len(ready) != 1 else ''} still need to run "
                f"on run {latest['id']}.",
                "plan",
            )
        return (f"Run {latest['id']} has no tasks left to run.", "plan")

    if re.search(r"\b(what can you do|help|capabilit|feature)\b", text):
        return (
            "I turn a plain-language goal into a plan, route each step to a specialist agent, "
            "then verify the output before anything downstream uses it. "
            "I can read documents, schedule work, draft and send email, and every sensitive "
            "action waits for your approval. Say something like, plan the joining formalities "
            "and email the student the checklist.",
            "help",
        )

    if re.search(r"\b(voice|speak|microphone|hear|listen)\b", text):
        return (
            f"You're hearing ElevenLabs, running on the {config.elevenlabs_model()} model. "
            "I transcribe with Scribe, answer from the live run state, and speak the reply. "
            "If a sentence sounds off, ask me to say it again.",
            "voice",
        )

    if re.search(r"\b(thank|thanks|cheers)\b", text):
        return ("Any time. I'll keep an eye on the run and flag anything that needs you.", "thanks")

    if latest and re.search(r"\b(run|last|recent|history|result)\b", text):
        counts = repo.run_task_counts(latest["id"])
        return (
            f"The most recent run was, {latest['goal'][:120]}. "
            f"It's {latest['status'].replace('_', ' ')}, with {counts['passed']} verified "
            f"task{'s' if counts['passed'] != 1 else ''} out of {counts['total']}.",
            "history",
        )

    return (
        "I can help with runs, approvals, plans and the agent team. "
        "Ask me for a status, or tell me a goal and I'll set it up.",
        "fallback",
    )


def settings_for(
    emotion: str = "warm", overrides: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Map a conversational register onto ElevenLabs voice settings."""
    preset = dict(persona.EMOTIONS.get(emotion, persona.EMOTIONS["warm"]))
    preset.pop("label", None)
    merged = {**DEFAULT_SETTINGS, **preset}
    merged["speed"] = config.voice_speed() * float(preset.get("speed", 1.0))
    if overrides:
        merged.update({key: value for key, value in overrides.items() if value is not None})
    return merged


def reply(
    message: str,
    *,
    session_id: str = "main",
    history: list[dict[str, str]] | None = None,
    speak: bool = True,
    emotion: str | None = None,
    settings: dict[str, Any] | None = None,
    user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Answer a spoken or typed message, and optionally voice the answer.

    The words come from ``app.persona`` (small talk, tools, memory); the delivery
    comes from the emotion that turn carries, so the tone and the content agree.
    """
    started = time.perf_counter()
    message = (message or "").strip()
    if not message:
        raise VoiceUnavailable("I didn't catch anything. Try again?")

    answer = persona.answer(message, history=history, user=user)
    text = re.sub(r"\s+", " ", answer["text"]).strip()
    chosen = emotion if emotion in persona.EMOTIONS else answer.get("emotion", "warm")

    speech: dict[str, Any] | None = None
    error: str | None = None
    if speak and available():
        try:
            speech = synthesize(text, settings=settings_for(chosen, settings))
        except VoiceUnavailable as exc:
            error = str(exc)

    latency = round((time.perf_counter() - started) * 1000, 1)
    repo.add_voice_turn(session_id, "user", message)
    repo.add_voice_turn(
        session_id,
        "radha",
        text,
        audio_key=speech["key"] if speech else None,
        latency_ms=latency,
    )
    return {
        "text": text,
        "intent": answer["intent"],
        "emotion": chosen,
        "sources": answer.get("sources", []),
        "source": answer.get("source", "context"),
        "action": answer.get("action"),
        "predictions": answer.get("predictions", []),
        "speech": speech,
        "error": error,
        "latency_ms": latency,
    }


def summarise_run(run_id: str) -> str:
    """A short spoken report for one run (used by the live monitor)."""
    run = repo.get_run(run_id)
    if run is None:
        raise VoiceUnavailable(f"unknown run {run_id}")
    graph = repo.load_graph(run_id)
    counts = repo.run_task_counts(run_id)
    failing = [task for task in graph.tasks if task.status == "failed"]
    parts = [
        f"Run {run_id} is {run['status'].replace('_', ' ')}.",
        f"{counts['passed']} of {counts['total']} tasks are verified.",
    ]
    if failing:
        parts.append(f"The first failure is on {failing[0].id}.")
    pending = [item for item in repo.list_approvals(run_id) if item["decision"] == "pending"]
    if pending:
        parts.append(f"{len(pending)} approval is waiting.")
    return " ".join(parts)


def clear_cache() -> dict[str, Any]:
    """Remove cached clips (admin maintenance)."""
    removed = 0
    root = config.voice_dir()
    for path in root.glob("*.mp3"):
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    repo.voice_clip_clear()
    return {"removed_files": removed}
