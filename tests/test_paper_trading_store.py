"""SQLite contract tests for the owner-scoped paper trading store.

Run: python -m unittest discover -s tests -p test_paper_trading_store.py
SQLite is used only as a local test double for the Turso SQL contract.
"""
import sqlite3
import unittest

from trading.paper.store import PaperTradingStore


class DictCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]


class SQLiteTestDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row

    def execute(self, sql, args=None):
        return DictCursor(self.connection.execute(sql, args or []))


class PaperTradingStoreTests(unittest.TestCase):
    def setUp(self):
        self.now = 1795435200
        self.db = SQLiteTestDatabase()
        self.store = PaperTradingStore(self.db, clock=lambda: self.now)
        self.store.initialize()
        self.store.save_settings(
            "owner-a", starting_capital="10000", reserve_amount="1000",
            max_trade_loss_amount="500", daily_loss_limit_amount="700",
        )

    def test_settings_are_scoped_to_owner(self):
        self.store.save_settings(
            "owner-b", starting_capital="5000", reserve_amount="500",
            max_trade_loss_amount="250", daily_loss_limit_amount="300",
        )
        self.assertEqual(self.store.get_settings("owner-a")["starting_capital"], "10000")
        self.assertEqual(self.store.get_settings("owner-b")["starting_capital"], "5000")
        self.assertIsNone(self.store.get_settings("owner-c"))

    def test_trade_history_and_status_filter_are_owner_scoped(self):
        self.store.insert_trade(
            "owner-a", trade_id="paper_trade_0001", symbol="NIFTY",
            payload={"open_args": {"symbol": "NIFTY"}},
        )
        self.store.insert_trade(
            "owner-b", trade_id="paper_trade_0002", symbol="BANKNIFTY",
            payload={"open_args": {"symbol": "BANKNIFTY"}},
        )
        self.assertEqual([r["trade_id"] for r in self.store.list_trades("owner-a")], ["paper_trade_0001"])
        self.assertEqual(self.store.list_trades("owner-a", status="CLOSED"), [])

    def test_trade_can_only_be_closed_once_by_its_owner(self):
        self.store.insert_trade(
            "owner-a", trade_id="paper_trade_0001", symbol="NIFTY",
            payload={"open_args": {"symbol": "NIFTY"}},
        )
        payload = {"open_args": {"symbol": "NIFTY"}, "close_args": {"exit_price": "120"}}
        self.assertFalse(self.store.update_trade("owner-b", trade_id="paper_trade_0001", payload=payload))
        self.assertTrue(self.store.update_trade("owner-a", trade_id="paper_trade_0001", payload=payload))
        self.assertFalse(self.store.update_trade("owner-a", trade_id="paper_trade_0001", payload=payload))
        self.assertEqual(self.store.list_trades("owner-a", status="CLOSED")[0]["trade"]["close_args"]["exit_price"], "120")

    def test_owner_lock_is_exclusive_and_token_bound(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "token-a"))
        self.assertFalse(self.store.acquire_owner_lock("owner-a", "token-b"))
        self.assertTrue(self.store.acquire_owner_lock("owner-b", "token-c"))
        self.store.release_owner_lock("owner-a", "wrong-token")
        self.assertFalse(self.store.acquire_owner_lock("owner-a", "token-d"))
        self.store.release_owner_lock("owner-a", "token-a")
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "token-d"))

    def test_live_owner_lock_can_be_renewed_only_by_its_token(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "token-a", lease_seconds=5))
        self.now += 4
        self.assertFalse(self.store.renew_owner_lock("owner-a", "wrong-token", lease_seconds=30))
        self.assertTrue(self.store.renew_owner_lock("owner-a", "token-a", lease_seconds=30))
        self.now += 2
        self.assertFalse(self.store.acquire_owner_lock("owner-a", "token-b"))

    def test_expired_owner_lock_cannot_be_revived_by_renewal(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "first", lease_seconds=5))
        self.now += 6
        self.assertFalse(self.store.renew_owner_lock("owner-a", "first", lease_seconds=30))
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "second", lease_seconds=5))
        self.store.release_owner_lock("owner-a", "first")
        self.assertFalse(self.store.acquire_owner_lock("owner-a", "third"))

    def test_invalid_lock_renewal_lease_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "lease_seconds"):
            self.store.renew_owner_lock("owner-a", "token-a", lease_seconds=0)

    def test_invalid_settings_and_payload_values_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "finite non-negative"):
            self.store.save_settings(
                "owner-a", starting_capital="NaN", reserve_amount="0",
                max_trade_loss_amount="100", daily_loss_limit_amount="100",
            )
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            self.store.save_settings(
                "owner-a", starting_capital="1e999999999", reserve_amount="0",
                max_trade_loss_amount="100", daily_loss_limit_amount="100",
            )
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            self.store.save_settings(
                "owner-a", starting_capital="1234567890123456789", reserve_amount="0",
                max_trade_loss_amount="100", daily_loss_limit_amount="100",
            )
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            self.store.save_settings(
                "owner-a", starting_capital="1000", reserve_amount="0",
                max_trade_loss_amount="0.000000001", daily_loss_limit_amount="100",
            )
        with self.assertRaisesRegex(ValueError, "valid JSON"):
            self.store.insert_trade(
                "owner-a", trade_id="paper_trade_0002", symbol="NIFTY",
                payload={"invalid": float("nan")},
            )

    def test_invalid_owner_status_and_pagination_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid owner scope"):
            self.store.get_settings("")
        with self.assertRaisesRegex(ValueError, "Invalid paper trade status"):
            self.store.list_trades("owner-a", status="PENDING")
        with self.assertRaisesRegex(ValueError, "limit must be"):
            self.store.list_trades("owner-a", limit=0)


if __name__ == "__main__":
    unittest.main()
