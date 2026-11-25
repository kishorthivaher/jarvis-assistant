import unittest

from trading.indicators import calculate_indicators


class IndicatorConsensusTests(unittest.TestCase):
    @staticmethod
    def candles(direction):
        rows = []
        price = 100.0
        for index in range(100):
            previous = price
            price += direction * (0.8 if direction else 0.0)
            rows.append({
                "open": previous,
                "high": max(previous, price) + 0.2,
                "low": min(previous, price) - 0.2,
                "close": price,
                "volume": 1000,
                "timestamp": index + 1,
            })
        return rows

    def test_strong_uptrend_requires_four_bullish_votes(self):
        result = calculate_indicators(self.candles(1))["consensus"]
        self.assertEqual(result["rule"], "at_least_4_of_5")
        self.assertGreaterEqual(result["bullish_votes"], 4)
        self.assertEqual(result["direction"], "BULLISH")
        self.assertTrue(result["candidate"])
        self.assertIsNone(result["probability"])

    def test_strong_downtrend_requires_four_bearish_votes(self):
        result = calculate_indicators(self.candles(-1))["consensus"]
        self.assertGreaterEqual(result["bearish_votes"], 4)
        self.assertEqual(result["direction"], "BEARISH")
        self.assertTrue(result["candidate"])
        self.assertIsNone(result["probability"])

    def test_flat_market_does_not_create_candidate(self):
        result = calculate_indicators(self.candles(0))["consensus"]
        self.assertFalse(result["candidate"])
        self.assertIsNone(result["direction"])
        self.assertIsNone(result["probability"])


if __name__ == "__main__":
    unittest.main()
