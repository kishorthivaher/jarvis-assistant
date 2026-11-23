import unittest

from trading.strategy import (
    StrategyInputError,
    generate_long_momentum_signals,
    walk_forward_splits,
)


def make_candles(count=260):
    rows = []
    price = 100.0
    for index in range(count):
        # A rising series with regular shallow pullbacks keeps RSI realistic
        # while preserving the broader positive trend.
        price += (0.45, 0.40, -0.25, 0.30, -0.25)[index % 5]
        rows.append({
            "timestamp": index + 1,
            "open": price - 0.1,
            "high": price + 0.5,
            "low": price - 0.5,
            "close": price,
            "volume": 1000 + index,
        })
    return rows


class MomentumStrategyTests(unittest.TestCase):
    def test_returns_only_next_bar_long_candidates_with_brackets(self):
        rows = make_candles()
        result = generate_long_momentum_signals(rows)
        self.assertEqual(result["strategy"], "long_momentum_v1")
        self.assertGreater(result["signal_count"], 0)
        for signal in result["signals"]:
            self.assertEqual(signal["direction"], "LONG")
            self.assertEqual(signal["entry_rule"], "next_candle_open")
            self.assertLess(signal["stop"], signal["reference_close"])
            self.assertGreater(signal["target"], signal["reference_close"])
            self.assertLess(signal["signal_index"] + 1, len(rows))
        self.assertIsNone(result["calibrated_probability"])

    def test_short_history_produces_no_signal_not_fake_data(self):
        result = generate_long_momentum_signals(make_candles(30))
        self.assertEqual(result["signal_count"], 0)

    def test_invalid_strategy_parameters_are_rejected(self):
        invalid = (
            {"atr_multiple": 0},
            {"rsi_floor": 75, "rsi_ceiling": 70},
            {"atr_multiple": True},
            {"reward_risk": "2"},
            {"minimum_adx": 10 ** 400},
            {"rsi_floor": float("nan")},
            {"rsi_ceiling": float("inf")},
        )
        for parameters in invalid:
            with self.subTest(parameters=parameters):
                with self.assertRaises(StrategyInputError):
                    generate_long_momentum_signals(make_candles(), **parameters)

    def test_walk_forward_rejects_boolean_integer_parameters(self):
        invalid_cases = (
            (True, 40, 20, 10, None),
            (100, True, 20, 10, None),
            (100, 40, 20, False, None),
            (100, 40, 20, 10, True),
        )
        for candle_count, train, validation, test, step in invalid_cases:
            with self.subTest(values=(candle_count, train, validation, test, step)):
                with self.assertRaises(StrategyInputError):
                    walk_forward_splits(
                        candle_count,
                        train_bars=train,
                        validation_bars=validation,
                        test_bars=test,
                        step_bars=step,
                    )

    def test_walk_forward_windows_are_chronological_and_disjoint(self):
        splits = walk_forward_splits(
            100, train_bars=40, validation_bars=20, test_bars=10, step_bars=10,
        )
        self.assertEqual(len(splits), 4)
        first = splits[0]
        self.assertEqual(first["train"], {"start": 0, "end": 40})
        self.assertEqual(first["validation"], {"start": 40, "end": 60})
        self.assertEqual(first["test"], {"start": 60, "end": 70})
        for split in splits:
            self.assertLessEqual(split["train"]["end"], split["validation"]["start"])
            self.assertLessEqual(split["validation"]["end"], split["test"]["start"])

    def test_walk_forward_requires_enough_data_and_valid_sizes(self):
        self.assertEqual(
            walk_forward_splits(50, train_bars=30, validation_bars=15, test_bars=10), [],
        )
        with self.assertRaises(StrategyInputError):
            walk_forward_splits(100, train_bars=0, validation_bars=10, test_bars=10)


if __name__ == "__main__":
    unittest.main()
