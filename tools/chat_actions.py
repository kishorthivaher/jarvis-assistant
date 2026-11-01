"""Safe execution of allowlisted AI-generated chat tool actions."""

import json
import re
from urllib.parse import urlsplit

from tools.web_search import search_web


_ACTION_RE = re.compile(
    r"<JARVIS_TOOL_ACTION>\\s*(\\{.*?\\})\\s*</JARVIS_TOOL_ACTION>",
    re.IGNORECASE | re.DOTALL,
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
    return " ".join(value.replace("\\x00", "").split())[:limit]


def process_ai_tool_action(reply):
    """Run only explicitly requested, allowlisted, read-only web searches."""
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

    result = search_web(query.strip(), max_results=5)
    if not isinstance(result, dict) or not result.get("success"):
        return "Sorry Boss, web search ippo temporarily unavailable. Konjam neram kazhichu try pannunga."

    items = result.get("results")
    if not isinstance(items, list):
        items = []
    if not items:
        return (
            f'Boss, "{query.strip()}"-ku useful instant search results kidaikkala. '
            "Vera keywords-la try pannalama?"
        )

    lines = [f'Boss, "{query.strip()}" search results:']
    added = 0
    for item in items[:5]:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"), 180)
        snippet = _clean_text(item.get("snippet"), 600)
        url = _safe_http_url(item.get("url"))
        if not title and not snippet:
            continue
        label = title or "Search result"
        # Escape Markdown link delimiters supplied by external result text.
        label = label.replace("[", "(").replace("]", ")")
        if url:
            lines.append(f"- [{label}]({url})")
        else:
            lines.append(f"- {label}")
        if snippet:
            lines.append(f"  {snippet}")
        added += 1

    if not added:
        return f'Boss, "{query.strip()}"-ku readable results kidaikkala.'

    lines.append(
        "Note: These are quick search results; open the source links to verify details."
    )
    return "\\n".join(lines)
