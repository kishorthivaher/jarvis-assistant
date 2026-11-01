"""Web search tool for JARVIS using DuckDuckGo."""

import requests


def search_web(query, max_results=5):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query is required.")

    query = query.strip()

    if len(query) > 300:
        raise ValueError("Search query is too long.")

    max_results = max(1, min(int(max_results), 10))

    try:
        response = requests.get(
            "https://api.duckduckgo.com/",
            params={
                "q": query,
                "format": "json",
                "no_html": 1,
                "skip_disambig": 1
            },
            headers={"User-Agent": "JARVIS Assistant/1.0"},
            timeout=15
        )
        response.raise_for_status()
        data = response.json()

        results = []

        if data.get("AbstractText"):
            results.append({
                "title": data.get("Heading", query),
                "snippet": data["AbstractText"],
                "url": data.get("AbstractURL", "")
            })

        for item in data.get("RelatedTopics", []):
            if len(results) >= max_results:
                break

            if isinstance(item, dict) and item.get("Text"):
                results.append({
                    "title": item.get("Text", "")[:100],
                    "snippet": item.get("Text", ""),
                    "url": item.get("FirstURL", "")
                })

        return {
            "success": True,
            "query": query,
            "results": results,
            "message": (
                "Search completed."
                if results else "No instant results found."
            )
        }

    except (requests.RequestException, ValueError):
        return {
            "success": False,
            "query": query,
            "results": [],
            "message": "Web search is temporarily unavailable."
        }
