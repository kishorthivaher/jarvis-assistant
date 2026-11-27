"""Read-only INDstocks market-data adapter.

This module intentionally exposes GET-only methods. It never places, modifies,
or cancels orders. Credentials are read from INDSTOCKS_ACCESS_TOKEN and must
never be passed from browser input or written to logs.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

import requests
import websocket


DEFAULT_BASE_URL = "https://api.indstocks.com"
_ALLOWED_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "SENSEX"}

# Shared by every client instance in this Python worker. The client factory
# creates a new adapter per request, so instance-local throttling is ineffective.
_request_rate_lock = threading.Lock()
_last_request_at = 0.0


class INDstocksAPIError(RuntimeError):
    """Sanitized API failure; never includes request headers or credentials."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class INDstocksReadOnlyClient:
    """Small, rate-aware client for contract discovery and option-chain reads."""

    def __init__(
        self,
        access_token: str | None = None,
        *,
        token_provider=None,
        token_invalidator=None,
        base_url: str = DEFAULT_BASE_URL,
        session: requests.Session | None = None,
        min_request_interval: float = 0.21,
        timeout: tuple[float, float] = (3.05, 12.0),
    ) -> None:
        token = access_token or os.environ.get("INDSTOCKS_ACCESS_TOKEN", "")
        if token_provider is not None and not callable(token_provider):
            raise ValueError("token_provider must be callable.")
        if token_invalidator is not None and not callable(token_invalidator):
            raise ValueError("token_invalidator must be callable.")
        if not token_provider and (not isinstance(token, str) or not token.strip()):
            raise ValueError("INDSTOCKS_ACCESS_TOKEN or token_provider is required.")
        if not base_url.startswith("https://"):
            raise ValueError("Broker API base URL must use HTTPS.")
        self._token = token.strip() if isinstance(token, str) else ""
        self._token_provider = token_provider
        self._token_invalidator = token_invalidator
        self._base_url = base_url.rstrip("/")
        self._session = session or requests.Session()
        self._min_interval = max(0.2, float(min_request_interval))
        self._timeout = timeout

    @staticmethod
    def _validate_underlying(underlying: str) -> str:
        value = str(underlying).strip().upper()
        if value not in _ALLOWED_UNDERLYINGS:
            raise ValueError("Unsupported index underlying.")
        return value

    @staticmethod
    def _validate_expiry(expiry: str) -> str:
        value = str(expiry).strip()
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Expiry must use YYYY-MM-DD format.") from exc
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Expiry must use YYYY-MM-DD format.")
        return value

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> dict:
        # Serialize calls across adapter instances in this worker. The app
        # creates a fresh client per HTTP request, so instance-local throttling
        # would reset and fail to protect the provider's request limit.
        global _last_request_at
        with _request_rate_lock:
            now = time.monotonic()
            delay = self._min_interval - (now - _last_request_at)
            if delay > 0:
                time.sleep(delay)
                now = time.monotonic()
            _last_request_at = now

        token = self._token_provider() if self._token_provider else self._token
        if not isinstance(token, str) or not token.strip():
            raise INDstocksAPIError("INDstocks token provider did not return a valid token.")

        try:
            response = self._session.get(
                self._base_url + path,
                params=dict(params or {}),
                headers={"Authorization": token.strip(), "Accept": "application/json"},
                timeout=self._timeout,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise INDstocksAPIError("INDstocks network request failed.") from exc

        if response.status_code == 429:
            raise INDstocksAPIError("INDstocks rate limit reached; retry later.", 429)
        if response.status_code in (401, 403):
            if self._token_invalidator is not None:
                try:
                    self._token_invalidator(token.strip())
                except Exception:
                    # Preserve the sanitized provider-auth error; never log token data.
                    pass
            raise INDstocksAPIError(
                "INDstocks token is invalid, expired, or revoked.", response.status_code
            )
        if not response.ok:
            raise INDstocksAPIError(
                f"INDstocks read request failed (HTTP {response.status_code}).",
                response.status_code,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise INDstocksAPIError("INDstocks returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise INDstocksAPIError("INDstocks returned an unexpected response.")
        if payload.get("status") == "error" or payload.get("success") is False:
            # Do not echo provider debug data; it may contain account details.
            raise INDstocksAPIError("INDstocks rejected the read request.")
        return payload

    def test_connection(self) -> dict[str, bool]:
        """Verify the current token using the provider's read-only profile endpoint.

        Profile/account details are deliberately discarded; callers receive only
        a boolean connectivity result.
        """
        self._get("/user/profile")
        return {"connected": True}

    def list_expiries(self, underlying: str) -> list[str]:
        symbol = self._validate_underlying(underlying)
        payload = self._get(
            "/market/instruments/expiries",
            {"underlying": symbol, "segment": "DERIVATIVE"},
        )
        data = payload.get("data")
        if not isinstance(data, list):
            raise INDstocksAPIError("Unexpected expiry-list response.")
        return sorted({self._validate_expiry(item) for item in data})

    def search_option_contracts(
        self,
        underlying: str,
        *,
        option_type: str | None = None,
        expiry: str | None = None,
        page_size: int = 100,
        max_pages: int = 100,
    ) -> list[dict]:
        symbol = self._validate_underlying(underlying)
        side = option_type.upper() if option_type else None
        if side is not None and side not in {"CE", "PE"}:
            raise ValueError("option_type must be CE or PE.")
        if not 1 <= int(page_size) <= 100:
            raise ValueError("page_size must be between 1 and 100.")
        if not 1 <= int(max_pages) <= 1000:
            raise ValueError("max_pages must be between 1 and 1000.")
        params: dict[str, Any] = {
            "underlying": symbol,
            "segment": "DERIVATIVE",
            "instrument_type": "OPTIDX",
            "page_size": int(page_size),
        }
        if side:
            params["option_type"] = side
        if expiry:
            params["expiry"] = self._validate_expiry(expiry)

        contracts: list[dict] = []
        for page in range(1, int(max_pages) + 1):
            page_payload = self._get(
                "/market/instruments/search", {**params, "page": page}
            )
            data = page_payload.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("instruments"), list):
                raise INDstocksAPIError("Unexpected contract-search response.")
            rows = data["instruments"]
            contracts.extend(row for row in rows if isinstance(row, dict))
            total = data.get("count")
            if isinstance(total, int) and len(contracts) >= total:
                break
            if len(rows) < int(page_size):
                break
        else:
            raise INDstocksAPIError("Contract search exceeded the page safety limit.")
        return contracts

    _HISTORICAL_RANGES_MS = {
        **{name: 7 * 24 * 60 * 60 * 1000 for name in (
            "1minute", "2minute", "3minute", "4minute", "5minute",
            "10minute", "15minute", "30minute",
        )},
        **{name: 15 * 24 * 60 * 60 * 1000 for name in (
            "60minute", "120minute", "180minute", "240minute",
        )},
        **{name: 365 * 24 * 60 * 60 * 1000 for name in ("1day", "1week", "1month")},
    }

    def get_historical_candles(
        self,
        *,
        interval: str,
        scrip_codes: list[str],
        start_time: int,
        end_time: int,
    ) -> dict:
        """Fetch validated OHLCV candles for up to five active instruments."""
        if interval not in self._HISTORICAL_RANGES_MS:
            raise ValueError("Unsupported historical candle interval.")
        if not isinstance(scrip_codes, list) or not 1 <= len(scrip_codes) <= 5:
            raise ValueError("One to five scrip codes are required.")
        codes = []
        for code in scrip_codes:
            value = str(code).strip().upper()
            prefix, separator, token = value.partition("_")
            if not separator or prefix not in {"NSE", "BSE", "NFO", "BFO"} or not token.isdigit():
                raise ValueError("Invalid scrip code format.")
            if value not in codes:
                codes.append(value)
        if not isinstance(start_time, int) or not isinstance(end_time, int):
            raise ValueError("start_time and end_time must be Unix milliseconds.")
        if start_time <= 0 or end_time <= start_time:
            raise ValueError("Historical time range is invalid.")
        if end_time - start_time > self._HISTORICAL_RANGES_MS[interval]:
            raise ValueError("Requested range exceeds the interval's per-call limit.")

        payload = self._get(
            f"/market/historical/{interval}",
            {
                "scrip-codes": ",".join(codes),
                "start_time": start_time,
                "end_time": end_time,
            },
        )
        if payload.get("success") is not True:
            raise INDstocksAPIError("INDstocks historical data request was not successful.")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise INDstocksAPIError("Unexpected historical candle response.")
        result = {}
        for code in codes:
            instrument = data.get(code)
            if instrument is None:
                result[code] = []
                continue
            raw_candles = instrument.get("candles") if isinstance(instrument, dict) else None
            if raw_candles is None:
                result[code] = []
                continue
            if not isinstance(raw_candles, list):
                raise INDstocksAPIError("Unexpected historical candle list.")
            normalized = []
            previous_ts = None
            for candle in raw_candles:
                if not isinstance(candle, dict):
                    raise INDstocksAPIError("Unexpected historical candle row.")
                try:
                    timestamp = int(candle["ts"])
                    row = {
                        "timestamp": timestamp,
                        "open": float(candle["o"]),
                        "high": float(candle["h"]),
                        "low": float(candle["l"]),
                        "close": float(candle["c"]),
                        "volume": float(candle["v"]),
                    }
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise INDstocksAPIError("Invalid historical candle fields.") from exc
                if interval not in {"1day", "1week", "1month"}:
                    row["session"] = datetime.fromtimestamp(
                        timestamp, tz=timezone(timedelta(hours=5, minutes=30))
                    ).date().isoformat()
                if previous_ts is not None and timestamp <= previous_ts:
                    raise INDstocksAPIError("Historical candles are not strictly chronological.")
                previous_ts = timestamp
                if timestamp * 1000 < start_time or timestamp * 1000 >= end_time:
                    raise INDstocksAPIError("Historical candle timestamp is outside the requested window.")
                if not all(math.isfinite(row[key]) for key in ("open", "high", "low", "close", "volume")):
                    raise INDstocksAPIError("Historical candle contains non-finite values.")
                if min(row["open"], row["high"], row["low"], row["close"]) <= 0 or row["volume"] < 0:
                    raise INDstocksAPIError("Historical candle contains invalid OHLCV values.")
                if row["high"] < max(row["open"], row["close"], row["low"]) or row["low"] > min(row["open"], row["close"], row["high"]):
                    raise INDstocksAPIError("Historical candle OHLC values are inconsistent.")
                normalized.append(row)
            result[code] = normalized
        return {"interval": interval, "start_time": start_time, "end_time": end_time, "candles": result}

    @staticmethod
    def _validate_date_window(start_date: str, end_date: str, *, max_days: int) -> tuple[str, str]:
        try:
            start = date.fromisoformat(str(start_date))
            end = date.fromisoformat(str(end_date))
        except (TypeError, ValueError) as exc:
            raise ValueError("Date window must use YYYY-MM-DD.") from exc
        if start.isoformat() != start_date or end.isoformat() != end_date:
            raise ValueError("Date window must use YYYY-MM-DD.")
        if end < start or (end - start).days > max_days:
            raise ValueError(f"Date window must be ordered and no wider than {max_days} days.")
        return start.isoformat(), end.isoformat()

    def list_expired_expiries(
        self, underlying: str, *, expiry_from: str, expiry_to: str
    ) -> list[str]:
        symbol = self._validate_underlying(underlying)
        start, end = self._validate_date_window(expiry_from, expiry_to, max_days=365)
        payload = self._get(
            "/market/instruments/expired/expiries",
            {
                "underlying": symbol,
                "segment": "DERIVATIVE",
                "expiry_from": start,
                "expiry_to": end,
            },
        )
        data = payload.get("data")
        if not isinstance(data, list):
            raise INDstocksAPIError("Unexpected expired-expiry response.")
        expiries = [self._validate_expiry(item) for item in data]
        if any(item < start or item > end for item in expiries):
            raise INDstocksAPIError("Expired expiry falls outside the requested window.")
        return sorted(set(expiries), reverse=True)

    def get_expired_option_contracts(self, underlying: str, expiry: str) -> list[dict]:
        symbol = self._validate_underlying(underlying)
        expiry_value = self._validate_expiry(expiry)
        expiry_date = date.fromisoformat(expiry_value)
        today_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        if expiry_date >= today_ist:
            raise ValueError("Expired contract lookup requires a past expiry.")
        # Provider requires an expiry to have been returned by its expired-expiries API.
        window_start = (expiry_date - timedelta(days=365)).isoformat()
        valid_expiries = self.list_expired_expiries(
            symbol, expiry_from=window_start, expiry_to=expiry_value
        )
        if expiry_value not in valid_expiries:
            raise ValueError("Expiry was not returned by INDstocks expired-expiries.")
        payload = self._get(
            "/market/instruments/expired/contracts",
            {
                "underlying": symbol,
                "segment": "DERIVATIVE",
                "expiry": expiry_value,
                "instrument_type": "OPTIDX",
            },
        )
        data = payload.get("data")
        if not isinstance(data, list):
            raise INDstocksAPIError("Unexpected expired-contract chain response.")
        contracts = []
        seen = set()
        for item in data:
            if not isinstance(item, dict):
                raise INDstocksAPIError("Unexpected expired-contract row.")
            try:
                trading_symbol = str(item["trading_symbol"]).strip().upper()
                option_type = str(item["option_type"]).strip().upper()
                strike = float(item["strike_price"])
                lot_size = int(item["lot_size"])
                item_expiry = self._validate_expiry(item["expiry"])
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise INDstocksAPIError("Invalid expired-contract fields.") from exc
            if item_expiry != expiry_value or option_type not in {"CE", "PE"}:
                raise INDstocksAPIError("Expired contract does not match requested expiry or side.")
            if not math.isfinite(strike) or strike <= 0 or lot_size <= 0:
                raise INDstocksAPIError("Expired contract has invalid strike or lot size.")
            if trading_symbol in seen or not trading_symbol.startswith(symbol):
                raise INDstocksAPIError("Expired contract symbol is duplicated or mismatched.")
            if not re.fullmatch(r"[A-Z0-9]+(?:CE|PE)", trading_symbol):
                raise INDstocksAPIError("Expired contract symbol has an invalid format.")
            seen.add(trading_symbol)
            contracts.append({
                "trading_symbol": trading_symbol,
                "underlying": symbol,
                "expiry": item_expiry,
                "strike_price": strike,
                "option_type": option_type,
                "lot_size": lot_size,
                "instrument_type": "OPTIDX",
            })
        return sorted(contracts, key=lambda row: (row["strike_price"], row["option_type"]))

    def get_expired_contract_candles(
        self,
        *,
        interval: str,
        trading_symbols: list[str],
        start_time: int,
        end_time: int,
        segment: str = "NFO",
    ) -> dict:
        """Fetch validated OHLCV history for up to 50 expired option contracts."""
        if interval not in self._HISTORICAL_RANGES_MS:
            raise ValueError("Unsupported historical candle interval.")
        if not isinstance(trading_symbols, list) or not 1 <= len(trading_symbols) <= 50:
            raise ValueError("One to fifty expired trading symbols are required.")
        segment_value = str(segment).strip().upper()
        if segment_value not in {"NFO", "BFO"}:
            raise ValueError("Expired derivative segment must be NFO or BFO.")
        symbols = []
        for raw in trading_symbols:
            value = str(raw).strip().upper()
            if not re.fullmatch(r"[A-Z0-9]+(?:CE|PE)", value):
                raise ValueError("Invalid expired trading symbol.")
            if value not in symbols:
                symbols.append(value)
        if not isinstance(start_time, int) or not isinstance(end_time, int):
            raise ValueError("start_time and end_time must be Unix milliseconds.")
        if start_time <= 0 or end_time <= start_time:
            raise ValueError("Historical time range is invalid.")
        if end_time - start_time > self._HISTORICAL_RANGES_MS[interval]:
            raise ValueError("Requested range exceeds the interval's per-call limit.")

        payload = self._get(
            f"/market/historical/expired/{interval}",
            {
                "trading-symbols": ",".join(symbols),
                "start_time": start_time,
                "end_time": end_time,
                "segment": segment_value,
            },
        )
        if payload.get("success") is not True:
            raise INDstocksAPIError("INDstocks expired historical request was not successful.")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise INDstocksAPIError("Unexpected expired historical candle response.")
        result = {}
        for trading_symbol in symbols:
            instrument = data.get(trading_symbol)
            if instrument is None:
                result[trading_symbol] = []
                continue
            raw_candles = instrument.get("candles") if isinstance(instrument, dict) else None
            if raw_candles is None:
                result[trading_symbol] = []
                continue
            if not isinstance(raw_candles, list):
                raise INDstocksAPIError("Unexpected expired historical candle list.")
            normalized = []
            previous_ts = None
            for candle in raw_candles:
                if not isinstance(candle, dict):
                    raise INDstocksAPIError("Unexpected expired historical candle row.")
                try:
                    timestamp = int(candle["ts"])
                    row = {
                        "timestamp": timestamp,
                        "open": float(candle["o"]),
                        "high": float(candle["h"]),
                        "low": float(candle["l"]),
                        "close": float(candle["c"]),
                        "volume": float(candle["v"]),
                    }
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise INDstocksAPIError("Invalid expired historical candle fields.") from exc
                if interval not in {"1day", "1week", "1month"}:
                    row["session"] = datetime.fromtimestamp(
                        timestamp, tz=timezone(timedelta(hours=5, minutes=30))
                    ).date().isoformat()
                if previous_ts is not None and timestamp <= previous_ts:
                    raise INDstocksAPIError("Expired historical candles are not chronological.")
                previous_ts = timestamp
                if timestamp * 1000 < start_time or timestamp * 1000 >= end_time:
                    raise INDstocksAPIError("Expired candle timestamp is outside the requested window.")
                if not all(math.isfinite(row[key]) for key in ("open", "high", "low", "close", "volume")):
                    raise INDstocksAPIError("Expired candle contains non-finite values.")
                if min(row["open"], row["high"], row["low"], row["close"]) <= 0 or row["volume"] < 0:
                    raise INDstocksAPIError("Expired candle contains invalid OHLCV values.")
                if row["high"] < max(row["open"], row["close"], row["low"]) or row["low"] > min(row["open"], row["close"], row["high"]):
                    raise INDstocksAPIError("Expired candle OHLC values are inconsistent.")
                normalized.append(row)
            result[trading_symbol] = normalized
        return {
            "interval": interval,
            "segment": segment_value,
            "start_time": start_time,
            "end_time": end_time,
            "candles": result,
        }

    def list_index_instruments(self) -> list[dict]:
        """Download the index instrument master and parse its three-column CSV."""
        # Use the same worker-wide throttle as JSON requests. The client
        # factory creates a new adapter per request, so instance-local locks
        # would both fail and reset the provider rate limit.
        global _last_request_at
        with _request_rate_lock:
            now = time.monotonic()
            delay = self._min_interval - (now - _last_request_at)
            if delay > 0:
                time.sleep(delay)
                now = time.monotonic()
            _last_request_at = now
        token = self._token_provider() if self._token_provider else self._token
        if not isinstance(token, str) or not token.strip():
            raise INDstocksAPIError("INDstocks token provider did not return a valid token.")

        try:
            response = self._session.get(
                self._base_url + "/market/instruments",
                params={"source": "index"},
                headers={"Authorization": token.strip(), "Accept": "text/csv"},
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise INDstocksAPIError("INDstocks instrument download failed.") from exc
        if response.status_code == 429:
            raise INDstocksAPIError("INDstocks rate limit reached; retry later.", 429)
        if response.status_code in (401, 403):
            if self._token_invalidator is not None:
                try:
                    self._token_invalidator(token.strip())
                except Exception:
                    # Preserve the sanitized provider-auth error; never log token data.
                    pass
            raise INDstocksAPIError(
                "INDstocks token is invalid, expired, or revoked.", response.status_code
            )
        if not response.ok:
            raise INDstocksAPIError(
                f"INDstocks instrument download failed (HTTP {response.status_code}).",
                response.status_code,
            )
        try:
            reader = csv.DictReader(io.StringIO(response.text))
            required = {"EXCH", "SEGMENT", "SECURITY_ID"}
            if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
                raise INDstocksAPIError("Unexpected index instrument CSV format.")
            rows = []
            for row in reader:
                exchange = (row.get("EXCH") or "").strip().upper()
                name = (row.get("SEGMENT") or "").strip().upper()
                security_id = (row.get("SECURITY_ID") or "").strip()
                if exchange in {"NSE", "BSE"} and name and re.fullmatch(r"\d+", security_id):
                    rows.append({
                        "exchange": exchange,
                        "index_name": name,
                        "security_id": security_id,
                    })
            return rows
        except (csv.Error, UnicodeError) as exc:
            raise INDstocksAPIError("Unable to parse index instrument CSV.") from exc

    def get_index_security_id(self, underlying: str) -> dict:
        """Resolve the exchange's index security ID from the current instrument master."""
        symbol = self._validate_underlying(underlying)
        aliases = {
            "NIFTY": {("NSE", "NIFTY 50")},
            "BANKNIFTY": {("NSE", "NIFTY BANK"), ("NSE", "BANK NIFTY")},
            "SENSEX": {("BSE", "SENSEX")},
        }
        matches = [
            row for row in self.list_index_instruments()
            if (row["exchange"], row["index_name"]) in aliases[symbol]
        ]
        unique = {(row["exchange"], row["security_id"]) for row in matches}
        if len(unique) != 1:
            raise INDstocksAPIError(
                "Index security ID could not be resolved uniquely from the instrument master."
            )
        exchange, security_id = next(iter(unique))
        return {"underlying": symbol, "exchange": exchange, "security_id": security_id}

    def scan_index_options(
        self,
        underlying: str,
        *,
        strike_count: int = 100,
    ) -> dict:
        """Discover all upcoming contracts once and quote the discovered strike ladder.

        Contract discovery is paginated once for every upcoming expiry. For each
        expiry, size the option-chain request from the number of unique discovered
        strikes. The provider's strike_count is per side of ATM, so requesting at
        least N covers even an uneven strike distribution. The response can contain
        up to 2N+1 strikes. Requests are capped at the app safety limit; any expiry
        whose discovered ladder exceeds the response capacity is explicitly marked truncated.
        """
        if isinstance(strike_count, bool) or not isinstance(strike_count, int):
            raise ValueError("strike_count must be an integer.")
        if not 1 <= strike_count <= 100:
            raise ValueError("strike_count must be between 1 and 100.")
        symbol = self._validate_underlying(underlying)
        index = self.get_index_security_id(symbol)
        expiries = self.list_expiries(symbol)

        # One paginated search for the full listed universe, rather than one search
        # per expiry. The provider includes expiry on each OPTIDX contract row.
        all_contracts = self.search_option_contracts(
            symbol, page_size=100, max_pages=100
        )
        contracts_by_expiry = {expiry: [] for expiry in expiries}
        for contract in all_contracts:
            if not isinstance(contract, dict):
                continue
            contract_expiry = contract.get("expiry")
            if contract_expiry in contracts_by_expiry:
                contracts_by_expiry[contract_expiry].append(contract)

        results = []
        truncated_expiry_count = 0
        for expiry in expiries:
            contracts = contracts_by_expiry[expiry]
            unique_strikes = set()
            for contract in contracts:
                try:
                    strike_value = float(contract.get("strike_price"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(strike_value) and strike_value > 0:
                    unique_strikes.add(strike_value)

            # strike_count means strikes on EACH side of ATM. Requesting at
            # least the number of discovered strikes covers an uneven ladder too.
            requested_strike_count = min(max(1, len(unique_strikes)), strike_count)
            strike_request_truncated = len(unique_strikes) > (2 * requested_strike_count + 1)
            if strike_request_truncated:
                truncated_expiry_count += 1

            quotes_by_key = {}
            chain_error = None
            try:
                chain = self.get_option_chain(
                    exchange=index["exchange"],
                    underlying_scrip=index["security_id"],
                    expiry=expiry,
                    strike_count=requested_strike_count,
                )
                for strike, legs in chain.get("strikes", {}).items():
                    if not isinstance(legs, dict):
                        continue
                    for side in ("CE", "PE"):
                        quote = legs.get(side.lower())
                        if isinstance(quote, dict):
                            try:
                                strike_key = f"{float(strike):g}"
                            except (TypeError, ValueError):
                                continue
                            normalized_quote = dict(quote)
                            # Preserve provider top-of-book fields unchanged for spread-based
                            # liquidity ranking; do not synthesize missing prices or timestamps.
                            greeks = normalized_quote.pop("greeks", {})
                            if isinstance(greeks, dict):
                                normalized_quote.update(greeks)
                            quotes_by_key[(strike_key, side)] = normalized_quote
            except INDstocksAPIError as exc:
                chain_error = str(exc)

            rows = []
            for contract in contracts:
                side = str(contract.get("option_type") or "").upper()
                if side not in {"CE", "PE"}:
                    continue
                raw_strike = contract.get("strike_price")
                try:
                    strike_key = f"{float(raw_strike):g}"
                except (TypeError, ValueError):
                    strike_key = ""
                quote = quotes_by_key.get((strike_key, side))
                rows.append({
                    **contract,
                    "quote": quote,
                    "quote_status": "available" if quote is not None else (
                        "chain_unavailable" if chain_error else "not_returned"
                    ),
                })
            expiry_contract_count = len(rows)
            expiry_quoted_count = sum(1 for row in rows if row["quote"] is not None)
            results.append({
                "expiry": expiry,
                "discovered_strike_count": len(unique_strikes),
                "requested_strike_count": requested_strike_count,
                "strike_request_truncated": strike_request_truncated,
                "contract_count": expiry_contract_count,
                "quoted_count": expiry_quoted_count,
                "quote_coverage_pct": round(
                    expiry_quoted_count / expiry_contract_count * 100, 2
                ) if expiry_contract_count else 0.0,
                "quote_coverage_basis": "discovered_contracts",
                "chain_error": chain_error,
                "contracts": rows,
            })
        total_contract_count = sum(item["contract_count"] for item in results)
        total_quoted_count = sum(item["quoted_count"] for item in results)
        return {
            "underlying": symbol,
            "exchange": index["exchange"],
            "underlying_security_id": index["security_id"],
            "expiry_count": len(expiries),
            "contract_count": total_contract_count,
            "quoted_count": total_quoted_count,
            "quote_coverage_pct": round(
                total_quoted_count / total_contract_count * 100, 2
            ) if total_contract_count else 0.0,
            "quote_coverage_basis": "discovered_contracts",
            "contract_discovery_scope": "all_upcoming_expiries_single_search",
            "quote_strike_limit_per_expiry": strike_count,
            "strike_request_truncated_expiry_count": truncated_expiry_count,
            "expiries": results,
            "mode": "read_only",
        }


    def get_full_quotes(self, scrip_codes: list[str]) -> dict:
        """Fetch validated full read-only quote snapshots for up to 1000 instruments."""
        if not isinstance(scrip_codes,list) or not 1<=len(scrip_codes)<=1000:raise ValueError("One to 1000 scrip codes are required.")
        codes=[]
        for raw in scrip_codes:
            value=str(raw).strip().upper();prefix,separator,token=value.partition("_")
            if not separator or prefix not in {"NSE","BSE","NFO","BFO","MCX"} or not token.isdigit():raise ValueError("Invalid scrip code format.")
            if value not in codes:codes.append(value)
        payload=self._get("/market/quotes/full",{"scrip-codes":",".join(codes)})
        data=payload.get("data")
        if not isinstance(data,dict):raise INDstocksAPIError("Unexpected full market quote response.")
        quotes={}
        for code in codes:
            item=data.get(code)
            if item is None:continue
            if not isinstance(item,dict):raise INDstocksAPIError("Unexpected full market quote row.")
            raw_price=item.get("live_price")
            if isinstance(raw_price,bool) or raw_price is None:continue
            try:price=float(raw_price)
            except (TypeError,ValueError,OverflowError) as exc:raise INDstocksAPIError("Invalid full market quote value.") from exc
            if not math.isfinite(price) or price<=0:raise INDstocksAPIError("Invalid full market quote value.")
            quote={"live_price":price}
            for field in ("day_change","day_change_percentage"):
                raw_value=item.get(field)
                if isinstance(raw_value,bool) or raw_value is None:continue
                try:numeric=float(raw_value)
                except (TypeError,ValueError,OverflowError):continue
                if math.isfinite(numeric):quote[field]=numeric
            quotes[code]=quote
        return {"quotes":quotes}

    def get_ltp_quotes(self, scrip_codes: list[str]) -> dict:
        """Fetch provider live-price snapshots for up to 1000 verified instruments."""
        if not isinstance(scrip_codes, list) or not 1 <= len(scrip_codes) <= 1000:
            raise ValueError("One to 1000 scrip codes are required.")
        codes = []
        for raw in scrip_codes:
            value = str(raw).strip().upper()
            prefix, separator, token = value.partition("_")
            if not separator or prefix not in {"NSE", "BSE", "NFO", "BFO", "MCX"} or not token.isdigit():
                raise ValueError("Invalid scrip code format.")
            if value not in codes:
                codes.append(value)
        payload = self._get(
            "/market/quotes/ltp", {"scrip-codes": ",".join(codes)}
        )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise INDstocksAPIError("Unexpected live LTP quote response.")
        quotes = {}
        for code in codes:
            item = data.get(code)
            if item is None:
                continue
            if not isinstance(item, dict):
                raise INDstocksAPIError("Unexpected live LTP quote row.")
            raw_price = item.get("live_price")
            if isinstance(raw_price, bool) or raw_price is None:
                continue
            try:
                price = float(raw_price)
            except (TypeError, ValueError, OverflowError):
                raise INDstocksAPIError("Invalid live LTP quote value.")
            if not math.isfinite(price) or price <= 0:
                raise INDstocksAPIError("Invalid live LTP quote value.")
            quote = {"live_price": price}
            for timestamp_field in ("provider_timestamp", "timestamp", "exchange_time", "last_trade_time", "last_updated"):
                if item.get(timestamp_field) is not None:
                    quote["provider_timestamp"] = item[timestamp_field]
                    break
            quotes[code] = quote
        return {"quotes": quotes, "mode": "read_only"}

    def get_index_ltp_quotes(self, indices: list[dict]) -> dict:
        """Fetch read-only index LTPs from the documented INDstocks price WebSocket."""
        if not isinstance(indices, list) or not 1 <= len(indices) <= 10:
            raise ValueError("One to ten verified index instruments are required.")
        token = self._token_provider() if self._token_provider else self._token
        if not isinstance(token, str) or not token.strip():
            raise INDstocksAPIError("INDstocks token provider did not return a valid token.")
        instrument_to_underlying = {}
        instruments = []
        for item in indices:
            if not isinstance(item, dict):
                raise ValueError("Invalid index instrument.")
            exchange = str(item.get("exchange", "")).strip().upper()
            security_id = str(item.get("security_id", "")).strip()
            underlying = str(item.get("underlying", "")).strip().upper()
            if exchange not in {"NSE", "BSE"} or not re.fullmatch(r"\d+", security_id):
                raise ValueError("Invalid verified index instrument.")
            if not underlying:
                raise ValueError("Index underlying is required.")
            segment = "NIDX" if exchange == "NSE" else "BIDX"
            instruments.append(segment + ":" + security_id)
            instrument_to_underlying[security_id] = underlying
        connection = None
        quotes = {}
        try:
            connection = websocket.create_connection(
                "wss://ws-prices.indstocks.com/api/v1/ws/prices",
                timeout=2.5,
                header=["Authorization: " + token.strip()],
                enable_multithread=False,
            )
            connection.send(json.dumps({"action": "subscribe", "mode": "ltp", "instruments": instruments}))
            deadline = time.monotonic() + 2.2
            while time.monotonic() < deadline and len(quotes) < len(instrument_to_underlying):
                connection.settimeout(max(0.1, deadline - time.monotonic()))
                try:
                    frame = connection.recv()
                except websocket.WebSocketTimeoutException:
                    break
                if not frame:
                    break
                try:
                    message = json.loads(frame)
                except (TypeError, ValueError):
                    continue
                if not isinstance(message, dict) or message.get("mode") != "ltp":
                    continue
                instrument = str(message.get("instrument", "")).strip()
                if ":" in instrument:
                    instrument = instrument.rsplit(":", 1)[-1]
                underlying = instrument_to_underlying.get(instrument)
                data = message.get("data")
                if not underlying or not isinstance(data, dict):
                    continue
                raw_price = data.get("ltp")
                if isinstance(raw_price, bool) or raw_price is None:
                    continue
                try:
                    price = float(raw_price)
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(price) and price > 0:
                    quote = {"live_price": price}
                    for timestamp_field in ("provider_timestamp", "timestamp", "exchange_time", "last_trade_time"):
                        timestamp_value = data.get(timestamp_field, message.get(timestamp_field))
                        if timestamp_value is not None:
                            quote["provider_timestamp"] = timestamp_value
                            break
                    quotes[underlying] = quote
        except websocket.WebSocketException as exc:
            raise INDstocksAPIError("INDstocks live index feed is unavailable.") from exc
        except OSError as exc:
            raise INDstocksAPIError("INDstocks live index feed connection failed.") from exc
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
        return {"quotes": quotes, "mode": "read_only"}
    def get_option_chain(
        self,
        *,
        exchange: str,
        underlying_scrip: str,
        expiry: str,
        strike_count: int = 10,
    ) -> dict:
        exchange_value = str(exchange).upper()
        if exchange_value not in {"NSE", "BSE"}:
            raise ValueError("exchange must be NSE or BSE.")
        scrip = str(underlying_scrip).strip()
        if not re.fullmatch(r"\d+", scrip):
            raise ValueError("underlying_scrip must be a numeric index security ID.")
        if isinstance(strike_count, bool) or not isinstance(strike_count, int) or not 1 <= strike_count <= 1000:
            raise ValueError("strike_count must be an integer between 1 and 1000.")
        payload = self._get(
            "/market/option-chain",
            {
                "exchange": exchange_value,
                "segment": "INDEX",
                "underlying-scrip": scrip,
                "expiry": self._validate_expiry(expiry),
                "strike_count": int(strike_count),
            },
        )
        data = payload.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("strikes"), dict):
            raise INDstocksAPIError("Unexpected option-chain response.")
        provider_timestamp = next((
            payload.get(key) for key in ("provider_timestamp", "timestamp", "server_time", "last_updated")
            if payload.get(key) is not None
        ), None)
        if provider_timestamp is not None:
            data = dict(data)
            data["_provider_timestamp"] = provider_timestamp
        return data
