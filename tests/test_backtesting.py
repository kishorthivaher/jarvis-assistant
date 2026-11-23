import unittest

from trading.backtesting.engine import BacktestInputError, run_bracket_backtest


def candles(rows):
    return [
        {"open": o, "high": h, "low": l, "close": c, "timestamp": i + 1}
        for i, (o, h, l, c) in enumerate(rows)
    ]


class BracketBacktestTests(unittest.TestCase):
    def test_long_target_hit_enters_next_candle_and_counts_target(self):
        data = candles([(100, 101, 99, 100), (100, 106, 99, 104), (104, 105, 103, 104)])
        result = run_bracket_backtest(
            data, [{"signal_index": 0, "direction": "LONG", "target": 105,
                    "stop": 95, "quantity": 2}],
            round_trip_cost=10, slippage_bps=0,
        )
        trade = result["trades"][0]
        self.assertEqual(trade["entry_index"], 1)
        self.assertEqual(trade["exit_reason"], "target")
        self.assertEqual(trade["gross_pnl"], 10)
        self.assertEqual(trade["net_pnl"], 0)
        self.assertEqual(result["target_before_stop_rate"], 1.0)
        self.assertIsNone(result["calibrated_probability"])

    def test_stop_wins_when_target_and_stop_touch_same_candle(self):
        data = candles([(100, 101, 99, 100), (100, 106, 94, 100)])
        result = run_bracket_backtest(
            data, [{"signal_index": 0, "direction": "LONG", "target": 105,
                    "stop": 95, "quantity": 1}],
            round_trip_cost=0, slippage_bps=0,
        )
        self.assertEqual(result["trades"][0]["exit_reason"], "stop")
        self.assertEqual(result["stop_hits"], 1)
        self.assertEqual(result["target_hits"], 0)

    def test_short_trade_applies_adverse_slippage_and_cost(self):
        data = candles([(100, 101, 99, 100), (100, 101, 94, 96)])
        result = run_bracket_backtest(
            data, [{"signal_index": 0, "direction": "SHORT", "target": 95,
                    "stop": 105, "quantity": 10}],
            round_trip_cost=5, slippage_bps=10,
        )
        trade = result["trades"][0]
        self.assertEqual(trade["exit_reason"], "target")
        self.assertLess(trade["net_pnl"], trade["gross_pnl"])

    def test_time_exit_uses_last_close_and_is_not_target_stop_sample(self):
        data = candles([(100, 101, 99, 100), (100, 102, 98, 101), (101, 103, 97, 102)])
        result = run_bracket_backtest(
            data, [{"signal_index": 0, "direction": "LONG", "target": 110,
                    "stop": 90, "quantity": 1}],
            round_trip_cost=0, slippage_bps=0, max_hold_bars=2,
        )
        self.assertEqual(result["trades"][0]["exit_reason"], "time_exit")
        self.assertEqual(result["target_before_stop_sample_count"], 0)
        self.assertIsNone(result["target_before_stop_rate"])

    def test_next_signal_after_exit_is_allowed_but_overlapping_is_skipped(self):
        data = candles([
            (100, 101, 99, 100), (100, 106, 99, 104),
            (104, 105, 103, 104), (104, 106, 103, 105),
        ])
        trades = [
            {"signal_index": 0, "direction": "LONG", "target": 105, "stop": 95, "quantity": 1},
            {"signal_index": 0, "direction": "LONG", "target": 110, "stop": 95, "quantity": 1},
            {"signal_index": 2, "direction": "LONG", "target": 106, "stop": 95, "quantity": 1},
        ]
        result = run_bracket_backtest(data, trades, round_trip_cost=0, slippage_bps=0)
        self.assertEqual(result["trades"][1]["reason"], "overlapping_position")
        self.assertEqual(result["trades"][2]["status"], "closed")

    def test_invalid_brackets_and_missing_next_candle_are_skipped(self):
        data = candles([(100, 101, 99, 100), (100, 101, 99, 100)])
        trades = [
            {"signal_index": 0, "direction": "LONG", "target": 95, "stop": 90, "quantity": 1},
            {"signal_index": 1, "direction": "LONG", "target": 110, "stop": 90, "quantity": 1},
        ]
        result = run_bracket_backtest(data, trades, round_trip_cost=0, slippage_bps=0)
        self.assertEqual(result["trades"][0]["reason"], "invalid_bracket_at_entry")
        self.assertEqual(result["trades"][1]["reason"], "no_next_candle")
        self.assertEqual(result["status"], "insufficient_data")

    def test_intraday_position_closes_at_previous_session_close(self):
        data = [
            {"open": 100, "high": 101, "low": 99, "close": 100, "timestamp": 1, "session": "2026-11-20"},
            {"open": 100, "high": 102, "low": 98, "close": 101, "timestamp": 2, "session": "2026-11-20"},
            {"open": 150, "high": 160, "low": 140, "close": 155, "timestamp": 3, "session": "2026-11-23"},
        ]
        result = run_bracket_backtest(
            data, [{"signal_index": 0, "direction": "LONG", "target": 120,
                    "stop": 90, "quantity": 1}],
            round_trip_cost=0, slippage_bps=0, max_hold_bars=10,
        )
        trade = result["trades"][0]
        self.assertEqual(trade["exit_reason"], "session_exit")
        self.assertEqual(trade["exit_index"], 1)
        self.assertEqual(trade["exit_price"], 101)
        self.assertEqual(result["session_exits"], 1)
        self.assertEqual(result["target_hits"], 0)
        self.assertIsNone(result["target_before_stop_rate"])

    def test_signal_is_not_entered_in_a_different_session(self):
        data = [
            {"open": 100, "high": 101, "low": 99, "close": 100, "timestamp": 1, "session": "2026-11-20"},
            {"open": 150, "high": 160, "low": 140, "close": 155, "timestamp": 2, "session": "2026-11-23"},
        ]
        result = run_bracket_backtest(
            data, [{"signal_index": 0, "direction": "LONG", "target": 170,
                    "stop": 90, "quantity": 1}],
            round_trip_cost=0, slippage_bps=0,
        )
        self.assertEqual(result["trade_count"], 0)
        self.assertEqual(result["trades"][0]["status"], "skipped")
        self.assertEqual(result["trades"][0]["reason"], "session_mismatch_at_entry")

    def test_rejects_partial_session_labels(self):
        data = [
            {"open": 100, "high": 101, "low": 99, "close": 100, "timestamp": 1, "session": "2026-11-20"},
            {"open": 100, "high": 101, "low": 99, "close": 100, "timestamp": 2},
        ]
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(
                data, [], round_trip_cost=0, slippage_bps=0,
            )

    def test_rejects_boolean_numeric_inputs_and_invalid_timestamps(self):
        data = candles([(100, 101, 99, 100), (100, 101, 99, 100)])
        data[0]["timestamp"] = True
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(data, [], round_trip_cost=0, slippage_bps=0)
        data = candles([(100, 101, 99, 100), (100, 101, 99, 100)])
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(data, [], round_trip_cost=True, slippage_bps=0)
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(data, [], round_trip_cost=10 ** 400, slippage_bps=0)
        huge_timestamp = candles([(100, 101, 99, 100), (100, 101, 99, 100)])
        huge_timestamp[0]["timestamp"] = 10 ** 400
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(huge_timestamp, [], round_trip_cost=0, slippage_bps=0)
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(
                candles([(100, 101, 99, 100), (100, 101, 99, 100)]),
                [{"signal_index": True, "direction": "LONG", "target": 110,
                  "stop": 90, "quantity": 1}], round_trip_cost=0, slippage_bps=0,
            )

    def test_profit_factor_and_drawdown_are_computed_from_net_results(self):
        data = candles([
            (100, 101, 99, 100), (100, 106, 99, 104),
            (104, 105, 103, 104), (104, 105, 94, 95),
        ])
        trades = [
            {"signal_index": 0, "direction": "LONG", "target": 105, "stop": 95, "quantity": 1},
            {"signal_index": 2, "direction": "LONG", "target": 110, "stop": 100, "quantity": 1},
        ]
        result = run_bracket_backtest(data, trades, round_trip_cost=0, slippage_bps=0)
        self.assertEqual(result["target_hits"], 1)
        self.assertEqual(result["stop_hits"], 1)
        self.assertGreater(result["max_drawdown"], 0)
        self.assertGreater(result["profit_factor"], 0)

    def test_rejects_invalid_candles_costs_and_trade_fields(self):
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest([], [], round_trip_cost=0, slippage_bps=0)
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(
                candles([(100, 99, 98, 100)]), [],
                round_trip_cost=0, slippage_bps=0,
            )
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(
                candles([(100, 101, 99, 100)]), [],
                round_trip_cost=-1, slippage_bps=0,
            )
        with self.assertRaises(BacktestInputError):
            run_bracket_backtest(
                candles([(100, 101, 99, 100)]),
                [{"signal_index": 0, "direction": "BUY", "target": 110,
                  "stop": 90, "quantity": 1}],
                round_trip_cost=0, slippage_bps=0,
            )


if __name__ == "__main__":
    unittest.main()
