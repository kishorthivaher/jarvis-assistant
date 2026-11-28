"""Server-side regime/OI/premium evidence router for paper strategies.

This module validates one narrow setup only: a completed bullish breakout in
the selected option premium, aligned with the provider-verified underlying
regime and option-chain OI. It is not a probability model or trade approval.
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any


STRATEGY_ID = "MOMENTUM_BREAKOUT"
SUPPORTED_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "SENSEX"}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def validate_momentum_breakout_strategy(
    regime: Mapping[str, Any] | None,
    oi_context: Mapping[str, Any] | None,
    price_action_context: Mapping[str, Any] | None,
    *,
    intended_direction: str,
    now_epoch: float,
) -> dict:
    """Validate a server-sourced option-premium breakout without approving it."""
    regime = regime if isinstance(regime, Mapping) else {}
    oi_context = oi_context if isinstance(oi_context, Mapping) else {}
    price_action_context = (
        price_action_context if isinstance(price_action_context, Mapping) else {}
    )
    direction = str(intended_direction or "").strip().upper()
    expected = {
        "LONG_CALL": ("STRONG_BULLISH", "CE"),
        "LONG_PUT": ("STRONG_BEARISH", "PE"),
    }.get(direction)
    blockers: list[str] = []
    now = _finite(now_epoch)
    if now is None or now <= 0:
        blockers.append("STRATEGY_SERVER_CLOCK_INVALID")
    if expected is None:
        blockers.append("STRATEGY_DIRECTION_INVALID")

    expected_regime, expected_side = expected if expected else ("UNKNOWN", "UNKNOWN")
    if (regime.get("status") != "verified"
            or regime.get("evidence_source") != "server_verified_provider_candles"
            or regime.get("regime") != expected_regime
            or regime.get("timeframe_alignment") is not True):
        blockers.append("STRATEGY_REGIME_NOT_VERIFIED_OR_NOT_ALIGNED")

    timeframes = regime.get("timeframes")
    timeframes = timeframes if isinstance(timeframes, Mapping) else {}
    for name, expected_max in (("15m", 1800.0), ("5m", 600.0)):
        snapshot = timeframes.get(name)
        if not isinstance(snapshot, Mapping):
            blockers.append(f"STRATEGY_{name.upper()}_EVIDENCE_MISSING")
            continue
        age = _finite(snapshot.get("age_seconds"))
        max_age = _finite(snapshot.get("max_age_seconds"))
        if (snapshot.get("status") != "verified"
                or snapshot.get("completed_candles") is not True
                or age is None or age < 0 or age > expected_max
                or max_age is None or max_age <= 0 or age > max_age):
            blockers.append(f"STRATEGY_{name.upper()}_EVIDENCE_STALE_OR_INVALID")

    expected_count = oi_context.get("expected_contract_count")
    verified_count = oi_context.get("verified_quote_count")
    if (oi_context.get("status") != "verified"
            or oi_context.get("decision") != "OI_SUPPORTS"
            or oi_context.get("direction_aligned") is not True
            or oi_context.get("intended_direction") != direction
            or isinstance(expected_count, bool) or not isinstance(expected_count, int)
            or expected_count <= 0
            or isinstance(verified_count, bool) or not isinstance(verified_count, int)
            or verified_count != expected_count):
        blockers.append("STRATEGY_OPTION_CHAIN_OI_NOT_COMPLETE_AND_ALIGNED")

    pa = price_action_context
    validation = pa.get("validation")
    validation = validation if isinstance(validation, Mapping) else {}
    pa_evidence = validation.get("evidence")
    pa_evidence = pa_evidence if isinstance(pa_evidence, Mapping) else {}
    underlying = str(pa.get("underlying") or "").strip().upper()
    side = str(pa.get("option_type") or "").strip().upper()
    expiry = str(pa.get("expiry") or "").strip()
    symbol = str(pa.get("trading_symbol") or "").strip().upper()
    code = str(pa.get("scrip_code") or "").strip().upper()
    strike = _finite(pa.get("strike_price"))
    segment = "BFO_" if underlying == "SENSEX" else "NFO_"
    pa_age = _finite(pa_evidence.get("data_age_seconds"))
    pa_max_age = _finite(pa_evidence.get("max_age_seconds"))
    if not (
        pa.get("status") == "verified"
        and pa.get("source") == "indstocks_verified_active_contract"
        and pa.get("read_only") is True
        and pa.get("live_orders_enabled") is False
        and underlying in SUPPORTED_UNDERLYINGS
        and side == expected_side
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", expiry)
        and strike is not None and strike > 0
        and re.fullmatch(r"[A-Z0-9]+(?:CE|PE)", symbol)
        and symbol.startswith(underlying) and symbol.endswith(expected_side)
        and re.fullmatch(r"(?:NFO|BFO)_\d+", code)
        and code.startswith(segment)
        and validation.get("decision") == "PRICE_ACTION_CONFIRMED"
        and validation.get("confirmed") is True
        and validation.get("approval_granted") is False
        and validation.get("pattern") == "BULLISH_PREMIUM_BREAKOUT"
        and pa_evidence.get("source") == "server_supplied_option_premium_candles"
        and pa_evidence.get("timeframe_seconds") == 300
        and now is not None and pa_age is not None and pa_max_age is not None
        and 0 <= pa_age <= pa_max_age <= 600
    ):
        blockers.append("STRATEGY_OPTION_PREMIUM_BREAKOUT_NOT_VERIFIED")

    blockers = list(dict.fromkeys(blockers))
    validated = not blockers
    return {
        "status": "validated" if validated else "unverified",
        "validated": validated,
        "strategy": STRATEGY_ID if validated else None,
        "direction": direction if expected else None,
        "regime": expected_regime if expected else None,
        "pattern": "BULLISH_PREMIUM_BREAKOUT" if validated else None,
        "source": "server_verified_strategy_router" if validated else None,
        "blockers": blockers,
        "approval_granted": False,
        "mode": "PAPER",
        "live_orders_enabled": False,
    }
