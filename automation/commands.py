"""Deterministic natural-language parsing for JARVIS reminders."""

import re
from datetime import timedelta

_NUMBER_WORDS = {
    "oru": 1, "onnu": 1, "one": 1,
    "rendu": 2, "irandu": 2, "two": 2,
    "moonnu": 3, "moonu": 3, "three": 3,
    "naalu": 4, "nalu": 4, "four": 4,
    "anju": 5, "ainthu": 5, "five": 5,
    "aaru": 6, "six": 6, "ezhu": 7, "seven": 7,
    "ettu": 8, "eight": 8, "onpathu": 9, "nine": 9,
    "pathu": 10, "ten": 10,
}
_NUMBER_PATTERN = "|".join(
    re.escape(word) for word in sorted(_NUMBER_WORDS, key=len, reverse=True)
)
_DURATION_RE = re.compile(
    rf"(?P<amount>\d{{1,4}}|{_NUMBER_PATTERN})\s*"
    r"(?P<unit>seconds?|secs?|minit(?:e?s?)?|nimid(?:am|athula|athil)?|"
    r"minutes?|mins?|min|"
    r"hours?|hrs?|hr|mani(?:neram|nerathula|nerathil)?|"
    r"days?|naal|நொடி(?:யில்|களில்)?|நிமிட(?:ம்|த்தில்|த்துல)?|"
    r"மணி(?:நேரத்தில்|நேரத்துல|க்கு)?|நாள்(?:களில்)?)"
    r"(?:\s*(?:kalichu|kalichi|later|from\s+now|after|la|இல்|ல்|கழித்து|கழிச்சு|பிறகு))?",
    re.IGNORECASE,
)
_REMINDER_INTENT_RE = re.compile(
    r"\b(?:remind(?:er)?|remind\s+me|set\s+(?:a\s+)?reminder|"
    r"notify\s+me|notification|nyabagam|ninaivu|nyabaga\s+paduthu)\b|"
    r"நினைவூட்டு|நினைவூட்டல்|நினைவுபடுத்து|அறிவிப்பு",
    re.IGNORECASE,
)
_BOILERPLATE_RE = re.compile(
    r"\b(?:jarvis|boss|please|set|create|add|make|a|an|the|"
    r"reminder|remind|me|to|for|in|after|later|from|now|"
    r"enaku|enakku|ennaku|nu|kodu|kudu|koduu|kodunga|pannu|pannunga|"
    r"innum|ippo|oru|one|test|இன்னும்|எனக்கு|நினைவூட்டு|நினைவூட்டல்|"
    r"நினைவுபடுத்து|கொடு|கொடுங்கள்)\b",
    re.IGNORECASE,
)


def parse_reminder_command(message):
    """Return reminder details, or None for ordinary chat."""
    if not isinstance(message, str) or not message.strip():
        return None
    original = message.strip()
    if not _REMINDER_INTENT_RE.search(original):
        return None
    duration = _DURATION_RE.search(original)
    if not duration:
        return {"needs_time": True}

    amount_text = duration.group("amount").casefold()
    amount = int(amount_text) if amount_text.isdigit() else _NUMBER_WORDS.get(amount_text)
    if not amount or amount <= 0:
        return {"needs_time": True}

    unit = duration.group("unit").casefold()
    if unit.startswith(("second", "sec", "நொடி")):
        delay = timedelta(seconds=amount)
    elif unit.startswith(("minute", "min", "nimid", "நிமிட")):
        delay = timedelta(minutes=amount)
    elif unit.startswith(("hour", "hr", "mani", "மணி")):
        delay = timedelta(hours=amount)
    else:
        delay = timedelta(days=amount)

    title = original[:duration.start()] + " " + original[duration.end():]
    title = re.sub(
        r"\b(?:remind\s+me\s+to|reminder\s+(?:for|to)|notify\s+me\s+to)\b",
        " ", title, flags=re.IGNORECASE,
    )
    title = _BOILERPLATE_RE.sub(" ", title)
    # Python's word-boundary tokenization is ASCII-oriented for these Tamil
    # words, so remove Tamil command scaffolding explicitly.
    for phrase in ("இன்னும்", "எனக்கு", "நினைவூட்டு", "நினைவூட்டல்",
                   "நினைவுபடுத்து", "கொடு", "கொடுங்கள்", "அறிவிப்பு"):
        title = title.replace(phrase, " ")
    title = re.sub(r"[,:;.!?]+", " ", title)
    title = re.sub(r"\s+", " ", title).strip(" -")
    if not title:
        return {"needs_title": True, "delay": delay}
    return {"title": title[:160], "delay": delay}
