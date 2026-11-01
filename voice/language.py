"""JARVIS language and script detection."""

import unicodedata


def detect_script(text):
    if not isinstance(text, str) or not text.strip():
        return "unknown"

    tamil_count = 0
    latin_count = 0

    for char in text:
        if not char.isalpha():
            continue

        name = unicodedata.name(char, "")

        if "TAMIL" in name:
            tamil_count += 1
        elif "LATIN" in name:
            latin_count += 1

    if tamil_count and latin_count:
        return "mixed"

    if tamil_count:
        return "tamil"

    if latin_count:
        return "latin"

    return "unknown"
