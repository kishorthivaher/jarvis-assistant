"""Domain rules for the JARVIS recommendation tracker.

This module validates a recommendation before it can be applied to the
paper ledger. It does not generate signals or submit broker orders.
"""
from decimal import Decimal, InvalidOperation

TARGET_STEPS = {
    "NIFTY": Decimal("5"),
    "BANKNIFTY": Decimal("10"),
    "SENSEX": Decimal("20"),
}
RECOMMENDATION_STATUSES = frozenset({
    "PENDING", "APPLIED", "CANCELLED", "NOT_TAKEN",
})


def _premium(value, field):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a positive premium.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid premium.") from exc
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{field} must be a finite positive premium.")
    if number.as_tuple().exponent < -4:
        raise ValueError(f"{field} supports at most four decimal places.")
    return number


def validate_target_range(underlying, entry_price, target_price):
    """Return normalized premium values after enforcing the user's index step."""
    market = str(underlying or "").strip().upper()
    if market not in TARGET_STEPS:
        raise ValueError("Underlying must be NIFTY, BANKNIFTY or SENSEX.")
    entry = _premium(entry_price, "Entry premium")
    target = _premium(target_price, "Target premium")
    maximum = entry + TARGET_STEPS[market]
    if target < entry or target > maximum:
        step = format(TARGET_STEPS[market], "f")
        raise ValueError(
            f"{market} target must be between entry premium and entry + {step} points."
        )
    return {
        "underlying": market,
        "entry_price": format(entry, "f"),
        "target_price": format(target, "f"),
        "maximum_target": format(maximum, "f"),
        "target_step": format(TARGET_STEPS[market], "f"),
    }


def validate_recommendation_status(status):
    normalized = str(status or "").strip().upper()
    if normalized not in RECOMMENDATION_STATUSES:
        raise ValueError("Invalid recommendation status.")
    return normalized


def can_transition_recommendation(current, target):
    """Only pending recommendations can be applied or cancelled."""
    source = validate_recommendation_status(current)
    destination = validate_recommendation_status(target)
    return source == "PENDING" and destination in {"APPLIED", "CANCELLED", "NOT_TAKEN"}
