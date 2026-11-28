import unittest
from unittest.mock import patch

from trading.backtesting.dataset import DatasetInputError, build_target_before_stop_dataset


def candles():
    return [
        {"timestamp": i + 1, "open": 100 + i, "high": 102 + i,
         "low": 99 + i, "close": 101 + i, "volume": 1000}
        for i in range(4)
    ]


def indicator_result():
    keys = (
        "ema_9", "ema_20", "ema_50", "ema_200", "sma_20",
        "rsi_14", "macd", "macd_signal", "macd_histogram", "vwap",
        "adx_14", "atr_14", "bollinger_upper", "bollinger_middle",
        "bollinger_lower", "stochastic_k_14", "stochastic_d_3", "supertrend_10_3",
        "supertrend_direction",
    )
    return {"series": {key: [1.0, 2.0, 3.0, 4.0] for key in keys}}


class TargetBeforeStopDatasetTests(unittest.TestCase):
    @patch("trading.backtesting.dataset.run_bracket_backtest")
    @patch("trading.backtesting.dataset.generate_long_momentum_signals")
    @patch("trading.backtesting.dataset.calculate_indicators")
    def test_builds_signal_close_features_and_binary_resolved_labels(
        self, indicators, signals, backtest
    ):
        indicators.return_value = indicator_result()
        signals.return_value = {"strategy": "long_momentum_v1", "signals": [{"signal_index": 0}]}
        backtest.return_value = {"trades": [
            {"status": "closed", "signal_index": 0, "exit_index": 1, "exit_reason": "target"},
            {"status": "closed", "signal_index": 1, "exit_index": 2, "exit_reason": "stop"},
            {"status": "closed", "signal_index": 2, "exit_index": 3, "exit_reason": "time_exit"},
            {"status": "skipped", "signal_index": 3},
        ]}
        result = build_target_before_stop_dataset(
            candles(), round_trip_cost=10, slippage_bps=5, minimum_samples=30
        )
        self.assertEqual(result["sample_count"], 2)
        self.assertEqual([row["outcome"] for row in result["rows"]], [1, 0])
        self.assertEqual([row["label_end_timestamp"] for row in result["rows"]], [2, 3])
        self.assertEqual(result["rows"][0]["features"]["ema_9"], 1.0)
        self.assertEqual(result["excluded"]["time_exit"], 1)
        self.assertEqual(result["excluded"]["skipped"], 1)
        self.assertIsNone(result["probability"])

    def test_rejects_invalid_resolved_exit_index(self):
        with (
            patch("trading.backtesting.dataset.calculate_indicators", return_value=indicator_result()),
            patch("trading.backtesting.dataset.generate_long_momentum_signals",
                  return_value={"strategy": "long_momentum_v1", "signals": [{"signal_index": 0}]}),
            patch("trading.backtesting.dataset.run_bracket_backtest",
                  return_value={"trades": [{"status": "closed", "signal_index": 0,
                                            "exit_index": 99, "exit_reason": "target"}]}),
        ):
            with self.assertRaisesRegex(DatasetInputError, "Resolved trade indices"):
                build_target_before_stop_dataset(candles(), round_trip_cost=0, slippage_bps=0)

    def test_rejects_non_finite_numeric_features(self):
        for invalid in (float("nan"), float("inf"), float("-inf")):
            result = indicator_result()
            result["series"]["ema_9"][0] = invalid
            with (
                patch("trading.backtesting.dataset.calculate_indicators", return_value=result),
                patch("trading.backtesting.dataset.generate_long_momentum_signals",
                      return_value={"strategy": "long_momentum_v1", "signals": [{"signal_index": 0}]}),
                patch("trading.backtesting.dataset.run_bracket_backtest",
                      return_value={"trades": [{"status": "closed", "signal_index": 0,
                                                "exit_index": 1, "exit_reason": "target"}]}),
            ):
                with self.assertRaisesRegex(DatasetInputError, "must be finite"):
                    build_target_before_stop_dataset(candles(), round_trip_cost=0, slippage_bps=0)

    def test_rejects_boolean_features(self):
        result = indicator_result()
        result["series"]["ema_9"][0] = True
        with (
            patch("trading.backtesting.dataset.calculate_indicators", return_value=result),
            patch("trading.backtesting.dataset.generate_long_momentum_signals",
                  return_value={"strategy": "long_momentum_v1", "signals": [{"signal_index": 0}]}),
            patch("trading.backtesting.dataset.run_bracket_backtest",
                  return_value={"trades": [{"status": "closed", "signal_index": 0,
                                            "exit_index": 1, "exit_reason": "target"}]}),
        ):
            with self.assertRaisesRegex(DatasetInputError, "must not be boolean"):
                build_target_before_stop_dataset(candles(), round_trip_cost=0, slippage_bps=0)

    def test_rejects_missing_or_non_chronological_timestamps(self):
        data = candles()
        del data[0]["timestamp"]
        with self.assertRaises(DatasetInputError):
            build_target_before_stop_dataset(data, round_trip_cost=0, slippage_bps=0)
        data = candles()
        data[2]["timestamp"] = data[1]["timestamp"]
        with self.assertRaises(DatasetInputError):
            build_target_before_stop_dataset(data, round_trip_cost=0, slippage_bps=0)

    def test_rejects_more_than_indicator_engine_limit_before_calculation(self):
        data = [
            {"timestamp": i + 1, "open": 100, "high": 102,
             "low": 99, "close": 101, "volume": 1000}
            for i in range(2001)
        ]
        with patch("trading.backtesting.dataset.calculate_indicators") as indicators:
            with self.assertRaisesRegex(DatasetInputError, "1 to 2,000"):
                build_target_before_stop_dataset(data, round_trip_cost=0, slippage_bps=0)
        indicators.assert_not_called()

    def test_sufficient_rows_are_review_ready_not_training_ready(self):
        data = candles()
        with (
            patch("trading.backtesting.dataset.calculate_indicators", return_value=indicator_result()),
            patch("trading.backtesting.dataset.generate_long_momentum_signals",
                  return_value={"strategy": "long_momentum_v1", "signals": [{"signal_index": 0}]}),
            patch("trading.backtesting.dataset.run_bracket_backtest",
                  return_value={"trades": [
                      {"status": "closed", "signal_index": 0, "exit_index": 1,
                       "exit_reason": "target"}
                  ] * 30}),
        ):
            result = build_target_before_stop_dataset(
                data, round_trip_cost=0, slippage_bps=0, minimum_samples=30
            )
        self.assertEqual(result["sample_count"], 30)
        self.assertEqual(result["status"], "research_dataset_ready_for_review")
        self.assertIsNone(result["probability"])

    def test_reports_insufficient_data_without_fake_probability(self):
        with (
            patch("trading.backtesting.dataset.calculate_indicators", return_value=indicator_result()),
            patch("trading.backtesting.dataset.generate_long_momentum_signals",
                  return_value={"strategy": "long_momentum_v1", "signals": []}),
            patch("trading.backtesting.dataset.run_bracket_backtest", return_value={"trades": []}),
        ):
            result = build_target_before_stop_dataset(
                candles(), round_trip_cost=0, slippage_bps=0, minimum_samples=30
            )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["rows"], [])
        self.assertIsNone(result["probability"])


if __name__ == "__main__":
    unittest.main()
