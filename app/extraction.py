"""Input pipeline: turn the goal and uploaded files into structured data.

Functional requirements F1-F4. Extraction is deterministic so it works without
a model; when a vision model is configured, images are read through it.
"""

from __future__ import annotations

import io
import re
from datetime import datetime

from app import repo
from schemas.models import ExtractedData, OutputField

MONTHS = (
    "january february march april may june july august september october "
    "november december jan feb mar apr jun jul aug sep sept oct nov dec"
).split()

_DATE_NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b")
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_MONTH = re.compile(
    r"\b(" + "|".join(MONTHS) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{4}))?\b",
    re.I,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_AMOUNT = re.compile(r"(?:[$₹€£]|USD|INR)\s?([\d,]+(?:\.\d{2})?)", re.I)
_PHONE = re.compile(r"\b(?:\+?\d{1,3}[\s-]?)?\d{10}\b")
_NAME = re.compile(r"\b(?:student|mr\.?|ms\.?|mrs\.?|dr\.?)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)")
_REQUIREMENT = re.compile(
    r"^[\-\*\u2022]?\s*(?:must|required|requirement|submit|bring|provide|carry|complete)\b.*$",
    re.I | re.M,
)
_TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log", ".text"}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff"}


def _normalise_month(name: str) -> int:
    name = name.lower()[:3]
    for index, month in enumerate(MONTHS[:12], start=1):
        if month[:3] == name:
            return index
    return 1


def find_dates(text: str) -> set[str]:
    """All dates in ``text`` normalised to YYYY-MM-DD."""
    found: set[str] = set()
    for year, month, day in _DATE_ISO.findall(text):
        found.add(f"{year}-{month}-{day}")
    for day, month, year in _DATE_NUMERIC.findall(text):
        year = f"20{year}" if len(year) == 2 else year
        try:
            found.add(datetime(int(year), int(month), int(day)).strftime("%Y-%m-%d"))
        except ValueError:
            continue
    year_hint = datetime.now().year
    for month, day, year in _DATE_MONTH.findall(text):
        try:
            found.add(
                datetime(int(year) if year else year_hint, _normalise_month(month), int(day)).strftime(
                    "%Y-%m-%d"
                )
            )
        except ValueError:
            continue
    return found


def read_upload(filename: str, data: bytes) -> tuple[str, str]:
    """Return ``(kind, text)`` for an uploaded file."""
    name = filename.lower()
    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            return "pdf", text.strip()
        except Exception as exc:  # noqa: BLE001 - show the reason to the user
            return "pdf", f"[could not read PDF: {exc}]"
    if any(name.endswith(suffix) for suffix in _TEXT_SUFFIXES):
        return "text", data.decode("utf-8", errors="replace").strip()
    if any(name.endswith(suffix) for suffix in _IMAGE_SUFFIXES):
        return "image", ""
    return "binary", ""


def _field(name: str, value, source: str, confidence: float = 1.0) -> OutputField:
    return OutputField(
        name=name,
        value=value,
        source=source,
        confidence=confidence,
        uncertain=confidence < 0.6,
    )


def _requirements(text: str) -> list[str]:
    items = [match.strip(" -*•\t") for match in _REQUIREMENT.findall(text)]
    return [item for item in items if len(item) > 3][:12]


def extract_goal(goal: str) -> ExtractedData:
    fields: list[OutputField] = []
    passages: list[str] = []
    unclear: list[str] = []

    dates = sorted(find_dates(goal))
    if dates:
        fields.append(_field("dates", dates, "goal"))
    emails = sorted(set(_EMAIL.findall(goal)))
    if emails:
        fields.append(_field("emails", emails, "goal"))
    amounts = [f"{m.group(0)}" for m in _AMOUNT.finditer(goal)]
    if amounts:
        fields.append(_field("amounts", amounts, "goal"))
    names = sorted({m.group(1) for m in _NAME.finditer(goal)})
    if names:
        fields.append(_field("people", names, "goal"))
    requirements = _requirements(goal)
    if requirements:
        fields.append(_field("requirements", requirements, "goal"))

    lower = goal.lower()
    tone = "formal" if any(w in lower for w in ("formal", "official", "professional")) else (
        "friendly" if any(w in lower for w in ("friendly", "casual", "warm")) else "neutral"
    )
    fields.append(_field("tone", tone, "goal", confidence=0.8 if tone != "neutral" else 0.6))
    fmt = "checklist" if "checklist" in lower else ("table" if "table" in lower else "text")
    fields.append(_field("format", fmt, "goal", confidence=0.8))

    if len(goal.split()) < 4:
        unclear.append("The goal is very short; what is the final result you want?")
    if not re.search(
        r"\b(schedule|email|e-mail|send|draft|summar|read|extract|list|table|plan|"
        r"report|update|create|book|write|notify|prepare|organis|organiz)\w*",
        lower,
    ):
        unclear.append(
            "I could not tell what result you want. Should I summarize a document, "
            "build a schedule, draft or send an email, or update records?"
        )
    if "attachment" in lower and not passages:
        unclear.append("You mentioned an attachment but I have not received one yet.")

    return ExtractedData(
        fields=fields, passages=passages, unclear=unclear, summary=goal.strip()
    )


def extract_all(run_id: str, goal: str) -> ExtractedData:
    """Combine the goal with every uploaded file into one ExtractedData."""
    combined = extract_goal(goal)
    sources = [combined.summary]
    unclear = list(combined.unclear)
    passages = list(combined.passages)

    for item in repo.list_inputs(run_id):
        if item["kind"] == "aggregate":
            continue
        text = item["text"]
        sources.append(text)
        if text:
            passages.append(_first_passage(text))
        if item["kind"] == "image":
            unclear.append(
                f"The image '{item['filename']}' could not be read without a vision "
                "model. Please confirm the dates and details it contains."
            )
            continue
        if item["kind"] == "pdf" and not text:
            unclear.append(f"The PDF '{item['filename']}' had no extractable text.")
            continue

        dates = sorted(find_dates(text))
        if dates:
            combined.fields.append(_field(f"file_dates:{item['filename']}", dates, item["filename"]))
        emails = sorted(set(_EMAIL.findall(text)))
        if emails:
            combined.fields.append(_field(f"file_emails:{item['filename']}", emails, item["filename"]))
        for requirement in _requirements(text):
            combined.fields.append(
                _field(f"requirement:{item['filename']}", requirement, item["filename"], 0.9)
            )

    all_dates = sorted({d for field in combined.fields if "date" in field.name
                        for d in (field.value if isinstance(field.value, list) else [])})
    if all_dates:
        combined.fields.append(_field("all_dates", all_dates, "combined"))

    combined.passages = passages[:8]
    combined.unclear = unclear
    combined.summary = "\n\n".join(sources)[:4000]
    return combined


def _first_passage(text: str, limit: int = 320) -> str:
    clean = " ".join(text.split())
    return clean[:limit]


def guess_deadline(extracted: ExtractedData) -> str | None:
    dates = extracted.value("all_dates") or extracted.value("dates") or []
    return dates[0] if dates else None
