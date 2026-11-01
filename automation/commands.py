"""Deterministic multilingual parsing for JARVIS relative-time reminders.

The parser intentionally handles common Tamil, Tanglish and English forms
without requiring a second paid/extra LLM request. Ambiguous requests ask for
clarification rather than inventing a due time.
"""

import re
from datetime import timedelta


_NUMBER_WORDS = {
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    # Tanglish
    "oru": 1, "onnu": 1, "ondru": 1,
    "rendu": 2, "irandu": 2, "erandu": 2,
    "moonnu": 3, "moonu": 3, "munu": 3, "moondru": 3,
    "naalu": 4, "nalu": 4, "naanku": 4,
    "anju": 5, "ainthu": 5,
    "aaru": 6, "ezhu": 7, "elu": 7, "ettu": 8,
    "onpathu": 9, "ombathu": 9, "pathu": 10,
    # Tamil script
    "ஒரு": 1, "ஒன்று": 1, "ஒன்னு": 1,
    "இரண்டு": 2, "ரெண்டு": 2,
    "மூன்று": 3, "மூணு": 3,
    "நான்கு": 4, "நாலு": 4,
    "ஐந்து": 5, "அஞ்சு": 5,
    "ஆறு": 6, "ஏழு": 7, "எட்டு": 8,
    "ஒன்பது": 9, "ஒம்பது": 9, "பத்து": 10,
}
_NUMBER_PATTERN = "|".join(
    re.escape(word)
    for word in sorted(_NUMBER_WORDS, key=len, reverse=True)
)
_AMOUNT_PATTERN = rf"(?P<amount>\d{{1,4}}|{_NUMBER_PATTERN})"

_DURATION_RE = re.compile(
    _AMOUNT_PATTERN + r"\s*"
    r"(?P<unit>"
    r"seconds?|secs?|sec|"
    r"minutes?|minute|mins?|min|"
    r"hours?|hour|hrs?|hr|"
    r"days?|day|weeks?|week|"
    r"secs?|"
    r"second(?:s)?|"
    r"nimid(?:am|athula|athile|athil|athukku)?|"
    r"nimish(?:am|athula|athile|athil|athukku)?|"
    r"minit(?:e?s?|athula|athile|athil|athukku)?|"
    r"mani(?:\\s*neram|\\s*nerathula|\\s*nerathile|\\s*nerathil|ku|க்கு)?|"
    r"naal(?:la|ukku)?|vaaram|"
    r"நொடி(?:யில்|களில்|க்கு|க்குள்)?|"
    r"விநாடி(?:யில்|களில்|க்கு|க்குள்)?|"
    r"வினாடி(?:யில்|களில்|க்கு|க்குள்)?|"
    r"செகண்ட்(?:களில்|க்கு)?|"
    r"நிமிட(?:ம்|த்தில்|த்துல|த்தில|த்துக்குள்|த்திற்கு)?|"
    r"நிமிஷ(?:ம்|த்தில்|த்துல|த்தில|த்துக்குள்|த்திற்கு)?|"
    r"மணி(?:நேரம்|நேரத்தில்|நேரத்துல|நேரத்தில|க்கு|க்குள்)?|"
    r"நாள்(?:களில்|க்கு|க்குள்)?|வார(?:த்தில்|த்துல|ம்)"
    r")"
    r"(?:\s*(?:la|le|kulla|kul|kalichu|kalichi|"
    r"later|from\s+now|after| கழித்து|கழிச்சு|அப்புறம்|பிறகு|"
    r"இல்|ல்|க்குள்))?",
    re.IGNORECASE,
)

_REMINDER_INTENT_RE = re.compile(
    r"\b(?:remind(?:er)?|remind\s+me|set\s+(?:a\s+)?reminder|"
    r"notify\s+me|notification|notify|alert|alarm|"
    r"nyabagam|ninaivu|nyabaga\s+paduthu|marakkama|"
    r"sollu|sollunga|kodu|kudunga)\b|"
    r"நினைவூட்டு|நினைவூட்டல்|நினைவுபடுத்து|ஞாபகப்படுத்து|"
    r"ஞாபகம்\s*படுத்து|மறக்காமல்|மறந்துடாத|"
    r"சொல்லு|சொல்லுங்க|நினைவில்\s*வை",
    re.IGNORECASE,
)

_BOILERPLATE_RE = re.compile(
    r"\b(?:jarvis|boss|please|set|create|add|make|a|an|the|"
    r"reminder|remind|me|to|for|in|after|later|from|now|"
    r"enaku|enakku|ennaku|nu|kodu|kudu|koduu|kodunga|kudunga|"
    r"pannu|pannunga|sollu|sollunga|nyabagam|ninaivu|"
    r"nyabaga|paduthu|marakkama|notification|notify|alert|alarm|"
    r"innum|ippo|oru|one|ஒரு|இன்னும்|எனக்கு|நினைவூட்டு|நினைவூட்டல்|"
    r"நினைவுபடுத்து|ஞாபகப்படுத்து|ஞாபகம்|படுத்து|மறக்காமல்|"
    r"மறந்துடாத|சொல்லு|சொல்லுங்க|கொடு|கொடுங்கள்)\b",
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
    amount = (
        int(amount_text)
        if amount_text.isdigit()
        else _NUMBER_WORDS.get(amount_text)
    )
    if not amount or amount <= 0:
        return {"needs_time": True}

    unit = duration.group("unit").casefold()
    if unit.startswith((
        "second", "sec", "நொடி", "விநாடி", "வினாடி", "செகண்ட்"
    )):
        delay = timedelta(seconds=amount)
    elif unit.startswith((
        "minute", "min", "nimid", "nimish", "minit", "நிமிட", "நிமிஷ"
    )):
        delay = timedelta(minutes=amount)
    elif unit.startswith(("hour", "hr", "mani", "மணி")):
        delay = timedelta(hours=amount)
    elif unit.startswith(("week", "வார")):
        delay = timedelta(weeks=amount)
    else:
        delay = timedelta(days=amount)

    title = original[:duration.start()] + " " + original[duration.end():]
    title = re.sub(
        r"\b(?:remind\s+me\s+to|reminder\s+(?:for|to)|"
        r"notify\s+me\s+to|set\s+(?:a\s+)?reminder\s+to)\b",
        " ", title, flags=re.IGNORECASE,
    )
    title = _BOILERPLATE_RE.sub(" ", title)
    for phrase in (
        "இன்னும்", "எனக்கு", "நினைவூட்டு", "நினைவூட்டல்",
        "நினைவுபடுத்து", "ஞாபகப்படுத்து", "ஞாபகம்", "படுத்து",
        "மறக்காமல்", "மறந்துடாத", "சொல்லு", "சொல்லுங்க",
        "கொடு", "கொடுங்கள்",
    ):
        title = title.replace(phrase, " ")

    title = re.sub(r"[,:;.!?]+", " ", title)
    title = re.sub(r"\s+", " ", title).strip(" -")
    if not title:
        return {"needs_title": True, "delay": delay}

    return {"title": title[:160], "delay": delay}
