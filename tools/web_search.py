"""Read-only web/news search helpers for JARVIS."""

import re
import xml.etree.ElementTree as ET

import requests


BING_NEWS_RSS_URL = "https://www.bing.com/news/search"
DUCKDUCKGO_API_URL = "https://api.duckduckgo.com/"


def _clean(value, limit=2000):
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", "").split())[:limit]


def _news_search(query, max_results):
    """Fetch public news headlines through Bing's RSS endpoint."""
    response = requests.get(
        BING_NEWS_RSS_URL,
        params={"q": query, "format": "rss"},
        headers={"User-Agent": "Mozilla/5.0 (compatible; JARVIS/1.0)"},
        timeout=15,
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    results = []
    for item in root.findall(".//item"):
        title = _clean(item.findtext("title"))
        url = _clean(item.findtext("link"), 2000)
        snippet = _clean(item.findtext("description"), 1000)
        if not title or not url:
            continue
        results.append({
            "title": title,
            "snippet": snippet,
            "url": url,
            "published": _clean(item.findtext("pubDate"), 100),
        })
        if len(results) >= max_results:
            break
    return results


def _instant_search(query, max_results):
    """Fallback to DuckDuckGo's public Instant Answer endpoint."""
    response = requests.get(
        DUCKDUCKGO_API_URL,
        params={
            "q": query,
            "format": "json",
            "no_html": 1,
            "skip_disambig": 1,
        },
        headers={"User-Agent": "JARVIS Assistant/1.0"},
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    results = []

    if data.get("AbstractText") and data.get("AbstractURL"):
        results.append({
            "title": _clean(data.get("Heading") or query, 180),
            "snippet": _clean(data.get("AbstractText"), 1000),
            "url": _clean(data.get("AbstractURL"), 2000),
        })

    def add_topics(topics):
        for item in topics:
            if len(results) >= max_results:
                return
            if isinstance(item, dict):
                if isinstance(item.get("Topics"), list):
                    add_topics(item["Topics"])
                    continue
                title = _clean(item.get("Text"), 180)
                url = _clean(item.get("FirstURL"), 2000)
                if title and url:
                    results.append({
                        "title": title,
                        "snippet": title,
                        "url": url,
                    })

    add_topics(data.get("RelatedTopics", []))
    return results[:max_results]


def search_web(query, max_results=5):
    """Return search results, preferring a news feed for current-news queries."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query is required.")

    query = query.strip()
    if len(query) > 300:
        raise ValueError("Search query is too long.")

    max_results = max(1, min(int(max_results), 10))
    news_query = bool(re.search(
        r"\b(news|latest|today|current|recent|updates|headlines)\b",
        query,
        re.IGNORECASE,
    ))
    source = "DuckDuckGo"

    try:
        if news_query:
            results = _news_search(query, max_results)
            if results:
                source = "Bing News RSS"
            else:
                results = _instant_search(query, max_results)
        else:
            results = _instant_search(query, max_results)

        return {
            "success": True,
            "query": query,
            "results": results[:max_results],
            "message": "Search completed." if results else "No results found.",
            "source": source,
        }
    except (requests.RequestException, ET.ParseError, ValueError):
        # If the preferred news source is down, make one best-effort fallback.
        if news_query:
            try:
                results = _instant_search(query, max_results)
                return {
                    "success": True,
                    "query": query,
                    "results": results[:max_results],
                    "message": "Search completed." if results else "No results found.",
                    "source": "DuckDuckGo",
                }
            except (requests.RequestException, ValueError):
                pass
        return {
            "success": False,
            "query": query,
            "results": [],
            "message": "Web search is temporarily unavailable.",
            "source": source,
        }
