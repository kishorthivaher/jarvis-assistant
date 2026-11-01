"""Reliable extraction and lookup of explicit JARVIS user preferences."""

import re


CATEGORY_ALIASES = {
    "movie": "favorite_movie",
    "actor": "favorite_actor",
    "bike": "favorite_bike",
    "car": "favorite_car",
    "colour": "favorite_colour",
    "color": "favorite_colour",
    "food": "favorite_food",
    "phone": "favorite_phone",
    "game": "favorite_game",
    "sport": "favorite_sport",
    "team": "favorite_team",
}

FAVORITE_WORD = (
    r"(?:favorite|favourite|fav|favrate|favrite|favoutre|favourtie)"
)
CATEGORY_PATTERN = (
    r"(movie|actor|bike|car|colour|color|food|phone|game|sport|team)"
)
QUESTION_ONLY_VALUES = {
    "is", "what", "which", "who", "where", "when", "why",
    "how", "ethu", "enna", "yaar", "edhu",
}


def _category_key(value):
    return CATEGORY_ALIASES.get(value.casefold())


def extract_favorite_preference(message):
    """Extract an explicitly stated favorite, including common Tanglish forms.

    Examples:
      "My favourite colour is red"
      "My favourite bike MT"
      "ennoda favrate color red"
    """
    if not isinstance(message, str) or not message.strip():
        return None

    pattern = (
        rf"\b(?:my|ennoda|enoda|enathu)\s+"
        rf"{FAVORITE_WORD}\s+{CATEGORY_PATTERN}"
        rf"\s+(?:(?:is)\s+|[=:]\s*)?"
        rf"(.+?)\s*[.!?]*$"
    )
    match = re.search(pattern, message.strip(), re.IGNORECASE)
    if not match:
        return None

    category = match.group(1).casefold()
    value = match.group(2).strip().strip(" \\t.,!?;:")
    if not value or value.casefold() in QUESTION_ONLY_VALUES:
        return None
    if len(value) > 200:
        return None

    key = _category_key(category)
    return (key, value) if key else None


def favorite_question_key(message):
    """Identify favorite/preference questions for deterministic DB answers."""
    if not isinstance(message, str) or not message.strip():
        return None

    text = message.casefold()
    has_favorite_marker = re.search(rf"\\b{FAVORITE_WORD}\\b", text)
    has_question_cue = re.search(
        r"\\b(?:what|whats|what's|tell|which|ennoda|enoda|enathu|ethu|edhu)\\b",
        text,
    )
    if not has_favorite_marker and not has_question_cue:
        return None

    match = re.search(rf"\\b{CATEGORY_PATTERN}\\b", text)
    if not match:
        return None
    return _category_key(match.group(1))
