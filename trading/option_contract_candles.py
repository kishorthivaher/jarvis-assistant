"""Verified active option-premium candle retrieval for INDstocks.

Only current, provider-discovered option contracts are eligible. Expired
contracts use a different API and are intentionally not handled here.
"""
from __future__ import annotations

import math
import re
from typing import Any


_DERIVATIVE_SEGMENT = {"NIFTY": "NFO", "BANKNIFTY": "NFO", "SENSEX": "BFO"}
_ALLOWED_SIDES = {"CE", "PE"}


class OptionContractCandleError(ValueError):
    """Raised when an active option contract cannot be proven unambiguously."""


def _positive_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise OptionContractCandleError(f"Invalid option contract {field}.")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise OptionContractCandleError(f"Invalid option contract {field}.") from exc
    if not math.isfinite(number) or number <= 0:
        raise OptionContractCandleError(f"Invalid option contract {field}.")
    return number


def fetch_active_option_premium_candles(
    client,
    *,
    underlying: str,
    expiry: str,
    strike_price: float,
    option_type: str,
    start_time: int,
    end_time: int,
    interval: str = "5minute",
    contract: dict | None = None,
) -> dict:
    """Fetch candles for one exact active CE/PE contract, using provider IDs.

    If a contract row is supplied it is still checked against all requested
    identity fields. Otherwise the provider's live contract search is used.
    The resulting scrip-code prefix is selected from the index's derivative
    segment (NFO for NSE indices, BFO for SENSEX).
    """
    symbol = str(underlying).strip().upper()
    side = str(option_type).strip().upper()
    expiry_value = str(expiry).strip()
    if symbol not in _DERIVATIVE_SEGMENT:
        raise OptionContractCandleError("Unsupported index underlying.")
    if side not in _ALLOWED_SIDES:
        raise OptionContractCandleError("Option side must be CE or PE.")
    try:
        from datetime import date
        if date.fromisoformat(expiry_value).isoformat() != expiry_value:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise OptionContractCandleError("Expiry must use YYYY-MM-DD.") from exc
    strike = _positive_number(strike_price, "strike")
    if not isinstance(start_time, int) or isinstance(start_time, bool):
        raise OptionContractCandleError("Historical start_time must be Unix milliseconds.")
    if not isinstance(end_time, int) or isinstance(end_time, bool) or end_time <= start_time:
        raise OptionContractCandleError("Historical end_time must be after start_time.")

    if contract is None:
        matches = client.search_option_contracts(
            symbol, option_type=side, expiry=expiry_value, page_size=100, max_pages=100
        )
        candidates = []
        for row in matches:
            if not isinstance(row, dict):
                continue
            try:
                row_strike = float(row.get("strike_price"))
            except (TypeError, ValueError, OverflowError):
                continue
            if (
                str(row.get("expiry", "")) == expiry_value
                and str(row.get("option_type", "")).strip().upper() == side
                and math.isfinite(row_strike)
                and row_strike == strike
            ):
                candidates.append(row)
        if len(candidates) != 1:
            raise OptionContractCandleError("Provider did not return exactly one matching active contract.")
        contract = candidates[0]
    if not isinstance(contract, dict):
        raise OptionContractCandleError("Provider contract row is invalid.")

    try:
        row_expiry = str(contract["expiry"])
        row_side = str(contract["option_type"]).strip().upper()
        row_strike = _positive_number(contract["strike_price"], "strike")
        security_id = str(contract["security_id"]).strip()
        trading_symbol = str(contract["trading_symbol"]).strip().upper()
    except (KeyError, TypeError) as exc:
        raise OptionContractCandleError("Provider contract identity is incomplete.") from exc

    if (
        row_expiry != expiry_value
        or row_side != side
        or row_strike != strike
        or not re.fullmatch(r"\d+", security_id)
        or not re.fullmatch(r"[A-Z0-9]+(?:CE|PE)", trading_symbol)
        or not trading_symbol.startswith(symbol)
        or not trading_symbol.endswith(side)
    ):
        raise OptionContractCandleError("Provider contract identity does not match the requested option.")

    segment = _DERIVATIVE_SEGMENT[symbol]
    scrip_code = f"{segment}_{security_id}"
    response = client.get_historical_candles(
        interval=interval,
        scrip_codes=[scrip_code],
        start_time=start_time,
        end_time=end_time,
    )
    candles_by_code = response.get("candles") if isinstance(response, dict) else None
    candles = candles_by_code.get(scrip_code) if isinstance(candles_by_code, dict) else None
    if not isinstance(candles, list) or not candles:
        raise OptionContractCandleError("No active option premium candles were returned.")

    return {
        "underlying": symbol,
        "expiry": expiry_value,
        "strike_price": strike,
        "option_type": side,
        "trading_symbol": trading_symbol,
        "security_id": security_id,
        "scrip_code": scrip_code,
        "interval": interval,
        "candles": candles,
        "source": "indstocks_verified_active_contract",
        "read_only": True,
        "live_orders_enabled": False,
    }


