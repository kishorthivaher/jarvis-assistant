"""Fail-closed fusion of server-verified regime, OI and premium price action."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

from trading.decision_engine import evaluate_paper_trade_approval
from trading.strategy_router import validate_momentum_breakout_strategy
from trading.liquidity import evaluate_option_contract_liquidity


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _verified_price_action(context: Mapping[str, Any], direction: str) -> bool:
    """Accept only an explicit server-verified active option contract + validator result."""
    expected_side = "CE" if direction == "LONG_CALL" else "PE"
    validation = context.get("validation")
    validation = validation if isinstance(validation, Mapping) else {}
    evidence = validation.get("evidence")
    evidence = evidence if isinstance(evidence, Mapping) else {}
    symbol = str(context.get("trading_symbol") or "").strip().upper()
    code = str(context.get("scrip_code") or "").strip().upper()
    underlying = str(context.get("underlying") or "").strip().upper()
    side = str(context.get("option_type") or "").strip().upper()
    expiry = str(context.get("expiry") or "").strip()
    strike = _finite(context.get("strike_price"))
    return bool(
        context.get("status") == "verified"
        and context.get("source") == "indstocks_verified_active_contract"
        and context.get("read_only") is True
        and context.get("live_orders_enabled") is False
        and underlying in {"NIFTY", "BANKNIFTY", "SENSEX"}
        and side == expected_side
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", expiry)
        and strike is not None and strike > 0
        and re.fullmatch(r"[A-Z0-9]+(?:CE|PE)", symbol)
        and symbol.startswith(underlying) and symbol.endswith(expected_side)
        and re.fullmatch(r"(?:NFO|BFO)_\d+", code)
        and code.startswith("BFO_" if underlying == "SENSEX" else "NFO_")
        and validation.get("decision") == "PRICE_ACTION_CONFIRMED"
        and validation.get("confirmed") is True
        and validation.get("approval_granted") is False
        and evidence.get("source") == "server_supplied_option_premium_candles"
    )


def evaluate_combined_market_context(
    regime: Mapping[str, Any] | None,
    oi_context: Mapping[str, Any] | None,
    *,
    intended_direction: str,
    now_epoch: float,
    price_action_context: Mapping[str, Any] | None = None,
    liquidity_context: Mapping[str, Any] | None = None,
    risk_context: Mapping[str, Any] | None = None,
) -> dict:
    """Fuse provider evidence; strategy/risk/probability remain independent closed gates."""
    regime = regime if isinstance(regime, Mapping) else {}
    oi_context = oi_context if isinstance(oi_context, Mapping) else {}
    price_action_context = (
        price_action_context if isinstance(price_action_context, Mapping) else {}
    )
    liquidity_context = liquidity_context if isinstance(liquidity_context, Mapping) else {}
    risk_context = risk_context if isinstance(risk_context, Mapping) else {}
    direction = str(intended_direction or "").strip().upper()
    if direction not in {"LONG_CALL", "LONG_PUT"}:
        direction = "INVALID"
    expected_regime = "STRONG_BULLISH" if direction == "LONG_CALL" else "STRONG_BEARISH"
    timeframes = regime.get("timeframes")
    timeframes = timeframes if isinstance(timeframes, Mapping) else {}
    ages, limits = [], []
    for name in ("15m", "5m"):
        snapshot = timeframes.get(name)
        if not isinstance(snapshot, Mapping):
            continue
        age = _finite(snapshot.get("age_seconds"))
        limit = _finite(snapshot.get("max_age_seconds"))
        if age is not None:
            ages.append(age)
        if limit is not None and limit > 0:
            limits.append(limit)
    data_age = max(ages) if len(ages) == 2 else None
    max_age = min(limits) if len(limits) == 2 else None
    expected_count = oi_context.get("expected_contract_count")
    verified_count = oi_context.get("verified_quote_count")
    contracts_complete = (
        isinstance(expected_count, int) and not isinstance(expected_count, bool)
        and expected_count > 0 and isinstance(verified_count, int)
        and not isinstance(verified_count, bool) and verified_count == expected_count
    )
    regime_verified = regime.get("status") == "verified"
    oi_verified = oi_context.get("status") == "verified" and contracts_complete
    price_action_verified = _verified_price_action(price_action_context, direction)
    liquidity_verified = (
        liquidity_context.get("status") == "verified"
        and liquidity_context.get("passed") is True
        and liquidity_context.get("source") == "indstocks_verified_option_chain_top_of_book"
        and liquidity_context.get("read_only") is True
        and liquidity_context.get("live_orders_enabled") is False
        and liquidity_context.get("underlying") in {"NIFTY", "BANKNIFTY", "SENSEX"}
        and liquidity_context.get("option_type") == ("CE" if direction == "LONG_CALL" else "PE")
        and liquidity_context.get("trading_symbol") == price_action_context.get("trading_symbol")
        and liquidity_context.get("security_id") == price_action_context.get("security_id")
        and _finite(liquidity_context.get("spread_percent")) is not None
        and _finite(liquidity_context.get("spread_percent")) <= 2.0
    )
    strategy_context = validate_momentum_breakout_strategy(
        regime, oi_context, price_action_context,
        intended_direction=direction, now_epoch=now_epoch,
    )
    risk_values = risk_context.get("risk")
    risk_values = risk_values if isinstance(risk_values, Mapping) else {}
    risk_verified = (
        risk_context.get("status") == "verified"
        and risk_context.get("approved") is True
        and risk_context.get("decision") == "RISK_CHECK_PASSED"
        and risk_context.get("source") == "jarvis_owner_paper_ledger_risk_engine"
        and risk_context.get("preview_only") is True
        and risk_context.get("mode") == "PAPER"
        and risk_context.get("live_orders_enabled") is False
        and risk_context.get("underlying") == price_action_context.get("underlying")
        and risk_context.get("option_type") == price_action_context.get("option_type")
        and risk_context.get("trading_symbol") == price_action_context.get("trading_symbol")
        and risk_context.get("security_id") == price_action_context.get("security_id")
        and _finite(risk_values.get("entry_cost")) is not None
        and _finite(risk_values.get("entry_cost")) > 0
        and _finite(risk_values.get("estimated_max_loss")) is not None
        and _finite(risk_values.get("estimated_max_loss")) > 0
    )
    evidence = {
        "evidence_version": 1,
        "evidence_source": "server_verified_pipeline",
        "contract_verified": oi_verified and price_action_verified,
        "timeframe_alignment": (
            regime.get("timeframe_alignment") is True
            and regime.get("regime") == expected_regime
        ),
        "price_action_confirmed": price_action_verified,
        "strategy_validated": strategy_context["validated"],
        "liquidity_passed": liquidity_verified,
        "risk_approved": risk_verified,
        "paper_mode": True,
        "live_orders_enabled": False,
        "market_data_status": "verified" if regime_verified else "unverified",
        "option_chain_status": "verified_complete" if oi_verified else "unverified",
        "oi_context_status": "verified" if oi_verified else "unverified",
        "oi_direction_aligned": oi_context.get("direction_aligned") is True,
        "probability_status": "unavailable_not_calibrated",
        "market_regime": regime.get("regime", "UNKNOWN"),
        "regime_status": "verified" if regime_verified else "unverified",
        "strategy": strategy_context["strategy"],
        "data_age_seconds": data_age,
        "max_data_age_seconds": max_age,
        "calibrated_probability": None,
        "minimum_probability": None,
    }
    approval = evaluate_paper_trade_approval(evidence)
    blockers = list(dict.fromkeys(
        list(regime.get("blockers") or [])
        + list(oi_context.get("blockers") or [])
        + (list(price_action_context.get("blockers") or []) if not price_action_verified else [])
        + (list(liquidity_context.get("blockers") or []) if not liquidity_verified else [])
        + (list(risk_context.get("blockers") or []) if not risk_verified else [])
        + approval["blockers"]
    ))
    return {
        "decision": "NO_TRADE" if not approval["approved"] else "APPROVED",
        "approved": approval["approved"],
        "blockers": blockers,
        "evidence_summary": {
            "regime_verified": regime_verified,
            "oi_verified": oi_verified,
            "direction_aligned": evidence["timeframe_alignment"] and evidence["oi_direction_aligned"],
            "price_action_confirmed": price_action_verified,
            "strategy_validated": strategy_context["validated"],
            "liquidity_passed": liquidity_verified,
            "risk_approved": risk_verified,
            "probability_calibrated": False,
            "strategy": strategy_context,
            "liquidity_verified": liquidity_verified,
        },
        "mode": "PAPER",
        "live_orders_enabled": False,
    }
