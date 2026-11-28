"""Validate provider option-chain coverage, quote freshness and OI context.

This is a read-only evidence builder. Missing contract quotes, timestamps, or OI
fields fail closed; it never creates a trade recommendation.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from trading.option_chain_intelligence import evaluate_option_chain_oi


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def evaluate_provider_option_chain(
    expected_contracts: Sequence[Mapping[str, Any]] | None,
    chain_data: Mapping[str, Any] | None,
    *,
    intended_direction: str,
    now_epoch: int | float,
    max_quote_age_seconds: int = 120,
) -> dict:
    """Join discovered contracts to provider strikes and require fresh complete OI."""
    blockers: list[str] = []
    if not isinstance(expected_contracts, Sequence) or isinstance(expected_contracts, (str, bytes)) or not expected_contracts:
        return {"status": "unverified", "decision": "NO_TRADE", "blockers": ["CONTRACT_UNIVERSE_MISSING"], "mode": "READ_ONLY"}
    if not isinstance(chain_data, Mapping) or not isinstance(chain_data.get("strikes"), Mapping):
        return {"status": "unverified", "decision": "NO_TRADE", "blockers": ["PROVIDER_OPTION_CHAIN_MISSING"], "mode": "READ_ONLY"}
    now = _number(now_epoch)
    max_age = _number(max_quote_age_seconds)
    if now is None or max_age is None or now <= 0 or max_age <= 0:
        return {"status": "unverified", "decision": "NO_TRADE", "blockers": ["QUOTE_FRESHNESS_CONFIGURATION_INVALID"], "mode": "READ_ONLY"}

    strikes = chain_data["strikes"]
    rows = []
    seen = set()
    for index, contract in enumerate(expected_contracts):
        if not isinstance(contract, Mapping):
            blockers.append(f"CONTRACT_{index}_INVALID")
            continue
        side = str(contract.get("option_type") or "").strip().upper()
        strike = _number(contract.get("strike_price"))
        expiry = str(contract.get("expiry") or "").strip()
        symbol = str(contract.get("trading_symbol") or "").strip().upper()
        if side not in {"CE", "PE"} or strike is None or strike <= 0 or not expiry or not symbol:
            blockers.append(f"CONTRACT_{index}_IDENTITY_INVALID")
            continue
        key = (expiry, strike, side, symbol)
        if key in seen:
            blockers.append(f"CONTRACT_{index}_DUPLICATE")
            continue
        seen.add(key)
        legs = strikes.get(f"{strike:g}")
        quote = legs.get(side.lower()) if isinstance(legs, Mapping) else None
        if not isinstance(quote, Mapping):
            blockers.append(f"CONTRACT_{index}_QUOTE_MISSING")
            continue

        timestamp = None
        for field in ("timestamp", "quote_timestamp"):
            timestamp = _number(quote.get(field))
            if timestamp is not None:
                break
        if timestamp is None:
            blockers.append(f"CONTRACT_{index}_QUOTE_TIMESTAMP_MISSING")
            continue
        if timestamp > 100_000_000_000:
            timestamp /= 1000.0
        age = now - timestamp
        if age < 0 or age > max_age:
            blockers.append(f"CONTRACT_{index}_QUOTE_STALE_OR_FUTURE")
            continue
        rows.append({"option_type": side, "quote": dict(quote)})

    if blockers:
        return {
            "status": "unverified", "decision": "NO_TRADE",
            "blockers": list(dict.fromkeys(blockers)),
            "expected_contract_count": len(expected_contracts),
            "verified_quote_count": len(rows), "mode": "READ_ONLY",
        }

    oi = evaluate_option_chain_oi(rows, intended_direction=intended_direction)
    return {
        **oi,
        "status": "verified" if oi.get("status") == "verified" else "unverified",
        "decision": "NO_TRADE" if oi.get("status") != "verified" or not oi.get("direction_aligned") else "OI_SUPPORTS",
        "blockers": oi.get("blockers", []),
        "expected_contract_count": len(expected_contracts),
        "verified_quote_count": len(rows),
        "max_quote_age_seconds": int(max_age),
        "mode": "READ_ONLY",
    }


def provider_strike_universe(contracts: Sequence[Mapping[str, Any]] | None, expiry: str) -> set[float]:
    """Return valid provider strikes, accepting numeric strings without trusting malformed rows."""
    if not isinstance(contracts, Sequence) or isinstance(contracts, (str, bytes)):
        return set()
    strikes: set[float] = set()
    expected_expiry = str(expiry or "").strip()
    for contract in contracts:
        if not isinstance(contract, Mapping):
            continue
        if str(contract.get("expiry") or "").strip() != expected_expiry:
            continue
        if str(contract.get("option_type") or "").strip().upper() not in {"CE", "PE"}:
            continue
        strike = _number(contract.get("strike_price"))
        if strike is not None and strike > 0:
            strikes.add(strike)
    return strikes
