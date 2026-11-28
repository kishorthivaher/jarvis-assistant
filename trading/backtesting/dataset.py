"""Leakage-conscious feature/label extraction for option-premium research.

This module prepares labelled historical examples; it does not train a model
or emit a probability. Only resolved target/stop trades are labelled.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from trading.backtesting.engine import BacktestInputError, run_bracket_backtest
from trading.indicators import IndicatorInputError, calculate_indicators
from trading.strategy import StrategyInputError, generate_long_momentum_signals


class DatasetInputError(ValueError):
    """Raised when historical feature/label inputs are malformed."""


_FEATURE_SERIES_KEYS = {
    "ema_9": "ema_9", "ema_20": "ema_20", "ema_50": "ema_50",
    "ema_200": "ema_200", "sma_20": "sma_20", "rsi_14": "rsi_14",
    "macd": "macd", "macd_signal": "macd_signal",
    "macd_histogram": "macd_histogram", "vwap": "vwap",
    "adx_14": "adx_14", "atr_14": "atr_14",
    "bollinger_upper": "bollinger_upper",
    "bollinger_middle": "bollinger_middle",
    "bollinger_lower": "bollinger_lower",
    "stochastic_k": "stochastic_k_14",
    "stochastic_d": "stochastic_d_3",
    "supertrend": "supertrend_10_3",
    "supertrend_direction": "supertrend_direction",
}
_FEATURE_KEYS = tuple(_FEATURE_SERIES_KEYS)


def build_target_before_stop_dataset(
    candles: Sequence[Mapping[str, Any]],
    *,
    round_trip_cost: float,
    slippage_bps: float,
    quantity: int = 1,
    minimum_samples: int = 100,
    max_hold_bars: int = 30,
    atr_multiple: float = 1.5,
    reward_risk: float = 2.0,
    minimum_adx: float = 20.0,
    rsi_floor: float = 50.0,
    rsi_ceiling: float = 70.0,
) -> dict:
    """Create model features and binary outcomes from exact-contract candles.

    Supply actual CE/PE premium candles, not underlying-index candles.
    Features are taken only at the completed signal candle. The backtest
    enters at the next candle open with conservative stop-first fills.
    Time/session exits and skipped trades are excluded from binary labels.
    """
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise DatasetInputError("quantity must be a positive verified integer lot size.")
    if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or not 30 <= minimum_samples <= 100000:
        raise DatasetInputError("minimum_samples must be an integer between 30 and 100,000.")
    if isinstance(candles, (str, bytes)) or not isinstance(candles, Sequence) or not 1 <= len(candles) <= 2000:
        raise DatasetInputError("Candles must be a sequence containing 1 to 2,000 rows.")

    previous = None
    for index, candle in enumerate(candles):
        if not isinstance(candle, Mapping):
            raise DatasetInputError(f"Candle {index} must be an object.")
        timestamp = candle.get("timestamp")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            raise DatasetInputError(f"Candle {index} requires a numeric timestamp.")
        try:
            valid = math.isfinite(float(timestamp))
        except OverflowError:
            valid = False
        if not valid or (previous is not None and timestamp <= previous):
            raise DatasetInputError("Candle timestamps must be finite and strictly increasing.")
        previous = timestamp

    try:
        indicators = calculate_indicators(candles)
        generated = generate_long_momentum_signals(
            candles,
            atr_multiple=atr_multiple,
            reward_risk=reward_risk,
            minimum_adx=minimum_adx,
            rsi_floor=rsi_floor,
            rsi_ceiling=rsi_ceiling,
        )
        quantity_signals = [
            {**signal, "quantity": quantity}
            for signal in generated["signals"]
        ]
        backtest = run_bracket_backtest(
            candles,
            quantity_signals,
            round_trip_cost=round_trip_cost,
            slippage_bps=slippage_bps,
            max_hold_bars=max_hold_bars,
        )
    except (IndicatorInputError, StrategyInputError, BacktestInputError) as exc:
        raise DatasetInputError(str(exc)) from exc

    series = indicators["series"]
    rows = []
    excluded = {"time_exit": 0, "session_exit": 0, "skipped": 0}
    for trade in backtest["trades"]:
        if trade.get("status") != "closed":
            excluded["skipped"] += 1
            continue
        reason = trade.get("exit_reason")
        if reason not in {"target", "stop"}:
            excluded[reason if reason in excluded else "time_exit"] += 1
            continue

        signal_index = trade.get("signal_index")
        exit_index = trade.get("exit_index")
        if (
            isinstance(signal_index, bool) or not isinstance(signal_index, int)
            or isinstance(exit_index, bool) or not isinstance(exit_index, int)
            or not 0 <= signal_index < exit_index < len(candles)
        ):
            raise DatasetInputError("Resolved trade indices must be valid and exit after the signal candle.")

        features = {
            feature_name: series[series_name][signal_index]
            for feature_name, series_name in _FEATURE_SERIES_KEYS.items()
        }
        if any(value is None for value in features.values()):
            excluded["skipped"] += 1
            continue
        # Reject corrupt numeric features rather than allowing NaN/inf into
        # training or calibration. Categorical direction values remain valid.
        for feature_name, value in features.items():
            if isinstance(value, bool):
                raise DatasetInputError(f"Feature {feature_name} must not be boolean.")
            if isinstance(value, (int, float)) and not math.isfinite(float(value)):
                raise DatasetInputError(f"Feature {feature_name} must be finite.")
            if not isinstance(value, (int, float, str)):
                raise DatasetInputError(f"Feature {feature_name} has an unsupported value.")
            if isinstance(value, str) and not value.strip():
                raise DatasetInputError(f"Feature {feature_name} must not be blank.")
        rows.append({
            "timestamp": candles[signal_index]["timestamp"],
            "label_end_timestamp": candles[exit_index]["timestamp"],
            "signal_index": signal_index,
            "features": features,
            "outcome": 1 if reason == "target" else 0,
            "label": "target_before_stop" if reason == "target" else "stop_before_target",
        })

    return {
        "status": "research_dataset_ready_for_review" if len(rows) >= minimum_samples else "insufficient_data",
        "instrument_basis": "caller_supplied_exact_option_premium_candles",
        "strategy": generated["strategy"],
        "quantity_per_trade": quantity,
        "feature_count": len(_FEATURE_KEYS),
        "feature_names": list(_FEATURE_KEYS),
        "sample_count": len(rows),
        "minimum_samples": minimum_samples,
        "target_before_stop_count": sum(row["outcome"] == 1 for row in rows),
        "stop_before_target_count": sum(row["outcome"] == 0 for row in rows),
        "excluded": excluded,
        "rows": rows,
        "probability": None,
        "note": (
            "Feature/label dataset only. No model is fitted and no probability is produced. "
            "Rows require exact CE/PE premium candles; time exits are excluded; features "
            "are captured at signal close and entry occurs at the next candle open."
        ),
    }
