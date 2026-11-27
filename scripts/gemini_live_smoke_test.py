#!/usr/bin/env python3
"""One-request, non-production smoke test for the configured Gemini API model."""

import json
import os
import sys
import urllib.error
import urllib.request


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = (os.environ.get("GEMINI_MODEL") or "gemini-3.8-flash").strip()

    if not api_key:
        print("SKIP: GEMINI_API_KEY GitHub Actions secret is not configured.")
        return 0
    if not model:
        print("FAIL: GEMINI_MODEL is empty.")
        return 2

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": "Reply with exactly: JARVIS_GEMINI_OK"}],
            }
        ],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 24},
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
            status = response.status
    except urllib.error.HTTPError as exc:
        # Do not print request headers, credentials, or the raw provider response.
        print(f"FAIL: Gemini API returned HTTP {exc.code}.")
        return 1
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"FAIL: Gemini request could not be completed ({type(exc).__name__}).")
        return 1

    try:
        text = "".join(
            part.get("text", "")
            for candidate in result.get("candidates", [])
            for part in candidate.get("content", {}).get("parts", [])
        ).strip()
    except (AttributeError, TypeError):
        text = ""

    if status == 200 and text == "JARVIS_GEMINI_OK":
        print(f"PASS: Gemini API responded successfully (model: {model}, HTTP {status}).")
        return 0

    print(f"FAIL: Gemini returned HTTP {status}, but the smoke-test response did not match.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
