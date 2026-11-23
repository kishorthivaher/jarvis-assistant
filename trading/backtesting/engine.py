"""Conservative, deterministic OHLCV bracket-trade backtesting.

A signal is generated at the close of signal_index and enters at the next
candle's open. If one candle touches both stop and target, stop is assumed to
fill first. Costs are explicit caller-supplied inputs; this module never
assumes a broker tariff or predicts future profitability.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


class BacktestInputError(ValueError):
    """Raised when a backtest request is malformed."""


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise BacktestInputError(f"{name} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise BacktestInputError(f"{name} must be numeric.") from exc
    if not math.isfinite(result):
        raise BacktestInputError(f"{name} must be finite.")
    return result


def _validate_candles(candles: Sequence[Mapping[str, Any]]) -> list[dict]:
    if isinstance(candles, (str, bytes)) or not isinstance(candles, Sequence):
        raise BacktestInputError("Candles must be a chronological sequence.")
    if not candles or len(candles) > 20000:
        raise BacktestInputError("Candle count must be between 1 and 20,000.")
    rows = []
    previous_timestamp = None
    for index, candle in enumerate(candles):
        if not isinstance(candle, Mapping):
            raise BacktestInputError(f"Candle {index} must be an object.")
        row = {
            key: _finite(candle.get(key), f"candle {index} {key}")
            for key in ("open", "high", "low", "close")
        }
        if min(row.values()) <= 0:
            raise BacktestInputError(f"Candle {index} prices must be positive.")
        if row["high"] < max(row["open"], row["close"], row["low"]):
            raise BacktestInputError(f"Candle {index} high is inconsistent.")
        if row["low"] > min(row["open"], row["close"], row["high"]):
            raise BacktestInputError(f"Candle {index} low is inconsistent.")
        session = candle.get("session")
        if session is not None:
            if not isinstance(session, str) or not session.strip():
                raise BacktestInputError(f"Candle {index} session must be a non-empty string.")
            row["session"] = session.strip()
        timestamp = candle.get("timestamp")
        if timestamp is not None:
            if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
                raise BacktestInputError(f"Candle {index} timestamp must be a finite number.")
            try:
                timestamp_is_finite = math.isfinite(float(timestamp))
            except OverflowError:
                timestamp_is_finite = False
            if not timestamp_is_finite:
                raise BacktestInputError(f"Candle {index} timestamp must be a finite number.")
            if previous_timestamp is not None and timestamp <= previous_timestamp:
                raise BacktestInputError("Candle timestamps must be strictly increasing.")
            previous_timestamp = timestamp
            row["timestamp"] = timestamp
        rows.append(row)
    session_count = sum("session" in row for row in rows)
    if session_count not in (0, len(rows)):
        raise BacktestInputError("Session labels must be present on every candle or none.")
    return rows


def run_bracket_backtest(
    candles: Sequence[Mapping[str, Any]],
    trades: Sequence[Mapping[str, Any]],
    *,
    round_trip_cost: float,
    slippage_bps: float,
    max_hold_bars: int = 30,
) -> dict:
    """Simulate non-overlapping LONG/SHORT bracket trades with conservative fills.

    Each trade needs signal_index, direction, target, stop and quantity.
    Entry is at the next candle open, never at the signal candle close.
    round_trip_cost is the total fee/tax amount per completed trade supplied by
    the caller. slippage_bps is applied adversely on both entry and exit.
    """
    rows = _validate_candles(candles)
    if not isinstance(trades, Sequence) or isinstance(trades, (str, bytes)):
        raise BacktestInputError("Trades must be a sequence.")
    if len(trades) > 5000:
        raise BacktestInputError("At most 5,000 candidate trades are supported.")
    fees = _finite(round_trip_cost, "round_trip_cost")
    slip_bps = _finite(slippage_bps, "slippage_bps")
    if fees < 0 or slip_bps < 0 or slip_bps >= 10000:
        raise BacktestInputError("Costs and slippage must be non-negative; slippage must be below 10,000 bps.")
    if isinstance(max_hold_bars, bool) or not isinstance(max_hold_bars, int) or not 1 <= max_hold_bars <= 2000:
        raise BacktestInputError("max_hold_bars must be between 1 and 2,000.")

    slip = slip_bps / 10000.0
    candidates = []
    for raw in trades:
        if not isinstance(raw, Mapping):
            raise BacktestInputError("Each trade must be an object.")
        try:
            signal_index = raw["signal_index"]
            direction = str(raw["direction"]).strip().upper()
            target = _finite(raw["target"], "target")
            stop = _finite(raw["stop"], "stop")
            quantity = _finite(raw["quantity"], "quantity")
        except KeyError as exc:
            raise BacktestInputError(f"Missing trade field: {exc.args[0]}.") from exc
        if isinstance(signal_index, bool) or not isinstance(signal_index, int) or not 0 <= signal_index < len(rows):
            raise BacktestInputError("signal_index is outside the candle sequence.")
        if direction not in {"LONG", "SHORT"}:
            raise BacktestInputError("direction must be LONG or SHORT.")
        if target <= 0 or stop <= 0 or quantity <= 0:
            raise BacktestInputError("Target, stop and quantity must be positive.")
        candidates.append({
            "signal_index": signal_index,
            "direction": direction,
            "target": target,
            "stop": stop,
            "quantity": quantity,
        })
    candidates.sort(key=lambda item: item["signal_index"])

    results = []
    last_exit_index = -1
    for trade in candidates:
        signal_index = trade["signal_index"]
        entry_index = signal_index + 1
        if entry_index >= len(rows):
            results.append({
                **trade, "status": "skipped", "reason": "no_next_candle",
            })
            continue
        if signal_index < last_exit_index:
            results.append({
                **trade, "status": "skipped", "reason": "overlapping_position",
            })
            continue

        signal_session = rows[signal_index].get("session")
        entry_session = rows[entry_index].get("session")
        if (signal_session is not None and entry_session is not None
                and signal_session != entry_session):
            results.append({
                **trade, "status": "skipped", "reason": "session_mismatch_at_entry",
            })
            continue

        entry_open = rows[entry_index]["open"]
        if trade["direction"] == "LONG":
            if not (trade["stop"] < entry_open < trade["target"]):
                results.append({
                    **trade, "status": "skipped", "reason": "invalid_bracket_at_entry",
                })
                continue
            entry_fill = entry_open * (1 + slip)
        else:
            if not (trade["target"] < entry_open < trade["stop"]):
                results.append({
                    **trade, "status": "skipped", "reason": "invalid_bracket_at_entry",
                })
                continue
            entry_fill = entry_open * (1 - slip)

        last_index = min(len(rows) - 1, entry_index + max_hold_bars - 1)
        exit_index = None
        exit_reason = None
        exit_reference = None
        for index in range(entry_index, last_index + 1):
            candle = rows[index]
            # Close at the prior session's final candle; never hold overnight.
            if index > entry_index:
                prior_session = rows[index - 1].get("session")
                current_session = candle.get("session")
                if (prior_session is not None and current_session is not None
                        and prior_session != current_session):
                    exit_index = index - 1
                    exit_reason = "session_exit"
                    exit_reference = rows[exit_index]["close"]
                    break
            if trade["direction"] == "LONG":
                stop_hit = candle["low"] <= trade["stop"]
                target_hit = candle["high"] >= trade["target"]
            else:
                stop_hit = candle["high"] >= trade["stop"]
                target_hit = candle["low"] <= trade["target"]

            # Intrabar order is unknowable from OHLC alone: choose stop first.
            if stop_hit:
                exit_index, exit_reason, exit_reference = index, "stop", trade["stop"]
                break
            if target_hit:
                exit_index, exit_reason, exit_reference = index, "target", trade["target"]
                break

        if exit_index is None:
            exit_index = last_index
            exit_reason = "time_exit"
            exit_reference = rows[last_index]["close"]

        if trade["direction"] == "LONG":
            exit_fill = exit_reference * (1 - slip)
            gross_pnl = (exit_fill - entry_fill) * trade["quantity"]
        else:
            exit_fill = exit_reference * (1 + slip)
            gross_pnl = (entry_fill - exit_fill) * trade["quantity"]
        net_pnl = gross_pnl - fees
        results.append({
            **trade,
            "status": "closed",
            "signal_index": signal_index,
            "entry_index": entry_index,
            "entry_price": round(entry_fill, 6),
            "exit_index": exit_index,
            "exit_price": round(exit_fill, 6),
            "exit_reason": exit_reason,
            "gross_pnl": round(gross_pnl, 6),
            "round_trip_cost": round(fees, 6),
            "net_pnl": round(net_pnl, 6),
        })
        last_exit_index = exit_index

    closed = [item for item in results if item["status"] == "closed"]
    target_hits = sum(item["exit_reason"] == "target" for item in closed)
    stop_hits = sum(item["exit_reason"] == "stop" for item in closed)
    wins = sum(item["net_pnl"] > 0 for item in closed)
    losses = sum(item["net_pnl"] < 0 for item in closed)
    gross_profit = sum(item["net_pnl"] for item in closed if item["net_pnl"] > 0)
    gross_loss = -sum(item["net_pnl"] for item in closed if item["net_pnl"] < 0)
    cumulative = peak = max_drawdown = 0.0
    for item in closed:
        cumulative += item["net_pnl"]
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    resolved = target_hits + stop_hits
    return {
        "status": "complete" if closed else "insufficient_data",
        "execution_model": "next_candle_open_stop_first_intrabar",
        "cost_model": {
            "round_trip_cost_per_trade": round(fees, 6),
            "slippage_bps_each_side": round(slip_bps, 4),
            "source": "caller_supplied_not_broker_verified",
        },
        "trade_count": len(closed),
        "skipped_count": len(results) - len(closed),
        "target_hits": target_hits,
        "stop_hits": stop_hits,
        "time_exits": sum(item["exit_reason"] == "time_exit" for item in closed),
        "session_exits": sum(item["exit_reason"] == "session_exit" for item in closed),
        "target_before_stop_rate": round(target_hits / resolved, 6) if resolved else None,
        "target_before_stop_sample_count": resolved,
        "win_rate": round(wins / len(closed), 6) if closed else None,
        "wins": wins,
        "losses": losses,
        "net_pnl": round(sum(item["net_pnl"] for item in closed), 6),
        "profit_factor": round(gross_profit / gross_loss, 6) if gross_loss else None,
        "profit_factor_note": None if gross_loss else "Undefined because this sample contains no net losing trades.",
        "expectancy_per_trade": round(sum(item["net_pnl"] for item in closed) / len(closed), 6) if closed else None,
        "max_drawdown": round(max_drawdown, 6),
        "calibrated_probability": None,
        "probability_note": "Historical sample rate is descriptive only; it is not a calibrated forward probability.",
        "trades": results,
    }
