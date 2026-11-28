"""Fail-closed approval gate for JARVIS paper-trading recommendations."""
from __future__ import annotations
import math
from collections.abc import Mapping
from typing import Any

SUPPORTED_REGIMES = frozenset({"STRONG_BULLISH","STRONG_BEARISH","SIDEWAYS","HIGH_VOLATILITY","LOW_MOMENTUM"})
SUPPORTED_STRATEGIES = frozenset({"BREAKOUT_RETEST","TREND_PULLBACK","OPENING_RANGE_BREAKOUT","VWAP_REVERSAL","RANGE_TRADING","MOMENTUM_BREAKOUT"})

def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None

def evaluate_paper_trade_approval(evidence: Mapping[str, Any] | None) -> dict:
    """Approve only complete server evidence for a directional paper setup."""
    if not isinstance(evidence, Mapping):
        evidence = {}
    blockers = []
    if evidence.get("evidence_version") != 1:
        blockers.append("SERVER_EVIDENCE_VERSION_MISSING")
    if evidence.get("evidence_source") != "server_verified_pipeline":
        blockers.append("SERVER_EVIDENCE_SOURCE_UNVERIFIED")
    boolean_checks = {
        "contract_verified":"CONTRACT_NOT_VERIFIED",
        "timeframe_alignment":"TIMEFRAME_ALIGNMENT_NOT_CONFIRMED",
        "price_action_confirmed":"PRICE_ACTION_NOT_CONFIRMED",
        "strategy_validated":"STRATEGY_NOT_VALIDATED",
        "liquidity_passed":"LIQUIDITY_CHECK_FAILED",
        "risk_approved":"RISK_CHECK_NOT_APPROVED",
        "paper_mode":"PAPER_MODE_NOT_CONFIRMED",
    }
    for field, reason in boolean_checks.items():
        if evidence.get(field) is not True:
            blockers.append(reason)
    if evidence.get("live_orders_enabled") is not False:
        blockers.append("LIVE_ORDERS_MUST_REMAIN_DISABLED")
    if evidence.get("market_data_status") != "verified":
        blockers.append("MARKET_DATA_NOT_VERIFIED")
    if evidence.get("option_chain_status") != "verified_complete":
        blockers.append("OPTION_CHAIN_INCOMPLETE")
    if evidence.get("oi_context_status") != "verified":
        blockers.append("OPTION_CHAIN_OI_UNVERIFIED")
    if evidence.get("oi_direction_aligned") is not True:
        blockers.append("OPTION_CHAIN_OI_NOT_ALIGNED")
    if evidence.get("probability_status") != "validated_current":
        blockers.append("PROBABILITY_NOT_VALIDATED")
    regime = evidence.get("market_regime")
    if regime not in SUPPORTED_REGIMES:
        blockers.append("MARKET_REGIME_UNAVAILABLE")
    if evidence.get("regime_status") != "verified":
        blockers.append("MARKET_REGIME_NOT_VERIFIED")
    if regime not in {"STRONG_BULLISH","STRONG_BEARISH"}:
        blockers.append("NON_DIRECTIONAL_REGIME_AUTOMATIC_NO_TRADE")
    if evidence.get("strategy") not in SUPPORTED_STRATEGIES:
        blockers.append("STRATEGY_UNAVAILABLE")
    age = _finite_number(evidence.get("data_age_seconds"))
    max_age = _finite_number(evidence.get("max_data_age_seconds"))
    if age is None or age < 0 or max_age is None or max_age <= 0 or age > max_age:
        blockers.append("MARKET_DATA_STALE_OR_AGE_LIMIT_MISSING")
    probability = _finite_number(evidence.get("calibrated_probability"))
    minimum = _finite_number(evidence.get("minimum_probability"))
    if (probability is None or minimum is None or not 0 <= probability <= 1
        or not 0 <= minimum <= 1 or probability < minimum):
        blockers.append("CALIBRATED_PROBABILITY_BELOW_REQUIRED_THRESHOLD")
    blockers = list(dict.fromkeys(blockers))
    approved = not blockers
    return {"decision":"APPROVED" if approved else "NO_TRADE",
            "approved":approved,"blockers":blockers,
            "probability":probability if approved else None,
            "mode":"PAPER","live_orders_enabled":False}
