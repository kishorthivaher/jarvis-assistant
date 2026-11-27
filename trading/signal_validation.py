"""Conservative multi-layer validation for long-option paper candidates.

Missing provider data is a hard validation failure. This module deliberately
never manufactures a probability and never authorizes broker orders.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def option_chain_context(strikes: Mapping[str, Any]) -> dict:
    """Aggregate CE/PE OI and locate top OI walls from normalized chain rows."""
    if not isinstance(strikes, Mapping) or not strikes:
        return {"complete": False, "reason": "OPTION_CHAIN_MISSING"}
    ce_oi = pe_oi = ce_change = pe_change = 0.0
    ce_count = pe_count = 0
    calls, puts = [], []
    for raw_strike, legs in strikes.items():
        strike = _finite(raw_strike)
        if strike is None or strike <= 0 or not isinstance(legs, Mapping):
            continue
        ce = legs.get("ce") or legs.get("call")
        pe = legs.get("pe") or legs.get("put")
        if isinstance(ce, Mapping):
            oi = _finite(ce.get("oi", ce.get("open_interest")))
            change = _finite(ce.get("oi_change", ce.get("change_oi", ce.get("change_in_oi"))))
            if oi is not None and oi >= 0:
                ce_oi += oi
                ce_count += 1
                calls.append({"strike": strike, "oi": oi, "oi_change": change})
            if change is not None:
                ce_change += change
        if isinstance(pe, Mapping):
            oi = _finite(pe.get("oi", pe.get("open_interest")))
            change = _finite(pe.get("oi_change", pe.get("change_oi", pe.get("change_in_oi"))))
            if oi is not None and oi >= 0:
                pe_oi += oi
                pe_count += 1
                puts.append({"strike": strike, "oi": oi, "oi_change": change})
            if change is not None:
                pe_change += change
    if not ce_count or not pe_count or ce_oi <= 0:
        return {"complete": False, "reason": "OI_DATA_INCOMPLETE"}
    return {
        "complete": True, "total_ce_oi": ce_oi, "total_pe_oi": pe_oi,
        "ce_oi_change": ce_change, "pe_oi_change": pe_change,
        "pcr": pe_oi / ce_oi,
        "resistance_walls": sorted(calls, key=lambda x: x["oi"], reverse=True)[:3],
        "support_walls": sorted(puts, key=lambda x: x["oi"], reverse=True)[:3],
    }


def validate_oi_alignment(chain: Mapping[str, Any], *, spot_price, side: str,
                         max_wall_distance_pct: float = 0.35) -> dict:
    """Reject a long CE/PE setup facing a nearby, building opposing OI wall."""
    spot = _finite(spot_price)
    side = str(side or "").upper()
    if spot is None or spot <= 0 or side not in {"CE", "PE"}:
        return {"valid": False, "reason": "OI_SPOT_OR_SIDE_MISSING"}
    if not isinstance(chain, Mapping) or not chain.get("complete"):
        return {"valid": False, "reason": "OI_CONTEXT_INCOMPLETE"}
    walls = chain.get("resistance_walls" if side == "CE" else "support_walls") or []
    eligible = [
        wall for wall in walls if isinstance(wall, Mapping)
        and _finite(wall.get("strike")) is not None
        and _finite(wall.get("oi")) is not None
        and _finite(wall.get("oi_change")) is not None
    ]
    if not eligible:
        return {"valid": False, "reason": "OI_WALL_DATA_INCOMPLETE"}
    if side == "CE":
        opposing = [w for w in eligible if float(w["strike"]) >= spot and float(w["oi_change"]) > 0]
        nearest = min(opposing, key=lambda w: float(w["strike"]), default=None)
        distance = None if nearest is None else (float(nearest["strike"]) - spot) / spot * 100
    else:
        opposing = [w for w in eligible if float(w["strike"]) <= spot and float(w["oi_change"]) > 0]
        nearest = max(opposing, key=lambda w: float(w["strike"]), default=None)
        distance = None if nearest is None else (spot - float(nearest["strike"])) / spot * 100
    reasons = []
    if nearest is not None and distance <= max_wall_distance_pct:
        reasons.append("CE_OPPOSING_RESISTANCE_WALL" if side == "CE" else "PE_OPPOSING_SUPPORT_WALL")
    pcr = _finite(chain.get("pcr"))
    ce_change = _finite(chain.get("ce_oi_change"))
    pe_change = _finite(chain.get("pe_oi_change"))
    if pcr is None or ce_change is None or pe_change is None:
        reasons.append("PCR_OR_OI_CHANGE_INCOMPLETE")
    elif side == "CE" and pcr < 0.65 and ce_change > 0:
        reasons.append("PCR_CALL_HEAVY_OPPOSING_CE")
    elif side == "PE" and pcr > 1.45 and pe_change > 0:
        reasons.append("PCR_PUT_HEAVY_OPPOSING_PE")
    return {
        "valid": not reasons, "reasons": reasons,
        "reason": reasons[0] if reasons else None,
        "nearest_opposing_wall": nearest, "distance_pct": distance,
        "pcr": pcr,
    }


def _epoch_timestamp(value: Any) -> float | None:
    numeric = _finite(value)
    if numeric is not None:
        return numeric / 1000.0 if numeric > 10_000_000_000 else numeric
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                return None
            return parsed.timestamp()
        except ValueError:
            return None
    return None


def validate_feed(feed: Mapping[str, Any] | None, *, now: float | None = None,
                  max_age_seconds: int = 90) -> tuple[bool, str | None]:
    """Require provider timestamp and complete data; receive time is not enough."""
    if not isinstance(feed, Mapping):
        return False, "FEED_UNAVAILABLE"
    if feed.get("complete") is not True:
        return False, "FEED_INCOMPLETE"
    timestamp = _epoch_timestamp(feed.get("provider_timestamp"))
    if timestamp is None:
        return False, "PROVIDER_TIMESTAMP_MISSING"
    current = datetime.now(timezone.utc).timestamp() if now is None else float(now)
    timestamps = [timestamp]
    if feed.get("require_spot_timestamp"):
        spot_timestamp = _epoch_timestamp(feed.get("spot_provider_timestamp"))
        if spot_timestamp is None:
            return False, "SPOT_PROVIDER_TIMESTAMP_MISSING"
        timestamps.append(spot_timestamp)
    for source_timestamp in timestamps:
        age = current - source_timestamp
        if age < -5:
            return False, "PROVIDER_TIMESTAMP_IN_FUTURE"
        if age > max_age_seconds:
            return False, "STALE_MARKET_DATA"
    return True, None


def validate_price_action(*, candles, vwap, previous_day_high,
                           previous_day_low, direction, now=None,
                           max_age_seconds=90) -> dict:
    """Validate last completed candle against VWAP and prior-day levels."""
    if not isinstance(candles, list) or len(candles) < 2:
        return {"valid": False, "reason": "PRICE_ACTION_CANDLES_MISSING"}
    candle = candles[-2]  # Last completed candle; final row may still be forming.
    if not isinstance(candle, Mapping):
        return {"valid": False, "reason": "INVALID_PRICE_ACTION_CANDLE"}
    candle_timestamp = _epoch_timestamp(candle.get("timestamp"))
    current = datetime.now(timezone.utc).timestamp() if now is None else float(now)
    if candle_timestamp is None:
        return {"valid": False, "reason": "CANDLE_TIMESTAMP_MISSING"}
    if current - candle_timestamp > max_age_seconds:
        return {"valid": False, "reason": "STALE_PRICE_ACTION_CANDLES"}
    values = {key: _finite(candle.get(key)) for key in ("open", "high", "low", "close")}
    vw, pdh, pdl = map(_finite, (vwap, previous_day_high, previous_day_low))
    if any(value is None for value in values.values()) or any(
        value is None for value in (vw, pdh, pdl)
    ):
        return {"valid": False, "reason": "PRICE_ACTION_LEVELS_INCOMPLETE"}
    o, h, l, c = values["open"], values["high"], values["low"], values["close"]
    if h < max(o, c, l) or l > min(o, c, h) or h <= l:
        return {"valid": False, "reason": "INVALID_PRICE_ACTION_CANDLE"}
    body = abs(c - o)
    upper = h - max(o, c)
    lower = min(o, c) - l
    direction = str(direction).upper()
    if direction == "BULLISH":
        confirmed = c > vw and c > o and lower >= body and c > pdl
    elif direction == "BEARISH":
        confirmed = c < vw and c < o and upper >= body and c < pdh
    else:
        return {"valid": False, "reason": "INVALID_SIGNAL_DIRECTION"}
    return {"valid": bool(confirmed), "reason": None if confirmed else "PRICE_ACTION_NOT_CONFIRMED",
            "close": c, "vwap": vw, "previous_day_high": pdh, "previous_day_low": pdl}


def validate_option_conditions(*, iv, iv_percentile, iv_change_pct, theta, premium,
                               expiry_minutes, spread_pct, premium_candle_timestamp,
                               now=None, max_iv_percentile=85.0,
                               max_theta_premium_ratio=0.04,
                               minimum_expiry_minutes=90,
                               maximum_spread_pct=3.0) -> dict:
    values = [_finite(v) for v in (iv, iv_percentile, iv_change_pct, theta, premium,
                                    expiry_minutes, spread_pct)]
    if any(v is None for v in values) or _epoch_timestamp(premium_candle_timestamp) is None:
        return {"valid": False, "reasons": ["OPTIONS_DATA_INCOMPLETE"]}
    iv, iv_rank, iv_change_pct, theta, premium, expiry_minutes, spread_pct = values
    current = datetime.now(timezone.utc).timestamp() if now is None else float(now)
    if current - _epoch_timestamp(premium_candle_timestamp) > 90:
        return {"valid": False, "reasons": ["STALE_OPTION_PREMIUM_CANDLES"]}
    reasons = []
    if not 0 <= iv_rank <= 100 or iv < 0 or premium <= 0 or expiry_minutes < 0:
        return {"valid": False, "reasons": ["INVALID_OPTIONS_DATA"]}
    if iv_rank >= max_iv_percentile:
        reasons.append("IV_TOO_HIGH")
    if iv_change_pct <= -5.0:
        reasons.append("IV_CRUSH_RISK")
    if abs(theta) / premium >= max_theta_premium_ratio:
        reasons.append("THETA_DECAY_TOO_HIGH")
    if expiry_minutes <= minimum_expiry_minutes:
        reasons.append("TOO_CLOSE_TO_EXPIRY")
    if spread_pct < 0 or spread_pct >= maximum_spread_pct:
        reasons.append("SPREAD_TOO_WIDE")
    return {"valid": not reasons, "reasons": reasons}


def calculate_dynamic_option_stop(*, entry_premium, premium_atr,
                                  atr_multiplier=1.5, bid=None, ask=None) -> float:
    entry, atr, multiplier = map(_finite, (entry_premium, premium_atr, atr_multiplier))
    if entry is None or atr is None or multiplier is None or entry <= 0 or atr <= 0 or multiplier <= 0:
        raise ValueError("DYNAMIC_STOP_INPUT_INVALID")
    bid_value, ask_value = _finite(bid), _finite(ask)
    spread_floor = 0.0
    if bid_value is not None and ask_value is not None:
        if bid_value <= 0 or ask_value < bid_value:
            raise ValueError("OPTION_BID_ASK_INVALID")
        spread_floor = (ask_value - bid_value) * 2
    distance = max(atr * multiplier, spread_floor)
    stop = round(entry - distance, 2)
    if stop <= 0 or stop >= entry:
        raise ValueError("DYNAMIC_STOP_OUT_OF_RANGE")
    return stop


def consecutive_side_stoplosses(trades, side: str) -> int:
    """Count latest consecutive STOP_LOSS exits for CE or PE only."""
    side = str(side or "").upper()
    if side not in {"CE", "PE"}:
        raise ValueError("INVALID_OPTION_SIDE")
    rows = sorted(
        (row for row in trades if isinstance(row, Mapping)
         and str(row.get("side", "")).upper() == side),
        key=lambda row: float(row.get("closed_at", row.get("updated_at", 0)) or 0),
        reverse=True,
    )
    count = 0
    for row in rows:
        if str(row.get("exit_reason", "")).upper() != "STOP_LOSS":
            break
        count += 1
    return count


def validate_complete_setup(*, feed, option_chain, candles, vwap,
                            previous_day_high, previous_day_low, direction,
                            option_conditions, side, spot_price=None, recent_trades=(),
                            max_consecutive_stoplosses=2, now=None):
    """Fail-closed validation; a setup is never a calibrated probability."""
    reasons = []
    fresh, feed_reason = validate_feed(feed, now=now)
    if not fresh:
        reasons.append(feed_reason)
    chain = option_chain_context((option_chain or {}).get("strikes", {}))
    if not chain.get("complete"):
        reasons.append(chain.get("reason", "OPTION_CHAIN_INCOMPLETE"))
    oi_alignment = validate_oi_alignment(chain, spot_price=spot_price, side=side)
    if not oi_alignment["valid"]:
        reasons.extend(oi_alignment.get("reasons") or [oi_alignment.get("reason")])
    price = validate_price_action(
        candles=candles, vwap=vwap, previous_day_high=previous_day_high,
        previous_day_low=previous_day_low, direction=direction, now=now,
    )
    if not price["valid"]:
        reasons.append(price["reason"])
    option = validate_option_conditions(**(
        {**option_conditions, "now": now} if option_conditions else {
            "iv": None, "iv_percentile": None, "iv_change_pct": None, "theta": None,
            "premium": None, "expiry_minutes": None, "spread_pct": None,
            "premium_candle_timestamp": None, "now": now,
        }
    ))
    reasons.extend(option["reasons"])
    losses = consecutive_side_stoplosses(recent_trades, side)
    if losses >= max_consecutive_stoplosses:
        reasons.append(f"{str(side).upper()}_STOPLOSS_COOLDOWN")
    return {
        "valid": not reasons, "reasons": list(dict.fromkeys(reasons)),
        "market_context": chain, "oi_alignment": oi_alignment,
        "price_action": price, "option_conditions": option,
        "consecutive_side_stoplosses": losses,
        "probability": None, "probability_status": "unvalidated",
        "live_orders_enabled": False,
    }
