"""Conservative rule-based momentum signals and chronological walk-forward splits.

Signals are computed only from completed candles. This module is a research
baseline, not a recommendation or a probability model. Run it on the actual
option-premium candle series being evaluated; underlying-index candles are not
a substitute for option-premium execution prices.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from trading.indicators import IndicatorInputError, calculate_indicators, normalize_candles


class StrategyInputError(ValueError):
    """Raised when strategy or walk-forward inputs are invalid."""


def generate_long_momentum_signals(
    candles: Sequence[Mapping[str, Any]],
    *,
    atr_multiple: float = 1.5,
    reward_risk: float = 2.0,
    minimum_adx: float = 20.0,
    rsi_floor: float = 50.0,
    rsi_ceiling: float = 70.0,
) -> dict:
    """Generate LONG-only premium momentum candidates from completed candles.

    A candidate requires EMA9 > EMA20, positive MACD histogram, RSI in the
    configured band, ADX above its floor, close above VWAP and bullish
    Supertrend. Entry is the following candle open. Stop/target distances are
    fixed from ATR known at signal close; gaps may make the bracket invalid.
    """
    try:
        rows = normalize_candles(candles, max_candles=20000)
    except IndicatorInputError as exc:
        raise StrategyInputError(str(exc)) from exc

    params = (atr_multiple, reward_risk, minimum_adx, rsi_floor, rsi_ceiling)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in params):
        raise StrategyInputError("Strategy parameters must be finite numeric values.")
    try:
        numeric_params = tuple(float(value) for value in params)
    except (TypeError, ValueError, OverflowError) as exc:
        raise StrategyInputError("Strategy parameters must be finite numeric values.") from exc
    if not all(math.isfinite(value) for value in numeric_params):
        raise StrategyInputError("Strategy parameters must be finite numeric values.")
    atr_multiple, reward_risk, minimum_adx, rsi_floor, rsi_ceiling = numeric_params

    if atr_multiple <= 0 or reward_risk <= 0 or minimum_adx < 0:
        raise StrategyInputError("ATR multiple/reward-risk must be positive and ADX non-negative.")
    if not 0 <= rsi_floor < rsi_ceiling <= 100:
        raise StrategyInputError("RSI bounds must satisfy 0 <= floor < ceiling <= 100.")

    indicators = calculate_indicators(rows)
    series = indicators["series"]
    signals = []
    for index, candle in enumerate(rows):
        if index + 1 >= len(rows):
            continue
        values = {key: series[key][index] for key in (
            "ema_9", "ema_20", "macd_histogram", "rsi_14", "adx_14",
            "vwap", "supertrend_direction", "atr_14",
        )}
        if any(value is None for value in values.values()):
            continue
        if not (
            values["ema_9"] > values["ema_20"]
            and values["macd_histogram"] > 0
            and rsi_floor <= values["rsi_14"] <= rsi_ceiling
            and values["adx_14"] >= minimum_adx
            and candle["close"] > values["vwap"]
            and values["supertrend_direction"] == 1
        ):
            continue
        risk = values["atr_14"] * atr_multiple
        if risk <= 0:
            continue
        entry_reference = candle["close"]
        signals.append({
            "signal_index": index,
            "signal_timestamp": candle.get("timestamp"),
            "direction": "LONG",
            "reference_close": entry_reference,
            "atr": values["atr_14"],
            "stop": round(entry_reference - risk, 6),
            "target": round(entry_reference + risk * reward_risk, 6),
            "quantity": 1,
            "entry_rule": "next_candle_open",
            "status": "candidate",
        })
    return {
        "strategy": "long_momentum_v1",
        "instrument_basis": "the supplied candle series",
        "candle_count": len(rows),
        "signal_count": len(signals),
        "signals": signals,
        "calibrated_probability": None,
        "notes": [
            "Signals use completed candles only and enter no earlier than the next candle open.",
            "For options research, supply the selected CE or PE premium candles; index candles cannot represent option execution prices.",
            "This is a baseline rule set, not a validated edge or investment recommendation.",
        ],
    }


def walk_forward_splits(
    candle_count: int,
    *,
    train_bars: int,
    validation_bars: int,
    test_bars: int,
    step_bars: int | None = None,
) -> list[dict]:
    """Return expanding chronological train/validation/test index windows."""
    if isinstance(candle_count, bool) or not isinstance(candle_count, int) or candle_count < 1:
        raise StrategyInputError("candle_count must be a positive integer.")
    sizes = (train_bars, validation_bars, test_bars)
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in sizes):
        raise StrategyInputError("Train, validation and test sizes must be positive integers.")
    step = test_bars if step_bars is None else step_bars
    if isinstance(step, bool) or not isinstance(step, int) or step < 1:
        raise StrategyInputError("step_bars must be a positive integer.")
    first_test_end = train_bars + validation_bars + test_bars
    if first_test_end > candle_count:
        return []

    splits = []
    test_start = train_bars + validation_bars
    while test_start + test_bars <= candle_count:
        splits.append({
            "train": {"start": 0, "end": train_bars},
            "validation": {"start": train_bars, "end": test_start},
            "test": {"start": test_start, "end": test_start + test_bars},
        })
        test_start += step
    return splits
