"""Safe, deterministic execution of explicitly requested chat tools."""

import json
import re
from urllib.parse import urlsplit

from tools.web_search import search_web


_ACTION_RE = re.compile(
    r"<JARVIS_TOOL_ACTION>\s*(\{.*?\})\s*</JARVIS_TOOL_ACTION>",
    re.IGNORECASE | re.DOTALL,
)

# Match explicit search commands at the beginning of a message. This avoids
# depending on the language model to remember to emit a hidden action marker.
_SEARCH_PREFIXES = (
    r"search\s+(?:the\s+)?internet\s+for\s+",
    r"search\s+(?:the\s+)?web\s+for\s+",
    r"search\s+online\s+for\s+",
    r"look\s+up\s+(?:online\s+)?",
    r"find\s+(?:me\s+)?online\s+",
    r"google\s+",
    r"internet[- ]la\s+search\s+(?:pannu|pannunga|sei|seyyu)\s+",
    r"web[- ]la\s+search\s+(?:pannu|pannunga|sei|seyyu)\s+",
    r"online[- ]la\s+thedu\s+",
    r"online[- ]la\s+search\s+(?:pannu|pannunga)\s+",
)
_SEARCH_PREFIX_RE = re.compile(
    r"^(?:" + "|".join(_SEARCH_PREFIXES) + r")",
    re.IGNORECASE,
)
_TRAILING_INSTRUCTIONS_RE = re.compile(
    r"\s+(?:and\s+)?(?:give|show|provide|return)\s+me\s+"
    r"(?:the\s+)?\d*\s*(?:results?|links?|headlines?).*$",
    re.IGNORECASE,
)


def _safe_http_url(value):
    if not isinstance(value, str) or len(value) > 2000:
        return ""
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return value.strip()


def _clean_text(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", "").split())[:limit]


def extract_explicit_search_query(user_message):
    """Return a search query only when the user explicitly asks to search."""
    if not isinstance(user_message, str):
        return None
    message = user_message.strip()
    if not message or len(message) > 10000:
        return None

    match = _SEARCH_PREFIX_RE.match(message)
    if not match:
        return None

    query = message[match.end():].strip().strip(" \"'“”‘’?!.,")
    query = _TRAILING_INSTRUCTIONS_RE.sub("", query).strip()
    query = re.sub(r"\s+(?:with\s+)?links?\s*$", "", query, flags=re.IGNORECASE)
    query = query.strip(" \"'“”‘’?!.,")
    if not query or len(query) > 300:
        return None
    return query


def _format_search_results(query, result):
    if not isinstance(result, dict) or not result.get("success"):
        return (
            "Sorry Boss, web search ippo temporarily unavailable. "
            "Konjam neram kazhichu try pannunga."
        )

    items = result.get("results")
    if not isinstance(items, list):
        items = []
    if not items:
        return (
            f'Boss, "{query}"-ku search results kidaikkala. '
            "Vera keywords-la try pannalama?"
        )

    lines = [f'Boss, "{query}" search results:']
    added = 0
    for item in items[:5]:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"), 180)
        snippet = _clean_text(item.get("snippet"), 600)
        url = _safe_http_url(item.get("url"))
        if not title and not snippet:
            continue
        label = (title or "Search result").replace("[", "(").replace("]", ")")
        lines.append(f"- [{label}]({url})" if url else f"- {label}")
        if snippet:
            lines.append(f"  {snippet}")
        published = _clean_text(item.get("published"), 100)
        if published:
            lines.append(f"  Published: {published}")
        added += 1

    if not added:
        return f'Boss, "{query}"-ku readable results kidaikkala.'

    lines.append(
        "Note: Search summaries are brief; open the source links to verify details."
    )
    return "\n".join(lines)


def process_explicit_web_search(user_message):
    """Run deterministic search for a clear, explicit user search command.

    Returns None for ordinary chat so the existing AI conversation can proceed.
    """
    query = extract_explicit_search_query(user_message)
    if query is None:
        return None
    try:
        result = search_web(query, max_results=5)
    except Exception:
        return (
            "Sorry Boss, web search ippo temporarily unavailable. "
            "Konjam neram kazhithu try pannunga."
        )
    return _format_search_results(query, result)


def process_ai_tool_action(reply):
    """Keep support for allowlisted model-generated actions as a fallback."""
    if not isinstance(reply, str):
        return reply

    match = _ACTION_RE.search(reply)
    if not match:
        return reply

    try:
        action = json.loads(match.group(1))
    except (TypeError, ValueError):
        return "Boss, search request details clear-a illa. Enna search pannanum-nu sollunga."

    if not isinstance(action, dict) or action.get("action") != "web_search":
        return reply

    query = action.get("query")
    if not isinstance(query, str) or not query.strip() or len(query.strip()) > 300:
        return "Boss, web search-ku valid-aana topic sollunga."

    try:
        result = search_web(query.strip(), max_results=5)
    except Exception:
        result = {"success": False, "results": []}
    return _format_search_results(query.strip(), result)
