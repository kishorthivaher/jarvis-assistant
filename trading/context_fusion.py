"""Fail-closed fusion of server-verified market regime and option-chain evidence."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from trading.decision_engine import evaluate_paper_trade_approval


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def evaluate_combined_market_context(
    regime: Mapping[str, Any] | None,
    oi_context: Mapping[str, Any] | None,
    *,
    intended_direction: str,
    now_epoch: float,
) -> dict:
    """Fuse provider evidence while keeping unsupported strategy/risk/probability gates closed."""
    regime = regime if isinstance(regime, Mapping) else {}
    oi_context = oi_context if isinstance(oi_context, Mapping) else {}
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
    evidence = {
        "evidence_version": 1,
        "evidence_source": "server_verified_pipeline",
        "contract_verified": oi_verified,
        "timeframe_alignment": (
            regime.get("timeframe_alignment") is True
            and regime.get("regime") == expected_regime
        ),
        "price_action_confirmed": False,
        "strategy_validated": False,
        "liquidity_passed": False,
        "risk_approved": False,
        "paper_mode": True,
        "live_orders_enabled": False,
        "market_data_status": "verified" if regime_verified else "unverified",
        "option_chain_status": "verified_complete" if oi_verified else "unverified",
        "oi_context_status": "verified" if oi_verified else "unverified",
        "oi_direction_aligned": oi_context.get("direction_aligned") is True,
        "probability_status": "unavailable_not_calibrated",
        "market_regime": regime.get("regime", "UNKNOWN"),
        "regime_status": "verified" if regime_verified else "unverified",
        "strategy": None,
        "data_age_seconds": data_age,
        "max_data_age_seconds": max_age,
        "calibrated_probability": None,
        "minimum_probability": None,
    }
    approval = evaluate_paper_trade_approval(evidence)
    blockers = list(dict.fromkeys(
        list(regime.get("blockers") or [])
        + list(oi_context.get("blockers") or [])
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
            "price_action_confirmed": False,
            "strategy_validated": False,
            "liquidity_passed": False,
            "risk_approved": False,
            "probability_calibrated": False,
        },
        "mode": "PAPER",
        "live_orders_enabled": False,
    }
