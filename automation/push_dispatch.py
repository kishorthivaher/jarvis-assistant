"""One-shot HTTP dispatcher entrypoint for a Render Cron Job."""
import os
import sys
import requests


def main():
    base_url = os.environ.get("JARVIS_BASE_URL", "").rstrip("/")
    token = os.environ.get("AUTOMATION_DISPATCH_TOKEN", "")
    if not base_url.startswith("https://") or not token:
        raise SystemExit("JARVIS_BASE_URL and AUTOMATION_DISPATCH_TOKEN are required.")
    response = requests.post(
        base_url + "/api/automation/push/dispatch",
        headers={"Authorization": "Bearer " + token},
        timeout=75,
    )
    if not response.ok:
        print("JARVIS reminder dispatch failed:", response.status_code, response.text[:300])
        raise SystemExit(1)
    print("JARVIS reminder dispatch:", response.text)


if __name__ == "__main__":
    main()
