"""Pure-Python technical indicators for JARVIS AI Trading.

Input candles must be chronological (oldest first) and belong to one instrument
and timeframe. VWAP is cumulative over the supplied session; callers should
supply a single trading session when session VWAP is required.

This module computes indicators only. It does not generate trade signals,
probabilities, orders, or investment recommendations.
"""
from __future__ import annotations

import math
from itertools import islice
from typing import Any, Iterable, Mapping


class IndicatorInputError(ValueError):
    """Raised when OHLCV input is malformed or unsafe to calculate."""


def _number(value: Any, field: str, index: int) -> float:
    if isinstance(value, bool):
        raise IndicatorInputError(f"Candle {index}: invalid {field}.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise IndicatorInputError(f"Candle {index}: invalid {field}.") from exc
    if not math.isfinite(result):
        raise IndicatorInputError(f"Candle {index}: {field} must be finite.")
    return result


def normalize_candles(candles: Iterable[Mapping[str, Any]], *, max_candles: int = 2000) -> list[dict]:
    if isinstance(candles, (str, bytes, Mapping)):
        raise IndicatorInputError("Candles must be a list of OHLCV objects.")
    if isinstance(max_candles, bool) or not isinstance(max_candles, int) or not 1 <= max_candles <= 20000:
        raise IndicatorInputError("max_candles must be between 1 and 20,000.")
    # Bound iterator consumption before materializing input; a generator may
    # be unbounded, so never call list(candles) directly.
    rows = list(islice(candles, max_candles + 1))
    if not rows:
        raise IndicatorInputError("At least one candle is required.")
    if len(rows) > max_candles:
        raise IndicatorInputError(f"At most {max_candles} candles are supported.")
    normalized = []
    previous_time = None
    for i, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise IndicatorInputError(f"Candle {i}: expected an object.")
        item = {key: _number(row.get(key), key, i) for key in ("open", "high", "low", "close", "volume")}
        if min(item["open"], item["high"], item["low"], item["close"]) <= 0:
            raise IndicatorInputError(f"Candle {i}: OHLC prices must be positive.")
        if item["volume"] < 0:
            raise IndicatorInputError(f"Candle {i}: volume cannot be negative.")
        if item["high"] < max(item["open"], item["close"], item["low"]):
            raise IndicatorInputError(f"Candle {i}: high is inconsistent.")
        if item["low"] > min(item["open"], item["close"], item["high"]):
            raise IndicatorInputError(f"Candle {i}: low is inconsistent.")
        timestamp = row.get("timestamp")
        if timestamp is not None:
            if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float, str)):
                raise IndicatorInputError("Candle timestamps must be numeric or non-empty strings.")
            if isinstance(timestamp, str) and not timestamp.strip():
                raise IndicatorInputError("Candle timestamps must be numeric or non-empty strings.")
            if isinstance(timestamp, (int, float)):
                try:
                    timestamp_is_finite = math.isfinite(float(timestamp))
                except OverflowError:
                    timestamp_is_finite = False
                if not timestamp_is_finite:
                    raise IndicatorInputError("Candle timestamps must be finite.")
            if previous_time is not None:
                current_is_numeric = isinstance(timestamp, (int, float))
                previous_is_numeric = isinstance(previous_time, (int, float))
                if current_is_numeric != previous_is_numeric:
                    raise IndicatorInputError("Candle timestamps must use a consistent format.")
                out_of_order = timestamp <= previous_time if current_is_numeric else timestamp <= previous_time
                if out_of_order:
                    raise IndicatorInputError("Candle timestamps must be strictly increasing.")
            previous_time = timestamp
            item["timestamp"] = timestamp
        if row.get("session") is not None:
            item["session"] = str(row["session"])
        normalized.append(item)
    return normalized


def _sma(values: list[float], period: int) -> list[float | None]:
    out = [None] * len(values)
    running = 0.0
    for i, value in enumerate(values):
        running += value
        if i >= period:
            running -= values[i - period]
        if i >= period - 1:
            out[i] = running / period
    return out


def _ema(values: list[float], period: int) -> list[float | None]:
    out = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    current = sum(values[:period]) / period
    out[period - 1] = current
    for i in range(period, len(values)):
        current = alpha * values[i] + (1.0 - alpha) * current
        out[i] = current
    return out


def _wilder(values: list[float | None], period: int) -> list[float | None]:
    out = [None] * len(values)
    valid = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(valid) < period:
        return out
    seed_items = valid[:period]
    if [i for i, _ in seed_items] != list(range(seed_items[0][0], seed_items[0][0] + period)):
        return out
    seed_index = seed_items[-1][0]
    current = sum(v for _, v in seed_items) / period
    out[seed_index] = current
    for i in range(seed_index + 1, len(values)):
        value = values[i]
        if value is None:
            continue
        current = ((current * (period - 1)) + value) / period
        out[i] = current
    return out


def _round_series(values: list[float | None], digits: int = 6) -> list[float | None]:
    return [round(v, digits) if v is not None and math.isfinite(v) else None for v in values]


