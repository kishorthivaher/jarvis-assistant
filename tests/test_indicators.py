import math
import unittest

from trading.indicators import IndicatorInputError, calculate_indicators, normalize_candles


def candles(count=260, direction=1):
    rows = []
    for i in range(count):
        close = 100 + direction * i * 0.25
        rows.append({
            "timestamp": f"2026-11-22T09:{i // 60:02d}:{i % 60:02d}",
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 1000 + i,
        })
    return rows


class IndicatorEngineTests(unittest.TestCase):
    def test_all_indicators_ready_after_sufficient_history(self):
        result = calculate_indicators(candles())
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["candle_count"], 260)
        self.assertTrue(all(result["ready"].values()))
        self.assertIsNotNone(result["latest"]["ema_200"])
        self.assertIsNotNone(result["latest"]["adx_14"])
        self.assertIsNotNone(result["latest"]["supertrend_10_3"])

    def test_warmup_values_are_null_not_fabricated(self):
        # Twenty candles are below the 14-period ADX warm-up requirement.
        result = calculate_indicators(candles(20))
        self.assertEqual(result["status"], "insufficient_history")
        self.assertIsNone(result["latest"]["ema_50"])
        self.assertIsNone(result["latest"]["ema_200"])
        self.assertIsNone(result["latest"]["adx_14"])

    def test_rsi_handles_strong_uptrend_and_downtrend(self):
        rising = calculate_indicators(candles(40, 1))
        falling = calculate_indicators(candles(40, -1))
        self.assertEqual(rising["latest"]["rsi_14"], 100.0)
        self.assertEqual(falling["latest"]["rsi_14"], 0.0)

    def test_vwap_uses_typical_price_and_volume(self):
        data = [
            {"open": 9, "high": 11, "low": 9, "close": 10, "volume": 10},
            {"open": 11, "high": 13, "low": 11, "close": 12, "volume": 30},
        ]
        result = calculate_indicators(data)
        expected = (((11 + 9 + 10) / 3) * 10 + ((13 + 11 + 12) / 3) * 30) / 40
        self.assertAlmostEqual(result["latest"]["vwap"], expected, places=5)

    def test_rejects_invalid_ohlcv_and_non_monotonic_timestamps(self):
        bad = candles(2)
        bad[1]["volume"] = -1
        with self.assertRaises(IndicatorInputError):
            normalize_candles(bad)
        bad = candles(2)
        bad[1]["timestamp"] = bad[0]["timestamp"]
        with self.assertRaises(IndicatorInputError):
            normalize_candles(bad)

    def test_rejects_boolean_ohlcv_and_invalid_timestamps(self):
        bad = [{"open": True, "high": 11, "low": 9, "close": 10, "volume": 1}]
        with self.assertRaises(IndicatorInputError):
            normalize_candles(bad)
        for timestamp in (True, float("inf"), "", object(), 10 ** 400):
            bad = [{"open": 10, "high": 11, "low": 9, "close": 10, "volume": 1, "timestamp": timestamp}]
            with self.subTest(timestamp=timestamp):
                with self.assertRaises(IndicatorInputError):
                    normalize_candles(bad)

    def test_rejects_inconsistent_high_low_and_excessive_history(self):
        bad = [{"open": 10, "high": 9, "low": 8, "close": 10, "volume": 1}]
        with self.assertRaises(IndicatorInputError):
            calculate_indicators(bad)
        with self.assertRaises(IndicatorInputError):
            normalize_candles(candles(2001))

    def test_constant_prices_keep_rsi_neutral_and_finite(self):
        data = [{"open": 100, "high": 100, "low": 100, "close": 100, "volume": 0} for _ in range(40)]
        result = calculate_indicators(data)
        self.assertEqual(result["latest"]["rsi_14"], 50.0)
        self.assertTrue(math.isfinite(result["latest"]["bollinger_middle"]))


    def test_vwap_resets_between_explicit_sessions(self):
        data = [
            {"open": 9, "high": 11, "low": 9, "close": 10, "volume": 10, "session": "day-1"},
            {"open": 19, "high": 21, "low": 19, "close": 20, "volume": 10, "session": "day-2"},
        ]
        result = calculate_indicators(data)
        self.assertAlmostEqual(result["latest"]["vwap"], 20.0, places=5)

    def test_unbounded_generator_consumption_is_capped(self):
        consumed = 0

        def unbounded_candles():
            nonlocal consumed
            while True:
                consumed += 1
                yield {"open": 10, "high": 11, "low": 9, "close": 10, "volume": 1}

        with self.assertRaises(IndicatorInputError):
            normalize_candles(unbounded_candles(), max_candles=3)
        self.assertEqual(consumed, 4)

    def test_max_candles_rejects_invalid_limits(self):
        for limit in (True, False, 0, -1, 1.5, "10", 20001, None):
            with self.subTest(max_candles=limit):
                with self.assertRaises(IndicatorInputError):
                    normalize_candles(candles(1), max_candles=limit)

    def test_max_candles_accepts_valid_custom_limit(self):
        normalized = normalize_candles(candles(2), max_candles=2)
        self.assertEqual(len(normalized), 2)

if __name__ == "__main__":
    unittest.main()
