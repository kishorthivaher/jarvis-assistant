import json
import unittest

from trading.paper.store import PaperTradingStore


class FakeCursor:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class FakeDB:
    def __init__(self):
        self.settings = {}
        self.trades = {}
        self.statements = []

    def execute(self, sql, params=None):
        params = params or []
        self.statements.append(sql)
        if "INSERT INTO jarvis_paper_owner_locks" in sql:
            owner, token, expires, now = params
            current = getattr(self, "locks", {}).get(owner)
            if current and current["expires_at"] > now:
                return FakeCursor()
            if not hasattr(self, "locks"):
                self.locks = {}
            self.locks[owner] = {"lock_token": token, "expires_at": expires}
            return FakeCursor({"owner_id": owner})
        if "DELETE FROM jarvis_paper_owner_locks" in sql:
            owner, token = params
            current = getattr(self, "locks", {}).get(owner)
            if current and current["lock_token"] == token:
                del self.locks[owner]
            return FakeCursor()
        if "INSERT INTO jarvis_paper_settings" in sql:
            owner, capital, reserve, trade_limit, daily_limit, updated = params
            self.settings[owner] = dict(
                starting_capital=capital, reserve_amount=reserve,
                max_trade_loss_amount=trade_limit,
                daily_loss_limit_amount=daily_limit, updated_at=updated,
            )
            return FakeCursor()
        if "FROM jarvis_paper_settings" in sql:
            return FakeCursor(self.settings.get(params[0]))
        if "INSERT INTO jarvis_paper_trades" in sql:
            trade_id, owner, symbol, payload, created, updated = params
            if trade_id in self.trades:
                raise ValueError("duplicate trade")
            self.trades[trade_id] = dict(
                trade_id=trade_id, owner_id=owner, status="OPEN",
                symbol=symbol, payload=payload, created_at=created,
                updated_at=updated,
            )
            return FakeCursor()
        if "UPDATE jarvis_paper_trades" in sql:
            payload, updated, owner, trade_id = params
            row = self.trades.get(trade_id)
            if row and row["owner_id"] == owner and row["status"] == "OPEN":
                row.update(status="CLOSED", payload=payload, updated_at=updated)
                return FakeCursor({"trade_id": trade_id})
            return FakeCursor()
        if "FROM jarvis_paper_trades" in sql:
            owner = params[0]
            status = params[1] if "AND status" in sql else None
            limit, offset = params[-2], params[-1]
            rows = [
                row.copy() for row in self.trades.values()
                if row["owner_id"] == owner and (status is None or row["status"] == status)
            ]
            rows.sort(key=lambda row: (row["created_at"], row["trade_id"]), reverse=True)
            return FakeCursor(rows=rows[offset:offset + limit])
        return FakeCursor()


class PaperStoreTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.store = PaperTradingStore(self.db, clock=lambda: 1234)
        self.store.initialize()

    def test_saves_owner_entered_settings(self):
        saved = self.store.save_settings(
            "owner-a", starting_capital="75000", reserve_amount="12500",
            max_trade_loss_amount="900", daily_loss_limit_amount="2400",
        )
        self.assertEqual(saved["starting_capital"], "75000")
        self.assertEqual(saved["reserve_amount"], "12500")
        self.assertEqual(self.store.get_settings("owner-a")["daily_loss_limit_amount"], "2400")

    def test_rejects_invalid_reserve_and_loss_amounts(self):
        with self.assertRaises(ValueError):
            self.store.save_settings(
                "owner-a", starting_capital="1000", reserve_amount="1001",
                max_trade_loss_amount="100", daily_loss_limit_amount="200",
            )
        with self.assertRaises(ValueError):
            self.store.save_settings(
                "owner-a", starting_capital="1000", reserve_amount="100",
                max_trade_loss_amount="0", daily_loss_limit_amount="200",
            )

    def test_owner_scoped_trade_persistence(self):
        self.store.insert_trade(
            "owner-a", trade_id="paper_trade_0001", symbol="NIFTYCE",
            payload={"entry": "100", "quantity": 25},
        )
        self.assertEqual(len(self.store.list_trades("owner-a")), 1)
        self.assertEqual(self.store.list_trades("owner-b"), [])

    def test_trade_history_paginates_with_stable_order(self):
        for index in range(7):
            trade_id = f"paper_page_{index:04d}"
            self.store.insert_trade(
                "owner-a", trade_id=trade_id, symbol="NIFTYCE",
                payload={"entry": str(index)},
            )
        first = self.store.list_trades("owner-a", limit=3, offset=0)
        second = self.store.list_trades("owner-a", limit=3, offset=3)
        third = self.store.list_trades("owner-a", limit=3, offset=6)
        self.assertEqual(len(first), 3)
        self.assertEqual(len(second), 3)
        self.assertEqual(len(third), 1)
        self.assertEqual(
            len({row["trade_id"] for row in first + second + third}), 7
        )

    def test_trade_close_is_owner_scoped_and_only_once(self):
        self.store.insert_trade(
            "owner-a", trade_id="paper_trade_0002", symbol="NIFTYPE",
            payload={"entry": "100"},
        )
        self.assertFalse(self.store.update_trade(
            "owner-b", trade_id="paper_trade_0002", payload={"exit": "110"},
        ))
        self.assertTrue(self.store.update_trade(
            "owner-a", trade_id="paper_trade_0002", payload={"exit": "110"},
        ))
        self.assertFalse(self.store.update_trade(
            "owner-a", trade_id="paper_trade_0002", payload={"exit": "120"},
        ))

    def test_owner_lock_blocks_concurrent_mutation_and_releases(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "token-a"))
        self.assertFalse(self.store.acquire_owner_lock("owner-a", "token-b"))
        self.store.release_owner_lock("owner-a", "token-a")
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "token-b"))

    def test_expired_owner_lock_can_be_taken_over(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "expired-token"))
        self.db.locks["owner-a"]["expires_at"] = 1200
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "new-token"))
        self.assertEqual(self.db.locks["owner-a"]["lock_token"], "new-token")

    def test_stale_lock_owner_cannot_release_replacement_lock(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "first-token"))
        self.db.locks["owner-a"]["expires_at"] = 1200
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "second-token"))
        self.store.release_owner_lock("owner-a", "first-token")
        self.assertEqual(self.db.locks["owner-a"]["lock_token"], "second-token")

    def test_owner_locks_are_isolated(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "token-a"))
        self.assertTrue(self.store.acquire_owner_lock("owner-b", "token-b"))
        self.assertFalse(self.store.acquire_owner_lock("owner-a", "token-a2"))
        self.assertFalse(self.store.acquire_owner_lock("owner-b", "token-b2"))

    def test_rejects_invalid_lock_token(self):
        with self.assertRaises(ValueError):
            self.store.acquire_owner_lock("owner-a", "")
        with self.assertRaises(ValueError):
            self.store.acquire_owner_lock("owner-a", "x" * 121)

    def test_rejects_invalid_owner_lock_lease_duration(self):
        for lease_seconds in (True, False, 0, -1, 301, 1.5, "30", None):
            with self.subTest(lease_seconds=lease_seconds):
                with self.assertRaises(ValueError):
                    self.store.acquire_owner_lock(
                        "owner-a", "token-invalid", lease_seconds=lease_seconds,
                    )
        self.assertFalse(getattr(self.db, "locks", {}))

    def test_accepts_owner_lock_lease_duration_boundaries(self):
        self.assertTrue(self.store.acquire_owner_lock(
            "owner-a", "token-min", lease_seconds=1,
        ))
        self.store.release_owner_lock("owner-a", "token-min")
        self.assertTrue(self.store.acquire_owner_lock(
            "owner-a", "token-max", lease_seconds=300,
        ))
        self.assertEqual(self.db.locks["owner-a"]["expires_at"], 1534)

    def test_rejects_non_json_payload(self):
        with self.assertRaises(ValueError):
            self.store.insert_trade(
                "owner-a", trade_id="paper_trade_0003", symbol="NIFTYCE",
                payload={"bad": object()},
            )


if __name__ == "__main__":
    unittest.main()
