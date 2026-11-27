"""Fail-closed multi-timeframe market regime classification and candle evidence builder."""
from __future__ import annotations
import math
from collections.abc import Mapping, Sequence
from statistics import median
from typing import Any

from trading.indicators import IndicatorInputError, calculate_indicators, normalize_candles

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

def build_verified_regime_context(
    candles_15m: Sequence[Mapping[str, Any]] | None,
    candles_5m: Sequence[Mapping[str, Any]] | None,
    *,
    now_epoch: float,
) -> dict:
    """Derive server-side regime evidence from provider candles; never trust browser indicators."""
    now = _number(now_epoch)
    if now is None or now <= 0:
        return {"decision":"NO_TRADE","regime":"UNKNOWN","status":"unverified",
                "timeframe_alignment":False,"blockers":["SERVER_CLOCK_INVALID"],"mode":"READ_ONLY"}
    specs = (("15m", candles_15m, 900, 1800), ("5m", candles_5m, 300, 600))
    snapshots, blockers = {}, []
    for name, raw, duration, max_age in specs:
        try:
            rows = normalize_candles(raw or [], max_candles=2000)
            if len(rows) < 60:
                raise IndicatorInputError("Insufficient completed candle history.")
            indicators = calculate_indicators(rows)
            latest = indicators["latest"]
            atr_values = indicators["series"]["atr_14"]
            close = rows[-1]["close"]
            atr = latest.get("atr_14")
            prior_pct = [
                value / rows[index]["close"] * 100
                for index, value in enumerate(atr_values[:-1])
                if value is not None and rows[index]["close"] > 0
            ][-20:]
            timestamp = _number(rows[-1].get("timestamp"))
            if timestamp is None:
                raise IndicatorInputError("Candle timestamp is missing or invalid.")
            age = now - timestamp - duration
            if age < 0:
                raise IndicatorInputError("Latest candle is not confirmed complete.")
            if age > max_age:
                raise IndicatorInputError("Latest completed candle is stale.")
            baseline = median(prior_pct) if len(prior_pct) >= 10 else None
            if atr is None or baseline is None or baseline <= 0:
                raise IndicatorInputError("ATR volatility baseline is not ready.")
            snapshots[name] = {
                "status":"verified","completed_candles":True,
                "age_seconds":age,"max_age_seconds":max_age,
                "close":close,"ema_9":latest.get("ema_9"),
                "ema_20":latest.get("ema_20"),"adx_14":latest.get("adx_14"),
                "rsi_14":latest.get("rsi_14"),"vwap":latest.get("vwap"),
                "supertrend_direction":latest.get("supertrend_direction"),
                "atr_pct":atr / close * 100,"atr_pct_baseline":baseline,
                "last_candle_timestamp":timestamp,"candle_count":len(rows),
            }
        except (IndicatorInputError, TypeError, ValueError) as exc:
            blockers.append(f"{name.upper()}_CANDLE_EVIDENCE_INVALID:{str(exc)}")
    if blockers:
        return {"decision":"NO_TRADE","regime":"UNKNOWN","status":"unverified",
                "timeframe_alignment":False,"blockers":blockers,"mode":"READ_ONLY"}
    result = classify_market_regime(snapshots)
    result["timeframes"] = snapshots
    result["evidence_source"] = "server_verified_provider_candles"
    return result
