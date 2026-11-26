"""Combined five-minute historical wave pattern research.

This module is deliberately read-only and research-only. It combines:
1) previous-session high/low and current-session running high/low context; and
2) the OHLC candle path and swing behaviour.

It reports historical match frequencies, never a guaranteed or calibrated
forward probability. Live order execution is outside this module.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_ALLOWED_MARKETS = {"NIFTY", "BANKNIFTY", "SENSEX"}
_FEATURE_COUNT = 8


class WaveResearchInputError(ValueError):
    """Raised when candle or wave-research inputs are invalid."""


def _session_date(candle: Mapping[str, Any]) -> str:
    value = candle.get("session_date")
    if value:
        try:
            return datetime.fromisoformat(str(value)[:10]).date().isoformat()
        except ValueError as exc:
            raise WaveResearchInputError("session_date must use YYYY-MM-DD format.") from exc
    stamp = candle.get("timestamp")
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
        raise WaveResearchInputError("Each candle requires a numeric timestamp or session_date.")
    if not math.isfinite(float(stamp)):
        raise WaveResearchInputError("Candle timestamp must be finite.")
    # Provider timestamps may be Unix seconds or milliseconds.
    seconds = float(stamp) / 1000.0 if float(stamp) > 10_000_000_000 else float(stamp)
    try:
        return datetime.fromtimestamp(seconds, tz=IST).date().isoformat()
    except (OverflowError, OSError, ValueError) as exc:
        raise WaveResearchInputError("Candle timestamp is outside the supported range.") from exc


def _validate_candles(candles: Sequence[Mapping[str, Any]]) -> list[dict]:
    if isinstance(candles, (str, bytes)) or not isinstance(candles, Sequence):
        raise WaveResearchInputError("Candles must be a chronological sequence.")
    if not 1 <= len(candles) <= 10000:
        raise WaveResearchInputError("Supply between 1 and 10,000 candles.")
    rows = []
    previous_stamp = None
    for index, raw in enumerate(candles):
        if not isinstance(raw, Mapping):
            raise WaveResearchInputError(f"Candle {index} must be an object.")
        values = {}
        for key in ("open", "high", "low", "close"):
            value = raw.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise WaveResearchInputError(f"Candle {index} requires numeric {key}.")
            value = float(value)
            if not math.isfinite(value) or value <= 0:
                raise WaveResearchInputError(f"Candle {index} {key} must be finite and positive.")
            values[key] = value
        if values["high"] < max(values["open"], values["close"], values["low"]):
            raise WaveResearchInputError(f"Candle {index} has an invalid high.")
        if values["low"] > min(values["open"], values["close"], values["high"]):
            raise WaveResearchInputError(f"Candle {index} has an invalid low.")
        stamp = raw.get("timestamp")
        if stamp is not None:
            if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
                raise WaveResearchInputError("Candle timestamps must be numeric.")
            if not math.isfinite(float(stamp)) or (previous_stamp is not None and stamp <= previous_stamp):
                raise WaveResearchInputError("Candle timestamps must be finite and strictly increasing.")
            previous_stamp = stamp
        values["session_date"] = _session_date(raw)
        values["timestamp"] = stamp
        rows.append(values)
    if any(rows[i]["session_date"] > rows[i + 1]["session_date"] for i in range(len(rows) - 1)):
        raise WaveResearchInputError("Candles must be ordered by trading session.")
    return rows


def _session_context(rows: list[dict]) -> list[dict | None]:
    """Attach prior completed-session levels and running current-session extremes."""
    sessions: dict[str, dict[str, float]] = {}
    for row in rows:
        day = row["session_date"]
        item = sessions.setdefault(day, {"high": row["high"], "low": row["low"]})
        item["high"] = max(item["high"], row["high"])
        item["low"] = min(item["low"], row["low"])

    days = sorted(sessions)
    previous_levels = {
        day: sessions[days[index - 1]] if index else None
        for index, day in enumerate(days)
    }
    running: dict[str, dict[str, float]] = {}
    context = []
    for row in rows:
        day = row["session_date"]
        current = running.setdefault(day, {"high": row["high"], "low": row["low"]})
        current["high"] = max(current["high"], row["high"])
        current["low"] = min(current["low"], row["low"])
        previous = previous_levels[day]
        if previous is None:
            context.append(None)
            continue
        context.append({
            "yesterday_high": previous["high"],
            "yesterday_low": previous["low"],
            "today_high": current["high"],
            "today_low": current["low"],
        })
    return context


def _feature_vectors(rows: list[dict], contexts: list[dict | None]) -> list[list[float] | None]:
    vectors: list[list[float] | None] = []
    for row, levels in zip(rows, contexts):
        if levels is None:
            vectors.append(None)
            continue
        scale = max(
            levels["yesterday_high"] - levels["yesterday_low"],
            row["high"] - row["low"],
            row["close"] * 0.0005,
        )
        # Eight dimensions: candle body/range, close position in candle,
        # distance to prior-day high/low, distance to today's running high/low,
        # and close displacement from the prior-day midpoint.
        midpoint = (levels["yesterday_high"] + levels["yesterday_low"]) / 2
        span = max(row["high"] - row["low"], scale * 0.01)
        vectors.append([
            (row["close"] - row["open"]) / scale,
            (row["high"] - row["low"]) / scale,
            (row["close"] - row["low"]) / span,
            (row["close"] - levels["yesterday_high"]) / scale,
            (row["close"] - levels["yesterday_low"]) / scale,
            (row["close"] - levels["today_high"]) / scale,
            (row["close"] - levels["today_low"]) / scale,
            (row["close"] - midpoint) / scale,
        ])
    return vectors


def _dtw_distance(left: list[list[float]], right: list[list[float]], band: int) -> float:
    """Constrained multivariate DTW distance, normalized by path length."""
    n, m = len(left), len(right)
    if not n or not m:
        return math.inf
    width = max(abs(n - m), band)
    previous = {0: 0.0}
    for i in range(1, n + 1):
        current = {}
        start, end = max(1, i - width), min(m, i + width)
        for j in range(start, end + 1):
            cost = math.sqrt(sum((a - b) ** 2 for a, b in zip(left[i - 1], right[j - 1])) / _FEATURE_COUNT)
            current[j] = cost + min(
                previous.get(j, math.inf),
                current.get(j - 1, math.inf),
                previous.get(j - 1, math.inf),
            )
        previous = current
    return previous.get(m, math.inf) / max(n, m)


def _forward_outcome(rows: list[dict], end_index: int, horizon_bars: int, threshold_pct: float) -> str | None:
    entry = rows[end_index]["close"]
    upper, lower = entry * (1 + threshold_pct), entry * (1 - threshold_pct)
    future = rows[end_index + 1:end_index + 1 + horizon_bars]
    if len(future) < horizon_bars:
        return None
    for candle in future:
        up_hit = candle["high"] >= upper
        down_hit = candle["low"] <= lower
        if up_hit and down_hit:
            return "ambiguous"
        if up_hit:
            return "up"
        if down_hit:
            return "down"
    final_return = (future[-1]["close"] - entry) / entry
    if final_return >= threshold_pct:
        return "up"
    if final_return <= -threshold_pct:
        return "down"
    return "sideways"


def research_combined_wave_patterns(
    candles: Sequence[Mapping[str, Any]],
    *,
    market: str,
    window_bars: int = 12,
    horizon_bars: int = 6,
    max_matches: int = 20,
    minimum_similarity: float = 0.60,
    threshold_pct: float = 0.001,
    dtw_band: int = 3,
) -> dict:
    """Match the latest combined wave against earlier sessions.

    The latest window is the query. Candidate windows must belong to earlier
    sessions and have a fully observed forward horizon before the query begins.
    Similarity is a shape score, not a probability. Frequencies are displayed
    only with the actual resolved sample count.
    """
    symbol = str(market).strip().upper()
    if symbol not in _ALLOWED_MARKETS:
        raise WaveResearchInputError("market must be NIFTY, BANKNIFTY, or SENSEX.")
    for name, value, low, high in (
        ("window_bars", window_bars, 5, 60),
        ("horizon_bars", horizon_bars, 1, 60),
        ("max_matches", max_matches, 1, 100),
        ("dtw_band", dtw_band, 0, 20),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise WaveResearchInputError(f"{name} must be an integer from {low} to {high}.")
    if isinstance(minimum_similarity, bool) or not isinstance(minimum_similarity, (int, float)) or not 0 <= minimum_similarity <= 1:
        raise WaveResearchInputError("minimum_similarity must be between 0 and 1.")
    if isinstance(threshold_pct, bool) or not isinstance(threshold_pct, (int, float)) or not math.isfinite(float(threshold_pct)) or not 0 < threshold_pct < 0.05:
        raise WaveResearchInputError("threshold_pct must be between 0 and 0.05.")

    rows = _validate_candles(candles)
    contexts = _session_context(rows)
    vectors = _feature_vectors(rows, contexts)
    if len(rows) < window_bars * 2 + horizon_bars:
        return {
            "status": "insufficient_data", "market": symbol,
            "timeframe_minutes": 5, "window_bars": window_bars,
            "horizon_bars": horizon_bars, "matches": [],
            "sample_count": 0, "historical_frequency": None,
            "probability": None,
            "message": "Not enough 5-minute history to compare completed prior-session waves.",
        }

    query_end = len(rows) - 1
    query_start = query_end - window_bars + 1
    query_day = rows[query_end]["session_date"]
    query_vectors = vectors[query_start:query_end + 1]
    if any(vector is None for vector in query_vectors):
        return {
            "status": "insufficient_data", "market": symbol,
            "timeframe_minutes": 5, "window_bars": window_bars,
            "horizon_bars": horizon_bars, "matches": [],
            "sample_count": 0, "historical_frequency": None,
            "probability": None,
            "message": "The latest session has no previous-session high/low context yet.",
        }

    candidates_by_session: dict[str, dict] = {}
    # Scan bounded history; only completed prior-session windows with a fully
    # observed outcome horizon are eligible. No current-session look-ahead.
    earliest = max(window_bars - 1, len(rows) - 10000)
    for end_index in range(earliest, query_start - horizon_bars + 1):
        start_index = end_index - window_bars + 1
        if start_index < 0 or rows[end_index]["session_date"] >= query_day:
            continue
        sample = vectors[start_index:end_index + 1]
        if len(sample) != window_bars or any(vector is None for vector in sample):
            continue
        distance = _dtw_distance(query_vectors, sample, dtw_band)
        similarity = math.exp(-distance)
        if similarity < float(minimum_similarity):
            continue
        outcome = _forward_outcome(rows, end_index, horizon_bars, float(threshold_pct))
        if outcome is None:
            continue
        day = rows[end_index]["session_date"]
        candidate = {
            "session_date": day,
            "start_timestamp": rows[start_index]["timestamp"],
            "end_timestamp": rows[end_index]["timestamp"],
            "similarity": round(similarity, 6),
            "outcome": outcome,
        }
        # Overlapping windows from one session are not independent samples.
        # Keep only that session's strongest match before counting frequencies.
        if day not in candidates_by_session or similarity > candidates_by_session[day]["similarity"]:
            candidates_by_session[day] = candidate

    candidates = sorted(
        candidates_by_session.values(),
        key=lambda item: item["similarity"],
        reverse=True,
    )
    matches = candidates[:max_matches]
    resolved = [item for item in matches if item["outcome"] in {"up", "down", "sideways"}]
    counts = {name: sum(item["outcome"] == name for item in resolved) for name in ("up", "down", "sideways")}
    total = len(resolved)
    frequencies = {name: round(count / total, 6) for name, count in counts.items()} if total else None
    return {
        "status": "ready" if total else "insufficient_data",
        "market": symbol,
        "timeframe_minutes": 5,
        "wave_methods": ["four_level_context", "ohlc_swing_path"],
        "levels": {
            "yesterday_high": contexts[query_end]["yesterday_high"],
            "yesterday_low": contexts[query_end]["yesterday_low"],
            "today_high": contexts[query_end]["today_high"],
            "today_low": contexts[query_end]["today_low"],
        },
        "window_bars": window_bars,
        "horizon_bars": horizon_bars,
        "threshold_pct": float(threshold_pct),
        "minimum_similarity": float(minimum_similarity),
        "match_count": len(matches),
        "sample_count": total,
        "ambiguous_count": sum(item["outcome"] == "ambiguous" for item in matches),
        "historical_frequency": frequencies,
        "probability": None,
        "probability_note": (
            "Historical frequencies only; not a calibrated forward probability or a promise. "
            "The sample is capped to the best similarity matches and ambiguous bars are excluded."
        ),
        "matches": matches,
    }
