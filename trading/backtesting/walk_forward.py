"""Walk-forward out-of-sample evaluation for option-premium strategies.

Each test window is evaluated only after its candles become available. Earlier
candles are retained solely as indicator warm-up history. Test windows must not
overlap, and each window is simulated independently so positions cannot leak
across evaluation boundaries.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from trading.backtesting.engine import BacktestInputError, run_bracket_backtest
from trading.strategy import (
    StrategyInputError,
    generate_long_momentum_signals,
    walk_forward_splits,
)


class WalkForwardInputError(ValueError):
    """Raised when walk-forward evaluation inputs are invalid."""


def _wilson_interval(successes: int, total: int) -> list[float]:
    """95% Wilson score interval for a binomial sample proportion."""
    if total <= 0:
        return [0.0, 1.0]
    z = 1.959963984540054
    rate = successes / total
    z2 = z * z
    denominator = 1 + z2 / total
    center = (rate + z2 / (2 * total)) / denominator
    margin = z * math.sqrt((rate * (1 - rate) / total) + z2 / (4 * total * total)) / denominator
    return [round(max(0.0, center - margin), 6), round(min(1.0, center + margin), 6)]


def _summarize_trades(trades: list[dict]) -> dict:
    closed = [trade for trade in trades if trade.get("status") == "closed"]
    wins = sum(trade["net_pnl"] > 0 for trade in closed)
    losses = sum(trade["net_pnl"] < 0 for trade in closed)
    gross_profit = sum(trade["net_pnl"] for trade in closed if trade["net_pnl"] > 0)
    gross_loss = -sum(trade["net_pnl"] for trade in closed if trade["net_pnl"] < 0)
    cumulative = peak = drawdown = 0.0
    for trade in closed:
        cumulative += trade["net_pnl"]
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
    target_hits = sum(trade["exit_reason"] == "target" for trade in closed)
    stop_hits = sum(trade["exit_reason"] == "stop" for trade in closed)
    resolved = target_hits + stop_hits
    count = len(closed)
    return {
        "trade_count": count,
        "skipped_count": len(trades) - count,
        "target_hits": target_hits,
        "stop_hits": stop_hits,
        "time_exits": sum(trade["exit_reason"] == "time_exit" for trade in closed),
        "session_exits": sum(trade["exit_reason"] == "session_exit" for trade in closed),
        "target_before_stop_sample_rate": round(target_hits / resolved, 6) if resolved else None,
        "target_before_stop_sample_count": resolved,
        "target_before_stop_wilson_95_ci": _wilson_interval(target_hits, resolved) if resolved else None,
        "win_rate": round(wins / count, 6) if count else None,
        "net_pnl": round(sum(trade["net_pnl"] for trade in closed), 6),
        "profit_factor": round(gross_profit / gross_loss, 6) if gross_loss else None,
        "expectancy_per_trade": round(sum(trade["net_pnl"] for trade in closed) / count, 6) if count else None,
        "max_drawdown": round(drawdown, 6),
    }


def evaluate_long_momentum_walk_forward(
    candles: Sequence[Mapping[str, Any]],
    *,
    train_bars: int,
    validation_bars: int,
    test_bars: int,
    round_trip_cost: float,
    slippage_bps: float,
    step_bars: int | None = None,
    max_hold_bars: int = 30,
    quantity: int = 1,
    atr_multiple: float = 1.5,
    reward_risk: float = 2.0,
    minimum_adx: float = 20.0,
    rsi_floor: float = 50.0,
    rsi_ceiling: float = 70.0,
) -> dict:
    """Evaluate long_momentum_v1 on disjoint, chronological held-out windows.

    Costs are explicit caller inputs. Each test window receives all prior
    candles as indicator warm-up history, but only signals formed inside that
    window are executed. Trades are restricted to that window; no trade or
    position is carried into another test window.
    """
    if isinstance(candles, (str, bytes)) or not isinstance(candles, Sequence):
        raise WalkForwardInputError("Candles must be a chronological sequence.")
    step = test_bars if step_bars is None else step_bars
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise WalkForwardInputError("quantity must be a positive verified integer lot size.")
    if isinstance(test_bars, bool) or not isinstance(test_bars, int) or test_bars < 1:
        raise WalkForwardInputError("test_bars must be a positive integer.")
    if isinstance(step, bool) or not isinstance(step, int) or step < test_bars:
        raise WalkForwardInputError("step_bars must be at least test_bars so test windows do not overlap.")

    # Validate costs before the insufficient-history return as well: callers
    # must never receive a seemingly valid result with malformed assumptions.
    raw_costs = (round_trip_cost, slippage_bps)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in raw_costs):
        raise WalkForwardInputError("Fees and slippage must be numeric values, not booleans or strings.")
    try:
        fees = float(round_trip_cost)
        slip_bps = float(slippage_bps)
    except (TypeError, ValueError, OverflowError) as exc:
        raise WalkForwardInputError("Fees and slippage must be finite numeric values.") from exc
    if not math.isfinite(fees) or not math.isfinite(slip_bps):
        raise WalkForwardInputError("Fees and slippage must be finite.")
    if fees < 0 or slip_bps < 0 or slip_bps >= 10000:
        raise WalkForwardInputError("Fees and slippage must be non-negative; slippage must be below 10,000 bps.")

    try:
        splits = walk_forward_splits(
            len(candles),
            train_bars=train_bars,
            validation_bars=validation_bars,
            test_bars=test_bars,
            step_bars=step,
        )
    except StrategyInputError as exc:
        raise WalkForwardInputError(str(exc)) from exc

    if not splits:
        return {
            "status": "insufficient_data",
            "strategy": "long_momentum_v1",
            "split_count": 0,
            "metrics": _summarize_trades([]),
            "splits": [],
            "calibrated_probability": None,
            "probability_note": "No held-out test windows; no forward probability is available.",
        }

    split_results = []
    all_trades = []
    for split_number, split in enumerate(splits, start=1):
        test_start = split["test"]["start"]
        test_end = split["test"]["end"]
        # Only data available through this test window is passed to the strategy.
        available_candles = candles[:test_end]
        try:
            generated = generate_long_momentum_signals(
                available_candles,
                atr_multiple=atr_multiple,
                reward_risk=reward_risk,
                minimum_adx=minimum_adx,
                rsi_floor=rsi_floor,
                rsi_ceiling=rsi_ceiling,
            )
            candidates = [
                {**signal, "quantity": quantity}
                for signal in generated["signals"]
                if test_start <= signal["signal_index"] < test_end - 1
            ]
            backtest = run_bracket_backtest(
                available_candles,
                candidates,
                round_trip_cost=round_trip_cost,
                slippage_bps=slippage_bps,
                max_hold_bars=max_hold_bars,
            )
        except (StrategyInputError, BacktestInputError) as exc:
            raise WalkForwardInputError(str(exc)) from exc

        trades = []
        for trade in backtest["trades"]:
            item = dict(trade)
            item["split"] = split_number
            trades.append(item)
        all_trades.extend(trades)
        split_results.append({
            "split": split_number,
            "train": split["train"],
            "validation": split["validation"],
            "test": split["test"],
            "candidate_signal_count": len(candidates),
            "metrics": _summarize_trades(trades),
            "trades": trades,
        })

    metrics = _summarize_trades(all_trades)
    return {
        "status": "complete" if metrics["trade_count"] else "insufficient_data",
        "strategy": "long_momentum_v1",
        "evaluation": "chronological_disjoint_out_of_sample",
        "instrument_basis": "caller_supplied_candle_series; options require actual CE/PE premium candles",
        "split_count": len(split_results),
        "quantity_per_contract": quantity,
        "quantity_per_trade": quantity,
        "quantity_basis": "verified_option_contract_lot_size",
        "cost_model": {
            "round_trip_cost_per_trade": round(fees, 6),
            "slippage_bps_each_side": round(slip_bps, 4),
            "source": "caller_supplied_not_broker_verified",
        },
        "metrics": metrics,
        "splits": split_results,
        "calibrated_probability": None,
        "probability_note": (
            "Target-before-stop sample rate and Wilson interval are descriptive historical statistics only. "
            "They are not calibrated forward probabilities; time and session exits are excluded from the resolved-outcome denominator."
        ),
        "limitations": [
            "Training and validation windows are retained as chronological history and indicator warm-up; this baseline does not tune parameters.",
            "Signals are restricted to each held-out test window and enter at the next candle open.",
            "Positions are closed within their test window; no positions carry across test boundaries.",
            "Fees and slippage are supplied by the caller and are not verified broker tariffs.",
            "For options, the supplied candles must be for the exact CE or PE premium contract being tested.",
        ],
    }
