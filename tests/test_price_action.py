import unittest

from trading.price_action import evaluate_long_premium_breakout


def make_candles(count=21, now=100000):
    rows = []
    start = now - (count + 1) * 300
    for index in range(count - 1):
        rows.append({
            "timestamp": start + index * 300,
            "open": 99.8, "high": 100.2, "low": 99.5,
            "close": 100.0, "volume": 1000,
        })
    rows.append({
        "timestamp": start + (count - 1) * 300,
        "open": 100.1, "high": 101.5, "low": 100.0,
        "close": 101.3, "volume": 1500,
    })
    return rows


class LongPremiumBreakoutTests(unittest.TestCase):
    def test_confirms_fresh_high_volume_breakout_but_never_approves_trade(self):
        now = 100000
        result = evaluate_long_premium_breakout(make_candles(now=now), now_epoch=now)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["decision"], "PRICE_ACTION_CONFIRMED")
        self.assertFalse(result["approval_granted"])
        self.assertEqual(result["evidence"]["stop_reference_price"], 100.0)
        self.assertFalse(result["live_orders_enabled"])

    def test_no_breakout_is_no_trade(self):
        rows = make_candles()
        rows[-1]["close"] = 100.1
        result = evaluate_long_premium_breakout(rows, now_epoch=100000)
        self.assertFalse(result["confirmed"])
        self.assertIn("PRIOR_SWING_HIGH_NOT_BROKEN", result["blockers"])

    def test_weak_volume_is_no_trade(self):
        rows = make_candles()
        rows[-1]["volume"] = 1000
        result = evaluate_long_premium_breakout(rows, now_epoch=100000)
        self.assertIn("BREAKOUT_VOLUME_CONFIRMATION_FAILED", result["blockers"])

    def test_incomplete_or_stale_latest_candle_is_no_trade(self):
        rows = make_candles()
        self.assertIn(
            "LATEST_CANDLE_NOT_COMPLETED",
            evaluate_long_premium_breakout(rows, now_epoch=rows[-1]["timestamp"] + 200)["blockers"],
        )
        self.assertIn(
            "OPTION_PREMIUM_DATA_STALE",
            evaluate_long_premium_breakout(rows, now_epoch=rows[-1]["timestamp"] + 300 + 601)["blockers"],
        )

    def test_missing_timestamp_or_bad_candle_fails_closed(self):
        rows = make_candles()
        del rows[-1]["timestamp"]
        self.assertFalse(evaluate_long_premium_breakout(rows, now_epoch=100000)["confirmed"])
        rows = make_candles()
        rows[-1]["high"] = 90
        self.assertIn(
            "CANDLE_HIGH_INCONSISTENT",
            evaluate_long_premium_breakout(rows, now_epoch=100000)["blockers"],
        )

    def test_insufficient_history_and_invalid_parameters_fail_closed(self):
        self.assertIn(
            "INSUFFICIENT_OPTION_PREMIUM_HISTORY",
            evaluate_long_premium_breakout(make_candles(10), now_epoch=100000)["blockers"],
        )
        self.assertIn(
            "LOOKBACK_INVALID",
            evaluate_long_premium_breakout(make_candles(), now_epoch=100000, lookback=True)["blockers"],
        )


if __name__ == "__main__":
    unittest.main()