def calculate_indicators(candles: Iterable[Mapping[str, Any]]) -> dict:
    """Return aligned indicator series and a latest-value snapshot."""
    rows = normalize_candles(candles)
    opens = [r["open"] for r in rows]
    highs = [r["high"] for r in rows]
    lows = [r["low"] for r in rows]
    closes = [r["close"] for r in rows]
    volumes = [r["volume"] for r in rows]
    count = len(rows)

    ema9, ema20 = _ema(closes, 9), _ema(closes, 20)
    ema50, ema200 = _ema(closes, 50), _ema(closes, 200)
    sma20 = _sma(closes, 20)

    gains = [None] + [max(closes[i] - closes[i - 1], 0.0) for i in range(1, count)]
    losses = [None] + [max(closes[i - 1] - closes[i], 0.0) for i in range(1, count)]
    avg_gain, avg_loss = _wilder(gains, 14), _wilder(losses, 14)
    rsi = [None] * count
    for i in range(count):
        if avg_gain[i] is not None and avg_loss[i] is not None:
            if avg_loss[i] == 0:
                rsi[i] = 100.0 if avg_gain[i] > 0 else 50.0
            else:
                rs = avg_gain[i] / avg_loss[i]
                rsi[i] = 100.0 - (100.0 / (1.0 + rs))

    ema12, ema26 = _ema(closes, 12), _ema(closes, 26)
    macd = [None if ema12[i] is None or ema26[i] is None else ema12[i] - ema26[i] for i in range(count)]
    macd_values = [v for v in macd if v is not None]
    macd_signal_compact = _ema(macd_values, 9)
    macd_signal = [None] * count
    j = 0
    for i, value in enumerate(macd):
        if value is not None:
            macd_signal[i] = macd_signal_compact[j]
            j += 1
    macd_hist = [None if macd[i] is None or macd_signal[i] is None else macd[i] - macd_signal[i] for i in range(count)]

    bb_mid = sma20
    bb_upper, bb_lower = [None] * count, [None] * count
    for i in range(19, count):
        window = closes[i - 19:i + 1]
        mean = sum(window) / 20
        variance = sum((x - mean) ** 2 for x in window) / 20
        deviation = math.sqrt(variance)
        bb_upper[i], bb_lower[i] = mean + 2 * deviation, mean - 2 * deviation

    true_range = [None] * count
    plus_dm = [None] * count
    minus_dm = [None] * count
    for i in range(1, count):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
        true_range[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    atr = _wilder(true_range, 14)
    sm_plus, sm_minus = _wilder(plus_dm, 14), _wilder(minus_dm, 14)
    plus_di, minus_di, dx = [None] * count, [None] * count, [None] * count
    for i in range(count):
        if atr[i] is not None and atr[i] > 0 and sm_plus[i] is not None and sm_minus[i] is not None:
            plus_di[i] = 100 * sm_plus[i] / atr[i]
            minus_di[i] = 100 * sm_minus[i] / atr[i]
            denominator = plus_di[i] + minus_di[i]
            dx[i] = 100 * abs(plus_di[i] - minus_di[i]) / denominator if denominator else 0.0
    adx = _wilder(dx, 14)

    stoch_k, stoch_d = [None] * count, [None] * count
    for i in range(13, count):
        lowest, highest = min(lows[i - 13:i + 1]), max(highs[i - 13:i + 1])
        stoch_k[i] = 50.0 if highest == lowest else 100 * (closes[i] - lowest) / (highest - lowest)
    valid_k = [v for v in stoch_k if v is not None]
    compact_d = _sma(valid_k, 3)
    j = 0
    for i, value in enumerate(stoch_k):
        if value is not None:
            stoch_d[i] = compact_d[j]
            j += 1

    typical = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(count)]
    cumulative_pv, cumulative_volume = 0.0, 0.0
    previous_session = rows[0].get("session")
    vwap = []
    for i, (price, volume) in enumerate(zip(typical, volumes)):
        session = rows[i].get("session")
        if session is not None and previous_session is not None and session != previous_session:
            cumulative_pv, cumulative_volume = 0.0, 0.0
        cumulative_pv += price * volume
        cumulative_volume += volume
        vwap.append(cumulative_pv / cumulative_volume if cumulative_volume else None)
        if session is not None:
            previous_session = session

    # Supertrend (10, 3), using Wilder ATR and prior final bands.
    st_atr = _wilder(true_range, 10)
    st_upper, st_lower = [None] * count, [None] * count
    supertrend, st_direction = [None] * count, [None] * count
    for i in range(count):
        if st_atr[i] is None:
            continue
        midpoint = (highs[i] + lows[i]) / 2
        basic_upper, basic_lower = midpoint + 3 * st_atr[i], midpoint - 3 * st_atr[i]
        if i == 0 or st_upper[i - 1] is None:
            st_upper[i], st_lower[i] = basic_upper, basic_lower
            st_direction[i] = 1
            supertrend[i] = basic_lower
            continue
        st_upper[i] = basic_upper if basic_upper < st_upper[i - 1] or closes[i - 1] > st_upper[i - 1] else st_upper[i - 1]
        st_lower[i] = basic_lower if basic_lower > st_lower[i - 1] or closes[i - 1] < st_lower[i - 1] else st_lower[i - 1]
        if st_direction[i - 1] == -1:
            st_direction[i] = 1 if closes[i] > st_upper[i] else -1
        else:
            st_direction[i] = -1 if closes[i] < st_lower[i] else 1
        supertrend[i] = st_lower[i] if st_direction[i] == 1 else st_upper[i]

    support, resistance = [None] * count, [None] * count
    for i in range(19, count):
        support[i] = min(lows[i - 19:i + 1])
        resistance[i] = max(highs[i - 19:i + 1])

    series = {
        "ema_9": ema9, "ema_20": ema20, "ema_50": ema50, "ema_200": ema200,
        "sma_20": sma20, "rsi_14": rsi,
        "macd": macd, "macd_signal": macd_signal, "macd_histogram": macd_hist,
        "bollinger_upper": bb_upper, "bollinger_middle": bb_mid, "bollinger_lower": bb_lower,
        "atr_14": atr, "adx_14": adx, "plus_di_14": plus_di, "minus_di_14": minus_di,
        "stochastic_k_14": stoch_k, "stochastic_d_3": stoch_d,
        "vwap": vwap, "supertrend_10_3": supertrend, "supertrend_direction": st_direction,
        "support_20": support, "resistance_20": resistance,
    }
    cleaned = {key: _round_series(value, 6) for key, value in series.items()}
    latest = {key: values[-1] if values else None for key, values in cleaned.items()}
    ready = {
        "ema_9": latest["ema_9"] is not None,
        "ema_20": latest["ema_20"] is not None,
        "ema_50": latest["ema_50"] is not None,
        "ema_200": latest["ema_200"] is not None,
        "rsi_14": latest["rsi_14"] is not None,
        "macd": latest["macd_histogram"] is not None,
        "adx_14": latest["adx_14"] is not None,
        "atr_14": latest["atr_14"] is not None,
        "vwap": latest["vwap"] is not None,
    }
    # A directional candidate requires at least four of five independent
    # indicator votes. ADX is a trend-strength filter; +DI/-DI supplies its
    # direction. Missing or neutral readings never count as a vote.
    rsi_value = latest["rsi_14"]
    ema9_value, ema20_value = latest["ema_9"], latest["ema_20"]
    macd_value = latest["macd_histogram"]
    adx_value = latest["adx_14"]
    plus_di_value, minus_di_value = latest["plus_di_14"], latest["minus_di_14"]
    supertrend_value = latest["supertrend_direction"]

    votes = {
        "rsi": (
            "BULLISH" if rsi_value is not None and rsi_value > 50
            else "BEARISH" if rsi_value is not None and rsi_value < 50
            else None
        ),
        "ema_9_20": (
            "BULLISH" if ema9_value is not None and ema20_value is not None and ema9_value > ema20_value
            else "BEARISH" if ema9_value is not None and ema20_value is not None and ema9_value < ema20_value
            else None
        ),
        "macd": (
            "BULLISH" if macd_value is not None and macd_value > 0
            else "BEARISH" if macd_value is not None and macd_value < 0
            else None
        ),
        "adx_direction": (
            "BULLISH" if adx_value is not None and adx_value >= 20
                and plus_di_value is not None and minus_di_value is not None
                and plus_di_value > minus_di_value
            else "BEARISH" if adx_value is not None and adx_value >= 20
                and plus_di_value is not None and minus_di_value is not None
                and minus_di_value > plus_di_value
            else None
        ),
        "supertrend": (
            "BULLISH" if supertrend_value == 1
            else "BEARISH" if supertrend_value == -1
            else None
        ),
    }
    bullish_votes = sum(value == "BULLISH" for value in votes.values())
    bearish_votes = sum(value == "BEARISH" for value in votes.values())
    consensus_direction = (
        "BULLISH" if bullish_votes >= 4
        else "BEARISH" if bearish_votes >= 4
        else None
    )
    consensus = {
        "rule": "at_least_4_of_5",
        "required_votes": 4,
        "available_votes": sum(value is not None for value in votes.values()),
        "bullish_votes": bullish_votes,
        "bearish_votes": bearish_votes,
        "direction": consensus_direction,
        "candidate": consensus_direction is not None,
        "votes": votes,
        "probability": None,
        "probability_status": "not_validated",
        "note": (
            "Technical indicator consensus only; not a calibrated win probability "
            "or an automatic trade recommendation."
        ),
    }

    return {
        "candle_count": count,
        "latest_close": closes[-1],
        "latest_timestamp": rows[-1].get("timestamp"),
        "ready": ready,
        "series": cleaned,
        "latest": latest,
        "consensus": consensus,
        "status": "ready" if all(ready.values()) else "insufficient_history",
        "notes": [
            "VWAP resets when a candle's optional session field changes; without session labels it is cumulative over the supplied candles.",
            "Warm-up values are null until enough candles exist.",
            "Indicators are descriptive calculations, not a prediction or probability of profit.",
            "Consensus requires at least four of RSI, EMA 9/20, MACD histogram, ADX with +DI/-DI direction, and Supertrend.",
        ],
    }
