"""Fail-closed price-action checks for long option-premium entries.

This validator must receive candles for the selected option contract's premium,
not underlying-index candles. A confirmation is only one input to the central
paper-trade approval gate; it never approves a trade by itself.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _no_trade(*blockers: str) -> dict:
    return {
        "decision": "NO_TRADE",
        "confirmed": False,
        "pattern": None,
        "blockers": list(dict.fromkeys(blockers)),
        "mode": "PAPER",
        "live_orders_enabled": False,
    }


def evaluate_long_premium_breakout(
    candles: Sequence[Mapping[str, Any]] | None,
    *,
    now_epoch: float,
    timeframe_seconds: int = 300,
    max_age_seconds: int = 600,
    lookback: int = 20,
    minimum_volume_ratio: float = 1.2,
) -> dict:
    """Confirm a completed bullish breakout on option-premium candles only.

    The latest candle must close above every high in the preceding lookback,
    close bullishly in the top quarter of its range, and have volume at least
    minimum_volume_ratio times the preceding candles' average volume.
    Timestamp freshness is checked against the server clock.
    """
    now = _finite(now_epoch)
    if now is None or now <= 0:
        return _no_trade("SERVER_CLOCK_INVALID")
    for value, name, minimum in (
        (timeframe_seconds, "TIMEFRAME_SECONDS_INVALID", 1),
        (max_age_seconds, "MAX_AGE_SECONDS_INVALID", 1),
        (lookback, "LOOKBACK_INVALID", 5),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            return _no_trade(name)
    volume_ratio = _finite(minimum_volume_ratio)
    if volume_ratio is None or volume_ratio < 1:
        return _no_trade("MINIMUM_VOLUME_RATIO_INVALID")
    if not isinstance(candles, Sequence) or isinstance(candles, (str, bytes)):
        return _no_trade("OPTION_PREMIUM_CANDLES_MISSING")
    if len(candles) > 5000:
        return _no_trade("CANDLE_LIMIT_EXCEEDED")
    required = lookback + 1
    if len(candles) < required:
        return _no_trade("INSUFFICIENT_OPTION_PREMIUM_HISTORY")

    rows = []
    previous_timestamp = None
    for raw in candles:
        if not isinstance(raw, Mapping):
            return _no_trade("CANDLE_SHAPE_INVALID")
        row = {key: _finite(raw.get(key)) for key in ("open", "high", "low", "close", "volume", "timestamp")}
        if any(value is None for value in row.values()):
            return _no_trade("CANDLE_FIELD_MISSING_OR_INVALID")
        if min(row["open"], row["high"], row["low"], row["close"]) <= 0 or row["volume"] < 0:
            return _no_trade("CANDLE_VALUES_OUT_OF_RANGE")
        if row["high"] < max(row["open"], row["close"], row["low"]):
            return _no_trade("CANDLE_HIGH_INCONSISTENT")
        if row["low"] > min(row["open"], row["close"], row["high"]):
            return _no_trade("CANDLE_LOW_INCONSISTENT")
        timestamp = row["timestamp"]
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            return _no_trade("CANDLE_TIMESTAMPS_NOT_CHRONOLOGICAL")
        previous_timestamp = timestamp
        rows.append(row)

    latest = rows[-1]
    age = now - latest["timestamp"] - timeframe_seconds
    if age < 0:
        return _no_trade("LATEST_CANDLE_NOT_COMPLETED")
    if age > max_age_seconds:
        return _no_trade("OPTION_PREMIUM_DATA_STALE")

    prior = rows[-required:-1]
    prior_high = max(row["high"] for row in prior)
    average_volume = sum(row["volume"] for row in prior) / len(prior)
    if average_volume <= 0:
        return _no_trade("REFERENCE_VOLUME_UNAVAILABLE")
    current_range = latest["high"] - latest["low"]
    if current_range <= 0:
        return _no_trade("BREAKOUT_CANDLE_RANGE_INVALID")
    close_location = (latest["close"] - latest["low"]) / current_range
    actual_volume_ratio = latest["volume"] / average_volume

    blockers = []
    if latest["close"] <= prior_high:
        blockers.append("PRIOR_SWING_HIGH_NOT_BROKEN")
    if latest["close"] <= latest["open"] or close_location < 0.75:
        blockers.append("BULLISH_BREAKOUT_CANDLE_NOT_CONFIRMED")
    if actual_volume_ratio < volume_ratio:
        blockers.append("BREAKOUT_VOLUME_CONFIRMATION_FAILED")
    if blockers:
        return _no_trade(*blockers)

    return {
        "decision": "PRICE_ACTION_CONFIRMED",
        "confirmed": True,
        "pattern": "BULLISH_PREMIUM_BREAKOUT",
        "blockers": [],
        "evidence": {
            "source": "server_supplied_option_premium_candles",
            "lookback_bars": lookback,
            "prior_swing_high": round(prior_high, 6),
            "breakout_close": round(latest["close"], 6),
            "stop_reference_price": round(latest["low"], 6),
            "volume_ratio": round(actual_volume_ratio, 4),
            "minimum_volume_ratio": volume_ratio,
            "data_age_seconds": round(age, 3),
            "max_age_seconds": max_age_seconds,
            "timeframe_seconds": timeframe_seconds,
        },
        "mode": "PAPER",
        "live_orders_enabled": False,
        "approval_granted": False,
    }