def fetch_expired_option_premium_candles(
    client,
    *,
    underlying: str,
    expiry: str,
    strike_price: float,
    option_type: str,
    start_time: int,
    end_time: int,
    interval: str = "5minute",
) -> dict:
    """Fetch historical candles for one exact, provider-verified expired CE/PE.

    Expired contracts have no active security_id. Identity is therefore bound
    to the provider's expired-contract master and exact trading_symbol.
    """
    symbol = str(underlying).strip().upper()
    side = str(option_type).strip().upper()
    if symbol not in _DERIVATIVE_SEGMENT:
        raise OptionContractCandleError("Unsupported index underlying.")
    if side not in _ALLOWED_SIDES:
        raise OptionContractCandleError("Option side must be CE or PE.")
    try:
        from datetime import date
        expiry_value = str(expiry).strip()
        if date.fromisoformat(expiry_value).isoformat() != expiry_value:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise OptionContractCandleError("Expiry must use YYYY-MM-DD.") from exc
    strike = _positive_number(strike_price, "strike")
    if not isinstance(start_time, int) or isinstance(start_time, bool) or start_time <= 0:
        raise OptionContractCandleError("Historical start_time must be Unix milliseconds.")
    if not isinstance(end_time, int) or isinstance(end_time, bool) or end_time <= start_time:
        raise OptionContractCandleError("Historical end_time must be after start_time.")

    try:
        contracts = client.get_expired_option_contracts(symbol, expiry_value)
    except (ValueError, TypeError) as exc:
        raise OptionContractCandleError("Provider expired-contract lookup failed validation.") from exc
    matches = []
    for row in contracts:
        if not isinstance(row, dict):
            continue
        try:
            row_strike = float(row.get("strike_price"))
            row_lot = row.get("lot_size")
            lot_size = int(row_lot)
        except (TypeError, ValueError, OverflowError):
            continue
        if (
            str(row.get("underlying", "")).strip().upper() == symbol
            and str(row.get("expiry", "")) == expiry_value
            and str(row.get("option_type", "")).strip().upper() == side
            and math.isfinite(row_strike) and row_strike == strike
            and not isinstance(row_lot, bool) and lot_size > 0
            and str(row_lot).strip() == str(lot_size)
        ):
            matches.append((row, lot_size))
    if len(matches) != 1:
        raise OptionContractCandleError(
            "Provider did not return exactly one matching expired option contract."
        )
    contract, lot_size = matches[0]
    trading_symbol = str(contract.get("trading_symbol", "")).strip().upper()
    if (
        not re.fullmatch(r"[A-Z0-9]+(?:CE|PE)", trading_symbol)
        or not trading_symbol.startswith(symbol)
        or not trading_symbol.endswith(side)
    ):
        raise OptionContractCandleError("Expired contract trading symbol is invalid.")

    historical = client.get_expired_contract_candles(
        interval=interval,
        trading_symbols=[trading_symbol],
        start_time=start_time,
        end_time=end_time,
        segment=_DERIVATIVE_SEGMENT[symbol],
    )
    candles_by_symbol = historical.get("candles") if isinstance(historical, dict) else None
    candles = candles_by_symbol.get(trading_symbol) if isinstance(candles_by_symbol, dict) else None
    if not isinstance(candles, list) or not candles:
        raise OptionContractCandleError("No expired option premium candles were returned.")
    return {
        "underlying": symbol,
        "expiry": expiry_value,
        "strike_price": strike,
        "option_type": side,
        "trading_symbol": trading_symbol,
        "lot_size": lot_size,
        "interval": interval,
        "candles": candles,
        "source": "indstocks_verified_expired_contract",
        "read_only": True,
        "live_orders_enabled": False,
    }
