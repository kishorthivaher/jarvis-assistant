import unittest

from trading.backtesting.walk_forward import (
    WalkForwardInputError,
    evaluate_long_momentum_walk_forward,
)


def rising_candles(count=420):
    rows = []
    price = 100.0
    for index in range(count):
        price += 0.35
        rows.append({
            "timestamp": index + 1,
            "open": price - 0.1,
            "high": price + 0.5,
            "low": price - 0.5,
            "close": price,
            "volume": 1000 + index,
        })
    return rows


class WalkForwardEvaluationTests(unittest.TestCase):
    def test_evaluates_disjoint_chronological_test_windows(self):
        result = evaluate_long_momentum_walk_forward(
            rising_candles(),
            train_bars=260,
            validation_bars=40,
            test_bars=40,
            round_trip_cost=0,
            slippage_bps=0,
        )
        self.assertEqual(result["split_count"], 3)
        self.assertEqual(result["evaluation"], "chronological_disjoint_out_of_sample")
        windows = [item["test"] for item in result["splits"]]
        for previous, current in zip(windows, windows[1:]):
            self.assertLessEqual(previous["end"], current["start"])
        self.assertIsNone(result["calibrated_probability"])

    def test_only_signals_inside_test_window_are_executed(self):
        result = evaluate_long_momentum_walk_forward(
            rising_candles(),
            train_bars=260,
            validation_bars=40,
            test_bars=40,
            round_trip_cost=0,
            slippage_bps=0,
        )
        for split in result["splits"]:
            start = split["test"]["start"]
            end = split["test"]["end"]
            for trade in split["trades"]:
                self.assertGreaterEqual(trade["signal_index"], start)
                self.assertLess(trade["signal_index"], end - 1)
                if trade["status"] == "closed":
                    self.assertLess(trade["entry_index"], end)
                    self.assertLess(trade["exit_index"], end)

    def test_target_before_stop_statistics_exclude_time_exits_and_keep_probability_unset(self):
        result = evaluate_long_momentum_walk_forward(
            rising_candles(), train_bars=260, validation_bars=40, test_bars=40,
            round_trip_cost=0, slippage_bps=0,
        )
        metrics = result['metrics']
        self.assertEqual(metrics['target_before_stop_sample_count'], metrics['target_hits'] + metrics['stop_hits'])
        self.assertIn('target_before_stop_wilson_95_ci', metrics)
        self.assertIsNone(result['calibrated_probability'])
        self.assertIn('time and session exits are excluded', result['probability_note'])

    def test_overlapping_test_windows_are_rejected(self):
        with self.assertRaises(WalkForwardInputError):
            evaluate_long_momentum_walk_forward(
                rising_candles(),
                train_bars=260,
                validation_bars=40,
                test_bars=40,
                step_bars=20,
                round_trip_cost=0,
                slippage_bps=0,
            )

    def test_insufficient_history_returns_explicit_status(self):
        result = evaluate_long_momentum_walk_forward(
            rising_candles(100),
            train_bars=60,
            validation_bars=30,
            test_bars=20,
            round_trip_cost=0,
            slippage_bps=0,
        )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["split_count"], 0)

    def test_fees_and_slippage_are_required_inputs_and_reported(self):
        result = evaluate_long_momentum_walk_forward(
            rising_candles(),
            train_bars=260,
            validation_bars=40,
            test_bars=40,
            round_trip_cost=12.5,
            slippage_bps=8,
        )
        self.assertEqual(result["cost_model"]["round_trip_cost_per_trade"], 12.5)
        self.assertEqual(result["cost_model"]["slippage_bps_each_side"], 8)

    def test_invalid_costs_are_rejected(self):
        for fees, slippage in [(-1, 0), (0, -1), (0, 10000), ("bad", 0), (0, float("inf"))]:
            with self.subTest(fees=fees, slippage=slippage):
                with self.assertRaises(WalkForwardInputError):
                    evaluate_long_momentum_walk_forward(
                        rising_candles(), train_bars=260, validation_bars=40,
                        test_bars=40, round_trip_cost=fees, slippage_bps=slippage,
                    )

    def test_boolean_string_and_overflow_costs_are_rejected(self):
        invalid_costs = (
            (True, 0),
            (0, False),
            ("12.5", 0),
            (0, "8"),
            (10 ** 400, 0),
        )
        for fees, slippage in invalid_costs:
            with self.subTest(fees=fees, slippage=slippage):
                with self.assertRaises(WalkForwardInputError):
                    evaluate_long_momentum_walk_forward(
                        rising_candles(), train_bars=260, validation_bars=40,
                        test_bars=40, round_trip_cost=fees, slippage_bps=slippage,
                    )

    def test_invalid_costs_are_rejected_even_when_history_is_insufficient(self):
        with self.assertRaises(WalkForwardInputError):
            evaluate_long_momentum_walk_forward(
                rising_candles(100), train_bars=260, validation_bars=40,
                test_bars=40, round_trip_cost=-1, slippage_bps=0,
            )

    def test_boolean_window_sizes_are_rejected(self):
        with self.assertRaises(WalkForwardInputError):
            evaluate_long_momentum_walk_forward(
                rising_candles(), train_bars=260, validation_bars=40,
                test_bars=True, round_trip_cost=0, slippage_bps=0,
            )


if __name__ == "__main__":
    unittest.main()
