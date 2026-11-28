"""Strict selected-option top-of-book liquidity validation (read-only)."""
from __future__ import annotations
import math
from collections.abc import Mapping
from typing import Any

def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None: return None
    try: number = float(value)
    except (TypeError, ValueError, OverflowError): return None
    return number if math.isfinite(number) else None

def evaluate_option_contract_liquidity(quote, contract, *, underlying, option_type,
                                       now_epoch, max_quote_age_seconds=120,
                                       max_spread_percent=2.0) -> dict:
    quote = quote if isinstance(quote, Mapping) else {}
    contract = contract if isinstance(contract, Mapping) else {}
    underlying = str(underlying or "").strip().upper()
    side = str(option_type or "").strip().upper()
    blockers = []
    now, max_age = _finite(now_epoch), _finite(max_quote_age_seconds)
    max_spread = _finite(max_spread_percent)
    if underlying not in {"NIFTY", "BANKNIFTY", "SENSEX"} or side not in {"CE", "PE"}:
        blockers.append("LIQUIDITY_INSTRUMENT_INVALID")
    if now is None or now <= 0 or max_age is None or max_age <= 0:
        blockers.append("LIQUIDITY_CLOCK_OR_AGE_CONFIGURATION_INVALID")
    if max_spread is None or max_spread <= 0:
        blockers.append("LIQUIDITY_SPREAD_LIMIT_INVALID")
    expected_symbol = str(contract.get("trading_symbol") or "").strip().upper()
    quote_symbol = str(quote.get("trading_symbol") or "").strip().upper()
    expected_id = str(contract.get("security_id") or "").strip()
    quote_id = str(quote.get("security_id") or "").strip()
    if not expected_symbol or quote_symbol != expected_symbol or not expected_id or quote_id != expected_id:
        blockers.append("LIQUIDITY_QUOTE_CONTRACT_IDENTITY_MISMATCH")
    if not expected_symbol.startswith(underlying) or not expected_symbol.endswith(side):
        blockers.append("LIQUIDITY_CONTRACT_SIDE_OR_UNDERLYING_MISMATCH")
    timestamp = _finite(quote.get("timestamp"))
    if timestamp is None: timestamp = _finite(quote.get("quote_timestamp"))
    if timestamp is not None and timestamp > 100_000_000_000: timestamp /= 1000.0
    age = None if now is None or timestamp is None else now - timestamp
    if age is None or age < 0 or max_age is None or age > max_age:
        blockers.append("LIQUIDITY_QUOTE_STALE_FUTURE_OR_UNTIMESTAMPED")
    bid, ask, last = (_finite(quote.get(k)) for k in ("top_bid_price","top_ask_price","last_price"))
    bid_qty, ask_qty = (_finite(quote.get(k)) for k in ("top_bid_quantity","top_ask_quantity"))
    volume = _finite(quote.get("volume"))
    oi = _finite(quote.get("oi", quote.get("open_interest")))
    if any(v is None or v <= 0 for v in (bid, ask, last)):
        blockers.append("LIQUIDITY_TWO_SIDED_PRICES_MISSING_OR_INVALID")
    if bid is not None and ask is not None and ask < bid:
        blockers.append("LIQUIDITY_CROSSED_MARKET")
    if any(v is None or v <= 0 for v in (bid_qty, ask_qty)):
        blockers.append("LIQUIDITY_TOP_OF_BOOK_DEPTH_MISSING")
    if volume is None or volume < 1: blockers.append("LIQUIDITY_DAILY_VOLUME_MISSING")
    if oi is None or oi < 1: blockers.append("LIQUIDITY_OPEN_INTEREST_MISSING")
    spread_pct = None
    if bid is not None and ask is not None and bid > 0 and ask >= bid:
        midpoint = (bid + ask) / 2.0
        if midpoint > 0: spread_pct = (ask - bid) / midpoint * 100.0
    if spread_pct is None or max_spread is None or spread_pct > max_spread:
        blockers.append("LIQUIDITY_BID_ASK_SPREAD_TOO_WIDE_OR_UNKNOWN")
    blockers = list(dict.fromkeys(blockers))
    passed = not blockers
    return {
        "status":"verified" if passed else "unverified", "passed":passed,
        "source":"indstocks_verified_option_chain_top_of_book" if passed else None,
        "underlying":underlying, "option_type":side,
        "trading_symbol":expected_symbol or None, "security_id":expected_id or None,
        "quote_age_seconds":round(age,3) if age is not None else None,
        "spread_percent":round(spread_pct,4) if spread_pct is not None else None,
        "volume":volume, "open_interest":oi,
        "top_bid_quantity":bid_qty, "top_ask_quantity":ask_qty,
        "max_spread_percent":max_spread, "blockers":blockers,
        "read_only":True, "live_orders_enabled":False,
    }
