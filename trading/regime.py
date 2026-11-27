"""Fail-closed multi-timeframe market regime classification."""
from __future__ import annotations
import math
from collections.abc import Mapping
from typing import Any

REQUIRED = ("close", "ema_9", "ema_20", "adx_14", "rsi_14", "vwap",
            "supertrend_direction", "atr_pct", "atr_pct_baseline")

def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None

def _read_timeframe(name: str, value: Any):
    blockers = []
    if not isinstance(value, Mapping):
        return None, [f"{name.upper()}_SNAPSHOT_MISSING"]
    if value.get("status") != "verified":
        blockers.append(f"{name.upper()}_DATA_NOT_VERIFIED")
    if value.get("completed_candles") is not True:
        blockers.append(f"{name.upper()}_CANDLES_NOT_CONFIRMED_COMPLETE")
    age, max_age = _number(value.get("age_seconds")), _number(value.get("max_age_seconds"))
    if age is None or age < 0 or max_age is None or max_age <= 0 or age > max_age:
        blockers.append(f"{name.upper()}_DATA_STALE_OR_AGE_UNKNOWN")
    result = {}
    for field in REQUIRED:
        number = _number(value.get(field))
        if number is None:
            blockers.append(f"{name.upper()}_{field.upper()}_MISSING_OR_INVALID")
        else:
            result[field] = number
    direction = value.get("supertrend_direction")
    if isinstance(direction, bool) or direction not in (-1, 1):
        blockers.append(f"{name.upper()}_SUPERTREND_DIRECTION_INVALID")
    if not 0 <= result.get("rsi_14", -1) <= 100:
        blockers.append(f"{name.upper()}_RSI_OUT_OF_RANGE")
    if not 0 <= result.get("adx_14", -1) <= 100:
        blockers.append(f"{name.upper()}_ADX_OUT_OF_RANGE")
    if result.get("atr_pct", 0) <= 0 or result.get("atr_pct_baseline", 0) <= 0:
        blockers.append(f"{name.upper()}_ATR_CONTEXT_INVALID")
    if blockers:
        return None, blockers
    result["supertrend_direction"] = direction
    return result, []

def _direction(s):
    if (s["ema_9"] > s["ema_20"] and s["close"] > s["vwap"]
        and 52 <= s["rsi_14"] <= 72 and s["adx_14"] >= 20
        and s["supertrend_direction"] == 1):
        return "BULLISH"
    if (s["ema_9"] < s["ema_20"] and s["close"] < s["vwap"]
        and 28 <= s["rsi_14"] <= 48 and s["adx_14"] >= 20
        and s["supertrend_direction"] == -1):
        return "BEARISH"
    return None

def classify_market_regime(timeframes: Mapping[str, Any] | None) -> dict:
    """Classify verified 15m and 5m context. Missing/ambiguous inputs fail closed."""
    if not isinstance(timeframes, Mapping):
        timeframes = {}
    fifteen, b15 = _read_timeframe("15m", timeframes.get("15m"))
    five, b5 = _read_timeframe("5m", timeframes.get("5m"))
    blockers = b15 + b5
    if blockers:
        return {"decision":"NO_TRADE","regime":"UNKNOWN","status":"unverified",
                "timeframe_alignment":False,"blockers":list(dict.fromkeys(blockers)),
                "mode":"READ_ONLY"}
    snapshots = (fifteen, five)
    if any(s["atr_pct"] / s["atr_pct_baseline"] >= 2.0 for s in snapshots):
        return {"decision":"NO_TRADE","regime":"HIGH_VOLATILITY","status":"verified",
                "timeframe_alignment":False,"blockers":["VOLATILITY_SPIKE_BLOCKS_ENTRIES"],
                "mode":"READ_ONLY"}
    directions = (_direction(fifteen), _direction(five))
    if directions == ("BULLISH", "BULLISH"):
        regime = "STRONG_BULLISH"
    elif directions == ("BEARISH", "BEARISH"):
        regime = "STRONG_BEARISH"
    else:
        narrow = all(abs(s["ema_9"]-s["ema_20"])/s["close"] <= 0.0015
                     and 45 <= s["rsi_14"] <= 55 for s in snapshots)
        weak = all(s["adx_14"] < 18 for s in snapshots)
        if narrow and weak:
            regime = "SIDEWAYS"
        elif all(s["adx_14"] < 20 for s in snapshots):
            regime = "LOW_MOMENTUM"
        else:
            return {"decision":"NO_TRADE","regime":"UNKNOWN","status":"unverified",
                    "timeframe_alignment":False,
                    "blockers":["TIMEFRAME_DIRECTION_CONFLICT_OR_UNCONFIRMED"],
                    "mode":"READ_ONLY"}
    tradable = regime in {"STRONG_BULLISH", "STRONG_BEARISH"}
    return {"decision":"CONTEXT_CONFIRMED" if tradable else "NO_TRADE",
            "regime":regime,"status":"verified","timeframe_alignment":tradable,
            "directions":{"15m":directions[0],"5m":directions[1]},
            "blockers":[] if tradable else [f"{regime}_AUTOMATIC_NO_TRADE"],
            "mode":"READ_ONLY"}
