"""Internet and device tools.

Two capabilities the assistant was missing:

``web``     search the internet, read a page as text, and pull a Wikipedia
            summary. No API key is required, and a failed provider falls back
            instead of failing the task.
``device``  inspect the machine and, with explicit approval and control mode,
            launch allowlisted applications, open paths, or run a command.

Every handler returns a dict and never raises for ordinary failures: the agent
layer turns errors into evidence, so a blocked site should read as a result,
not an exception. Anything that changes the machine is approval-gated in the
registry *and* checked against ``app.privileges`` here.
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from app import audit, config, privileges
from tools.registry import ToolDef, register

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
SEARCH_TIMEOUT = 15


# --------------------------------------------------------------------- helpers


def _strip_html(value: str) -> str:
    value = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>", "\n", value)
    value = re.sub(r"(?i)</(p|div|li|h[1-6])>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"[ \t\r\f\v]+", " ", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _unwrap(url: str) -> str:
    """DuckDuckGo wraps results in /l/?uddg=...; return the real destination."""
    if "uddg=" in url:
        try:
            parsed = parse_qs(urlparse(url).query)
            if parsed.get("uddg"):
                return unquote(parsed["uddg"][0])
        except ValueError:
            return url
    if url.startswith("//"):
        return "https:" + url
    return url


def _public_url(url: str) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    host = urlparse(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError):
        return False
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return False
        if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
            return False
    return True


def _get(url: str, *, timeout: float = SEARCH_TIMEOUT, **kwargs: Any) -> httpx.Response:
    return httpx.get(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        timeout=timeout,
        follow_redirects=True,
        **kwargs,
    )


# ------------------------------------------------------------------ web search


def _duckduckgo_html(query: str, limit: int) -> list[dict[str, str]]:
    response = httpx.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query, "kl": "us-en"},
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        timeout=SEARCH_TIMEOUT,
        follow_redirects=True,
    )
    response.raise_for_status()
    text = response.text
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', text, re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', text, re.S)
    results = []
    for index, (href, title) in enumerate(links[:limit]):
        snippet = _strip_html(snippets[index]) if index < len(snippets) else ""
        results.append(
            {
                "title": _strip_html(title)[:180],
                "url": _unwrap(html.unescape(href)),
                "snippet": snippet[:400],
            }
        )
    return results


def _duckduckgo_instant(query: str, limit: int) -> list[dict[str, str]]:
    response = _get(
        "https://api.duckduckgo.com/",
        params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
    )
    data = response.json()
    results: list[dict[str, str]] = []
    if data.get("AbstractText"):
        results.append(
            {
                "title": data.get("Heading") or query,
                "url": data.get("AbstractURL") or "",
                "snippet": data["AbstractText"][:400],
            }
        )
    for topic in data.get("RelatedTopics", []):
        if len(results) >= limit:
            break
        if isinstance(topic, dict) and topic.get("Text"):
            results.append(
                {
                    "title": topic.get("Text", "")[:120],
                    "url": topic.get("FirstURL", ""),
                    "snippet": topic.get("Text", "")[:400],
                }
            )
    return results[:limit]


def _wikipedia_search(query: str, limit: int) -> list[dict[str, str]]:
    response = _get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "format": "json",
            "srlimit": limit,
        },
    )
    results = []
    for item in response.json().get("query", {}).get("search", []):
        title = item.get("title", "")
        results.append(
            {
                "title": title,
                "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                "snippet": _strip_html(item.get("snippet", ""))[:400],
            }
        )
    return results


def search(query: str, limit: int = 5) -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        return {"ok": False, "error": "empty query", "results": []}
    if not config.web_enabled():
        return {"ok": False, "error": "web access is disabled (RADHA_WEB=off)", "results": []}
    limit = max(1, min(int(limit), 10))

    providers = (
        ("duckduckgo", _duckduckgo_html),
        ("duckduckgo-instant", _duckduckgo_instant),
        ("wikipedia", _wikipedia_search),
    )
    errors: list[str] = []
    for name, provider in providers:
        try:
            results = [item for item in provider(query, limit) if item.get("url") or item.get("snippet")]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            errors.append(f"{name}: {type(exc).__name__}")
            continue
        if results:
            return {"ok": True, "query": query, "provider": name, "results": results[:limit]}
        errors.append(f"{name}: no results")
    return {
        "ok": False,
        "query": query,
        "results": [],
        "error": "no provider returned results (" + ", ".join(errors) + ")",
    }


def fetch(url: str, max_chars: int = 4000) -> dict[str, Any]:
    if not config.web_enabled():
        return {"ok": False, "error": "web access is disabled (RADHA_WEB=off)"}
    if not _public_url(url):
        return {"ok": False, "error": "only public http(s) URLs can be read"}
    try:
        response = _get(url, timeout=20)
    except httpx.HTTPError as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    content_type = response.headers.get("content-type", "")
    if "html" not in content_type and "text" not in content_type and "json" not in content_type:
        return {"ok": False, "error": f"unsupported content type: {content_type}"}
    text = _strip_html(response.text)
    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", response.text)
    return {
        "ok": True,
        "url": str(response.url),
        "status": response.status_code,
        "title": _strip_html(title_match.group(1))[:200] if title_match else "",
        "text": text[: max(500, int(max_chars))],
        "characters": len(text),
    }


def wikipedia(query: str) -> dict[str, Any]:
    if not config.web_enabled():
        return {"ok": False, "error": "web access is disabled (RADHA_WEB=off)"}
    try:
        results = _wikipedia_search(query, 1)
        if not results:
            return {"ok": False, "error": "nothing found"}
        title = results[0]["title"]
        summary = _get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{title.replace(' ', '_')}"
        )
        data = summary.json()
        return {
            "ok": True,
            "title": data.get("title", title),
            "extract": data.get("extract", ""),
            "url": data.get("content_urls", {}).get("desktop", {}).get("page", results[0]["url"]),
        }
    except (httpx.HTTPError, ValueError) as exc:
        # Wikipedia rate-limits shared addresses (HTTP 429). Fall back to a search
        # result so a lookup still answers instead of erroring.
        fallback = search(f"{query} wikipedia", 2)
        if fallback.get("ok") and fallback.get("results"):
            top = fallback["results"][0]
            return {
                "ok": True,
                "title": top.get("title", query),
                "extract": top.get("snippet", ""),
                "url": top.get("url", ""),
                "provider": "duckduckgo",
                "note": "Wikipedia was rate-limited; this is a search extract.",
            }
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def open_url(url: str) -> dict[str, Any]:
    privileges.require("control", f"open {url}")
    import re
    import webbrowser

    value = (url or "").strip()
    if not re.match(r"^https?://", value, re.I):
        if re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?", value, re.I):
            value = f"https://{value}"
        else:
            return {"ok": False, "error": "only http(s) URLs can be opened"}
    opened = webbrowser.open(value)
    audit.log("web.opened", value[:200], actor="user")
    return {"ok": bool(opened), "url": value}


# --------------------------------------------------------------------- handlers


def _web(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    if action == "search":
        result = search(str(args.get("query", "")), int(args.get("limit", 5)))
        if result.get("ok"):
            audit.log(
                "tool.web.search",
                f"{result['query'][:120]} ({result['provider']}, {len(result['results'])} results)",
                run_id=run_id,
                actor="tool",
            )
        return result
    if action == "fetch":
        return fetch(str(args.get("url", "")), int(args.get("max_chars", 4000)))
    if action == "wikipedia":
        return wikipedia(str(args.get("query", "")))
    if action == "open":
        return open_url(str(args.get("url", "")))
    return {"ok": False, "error": f"unknown web action {action}"}


def _device(args: dict[str, Any], run_id: str, action: str) -> dict[str, Any]:
    try:
        if action == "info":
            return {"ok": True, **privileges.info()}
        if action == "processes":
            return {"ok": True, "processes": privileges.processes(int(args.get("limit", 15)))}
        if action == "open_app":
            return privileges.open_app(str(args.get("name", "")))
        if action == "open_path":
            return privileges.open_path(str(args.get("path", "")))
        if action == "command":
            return privileges.run_command(str(args.get("command", "")))
    except privileges.DevicePermissionError as exc:
        return {"ok": False, "error": str(exc), "blocked": True}
    return {"ok": False, "error": f"unknown device action {action}"}


def register_system_tools() -> None:
    register(
        ToolDef(
            name="web",
            description="Search the internet, read a public page, or look something up on Wikipedia.",
            handler=_web,
            actions=("search", "fetch", "wikipedia", "open"),
            sensitive_actions={"open"},
        )
    )
    register(
        ToolDef(
            name="device",
            description="Inspect this computer, launch a known app, open a path, or run a command.",
            handler=_device,
            actions=("info", "processes", "open_app", "open_path", "command"),
            sensitive_actions={"open_app", "open_path", "command"},
        )
    )
