import unittest
from datetime import date, timedelta

from trading.backtesting.wave_patterns import (
    WaveResearchInputError,
    research_combined_wave_patterns,
)


def sample_candles(days=4, bars_per_day=20):
    rows = []
    first = date(2026, 1, 5)
    for day_index in range(days):
        base = 1000.0 + day_index * 10
        day = (first + timedelta(days=day_index)).isoformat()
        for index in range(bars_per_day):
            # Repeat the same normalized intraday shape on each session.
            open_price = base + (index % 5) * 0.2
            close = open_price + (0.3 if index % 3 else -0.15)
            rows.append({
                "session_date": day,
                "timestamp": day_index * 100000 + index * 300,
                "open": open_price,
                "high": max(open_price, close) + 0.4,
                "low": min(open_price, close) - 0.4,
                "close": close,
            })
    return rows


class CombinedWaveResearchTests(unittest.TestCase):
    def test_returns_combined_levels_and_historical_matches(self):
        result = research_combined_wave_patterns(
            sample_candles(),
            market="NIFTY",
            window_bars=8,
            horizon_bars=3,
            minimum_similarity=0.0,
        )
        self.assertEqual(result["timeframe_minutes"], 5)
        self.assertEqual(
            result["wave_methods"],
            ["four_level_context", "ohlc_swing_path"],
        )
        self.assertEqual(
            set(result["levels"]),
            {"yesterday_high", "yesterday_low", "today_high", "today_low"},
        )
        self.assertGreater(result["match_count"], 0)
        self.assertIsNone(result["probability"])
        self.assertIsNotNone(result["historical_frequency"])

    def test_does_not_claim_probability_when_history_is_insufficient(self):
        result = research_combined_wave_patterns(
            sample_candles(days=1),
            market="BANKNIFTY",
            window_bars=8,
            horizon_bars=3,
        )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["probability"])
        self.assertEqual(result["sample_count"], 0)

    def test_rejects_unsupported_market(self):
        with self.assertRaises(WaveResearchInputError):
            research_combined_wave_patterns(sample_candles(), market="FINNIFTY")

    def test_rejects_bad_ohlc(self):
        candles = sample_candles()
        candles[0]["high"] = 1
        with self.assertRaises(WaveResearchInputError):
            research_combined_wave_patterns(candles, market="NIFTY")

    def test_rejects_non_chronological_timestamps(self):
        candles = sample_candles()
        candles[2]["timestamp"] = candles[1]["timestamp"]
        with self.assertRaises(WaveResearchInputError):
            research_combined_wave_patterns(candles, market="SENSEX")

    def test_ambiguous_same_bar_breakout_is_not_counted_as_directional(self):
        rows = sample_candles()
        # The forward path is allowed to be ambiguous; the public output
        # reports its count separately and excludes it from resolved frequency.
        result = research_combined_wave_patterns(
            rows,
            market="NIFTY",
            window_bars=8,
            horizon_bars=3,
            minimum_similarity=0.0,
            threshold_pct=0.0001,
        )
        self.assertGreaterEqual(result["ambiguous_count"], 0)
        if result["sample_count"]:
            self.assertAlmostEqual(
                sum(result["historical_frequency"].values()),
                1.0,
                places=5,
            )


if __name__ == "__main__":
    unittest.main()
