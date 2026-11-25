"""Turso persistence primitives for owner-scoped paper trading.

Only paper positions and user-entered risk settings are stored. This module
contains no broker order submission or live-trading functionality.
"""
import json
import re
import time


HISTORY_RETENTION_SECONDS = 15 * 24 * 60 * 60


class PaperStoreError(RuntimeError):
    pass


class PaperTradingStore:
    def __init__(self, db, *, clock=None):
        self.db = db
        self.clock = clock or (lambda: int(time.time()))

    def initialize(self):
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_paper_settings (
                owner_id TEXT PRIMARY KEY,
                starting_capital TEXT NOT NULL,
                reserve_amount TEXT NOT NULL,
                max_trade_loss_amount TEXT NOT NULL,
                daily_loss_limit_amount TEXT NOT NULL,
                updated_at INTEGER NOT NULL
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_paper_trades (
                trade_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('OPEN', 'CLOSED')),
                symbol TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
        """)
        self.db.execute("""
            CREATE INDEX IF NOT EXISTS idx_jarvis_paper_owner_status
            ON jarvis_paper_trades(owner_id, status, created_at)
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_trade_recommendations (
                recommendation_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('PENDING', 'APPLYING', 'APPLIED', 'CANCELLED', 'NOT_TAKEN')
                ),
                underlying TEXT NOT NULL,
                option_symbol TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
        """)
        self.db.execute("""
            CREATE INDEX IF NOT EXISTS idx_jarvis_recommendations_owner_created
            ON jarvis_trade_recommendations(owner_id, created_at DESC)
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS jarvis_paper_owner_locks (
                owner_id TEXT PRIMARY KEY,
                lock_token TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            )
        """)

    def acquire_owner_lock(self, owner_id, lock_token, *, lease_seconds=30):
        owner = self._owner(owner_id)
        if not isinstance(lock_token, str) or not lock_token or len(lock_token) > 120:
            raise ValueError("Invalid paper lock token.")
        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or not 1 <= lease_seconds <= 300
        ):
            raise ValueError("lease_seconds must be an integer between 1 and 300.")
        now = int(self.clock())
        row = self.db.execute(
            """INSERT INTO jarvis_paper_owner_locks (owner_id, lock_token, expires_at)
               VALUES (?, ?, ?)
               ON CONFLICT(owner_id) DO UPDATE SET
                   lock_token = excluded.lock_token,
                   expires_at = excluded.expires_at
               WHERE jarvis_paper_owner_locks.expires_at <= ?
               RETURNING owner_id""",
            [owner, lock_token, now + lease_seconds, now],
        ).fetchone()
        return bool(row and row.get("owner_id") == owner)

    def renew_owner_lock(self, owner_id, lock_token, *, lease_seconds=30):
        """Extend a live lock without allowing an expired token to revive it."""
        owner = self._owner(owner_id)
        if not isinstance(lock_token, str) or not lock_token or len(lock_token) > 120:
            raise ValueError("Invalid paper lock token.")
        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or not 1 <= lease_seconds <= 300
        ):
            raise ValueError("lease_seconds must be an integer between 1 and 300.")
        now = int(self.clock())
        row = self.db.execute(
            """UPDATE jarvis_paper_owner_locks
               SET expires_at = ?
               WHERE owner_id = ? AND lock_token = ? AND expires_at > ?
               RETURNING owner_id""",
            [now + lease_seconds, owner, lock_token, now],
        ).fetchone()
        return bool(row and row.get("owner_id") == owner)

    def release_owner_lock(self, owner_id, lock_token):
        owner = self._owner(owner_id)
        self.db.execute(
            """DELETE FROM jarvis_paper_owner_locks
               WHERE owner_id = ? AND lock_token = ?""",
            [owner, lock_token],
        )

    @staticmethod
    def _owner(owner_id):
        if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 200:
            raise ValueError("Invalid owner scope.")
        return owner_id

    @staticmethod
    def _json(payload):
        try:
            return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Paper trade data must be valid JSON values.") from exc

    def get_settings(self, owner_id):
        owner = self._owner(owner_id)
        row = self.db.execute(
            """SELECT starting_capital, reserve_amount, max_trade_loss_amount,
                      daily_loss_limit_amount, updated_at
               FROM jarvis_paper_settings WHERE owner_id = ?""",
            [owner],
        ).fetchone()
        if not row:
            return None
        return {
            "starting_capital": row["starting_capital"],
            "reserve_amount": row["reserve_amount"],
            "max_trade_loss_amount": row["max_trade_loss_amount"],
            "daily_loss_limit_amount": row["daily_loss_limit_amount"],
            "updated_at": int(row["updated_at"]),
        }

    def save_settings(
        self, owner_id, *, starting_capital, reserve_amount,
        max_trade_loss_amount, daily_loss_limit_amount,
    ):
        owner = self._owner(owner_id)
        values = [
            starting_capital, reserve_amount,
            max_trade_loss_amount, daily_loss_limit_amount,
        ]
        # Decimal validation and range checks are enforced by the risk engine.
        from decimal import Decimal, InvalidOperation
        parsed = []
        for name, value in zip(
            ("starting_capital", "reserve_amount", "max_trade_loss_amount", "daily_loss_limit_amount"),
            values,
        ):
            raw = str(value)
            if len(raw) > 64:
                raise ValueError(f"{name} exceeds the supported numeric range.")
            try:
                number = Decimal(raw)
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ValueError(f"{name} must be a valid amount.") from exc
            if not number.is_finite() or number < 0:
                raise ValueError(f"{name} must be a finite non-negative amount.")
            if number:
                parts = number.as_tuple()
                digits = list(parts.digits)
                exponent = parts.exponent
                while digits and digits[-1] == 0:
                    digits.pop()
                    exponent += 1
                adjusted = len(digits) + exponent - 1
                if len(digits) > 18 or exponent < -8 or adjusted > 18:
                    raise ValueError(f"{name} exceeds the supported numeric range.")
            parsed.append(format(number, "f"))
        if Decimal(parsed[0]) <= 0 or Decimal(parsed[1]) > Decimal(parsed[0]):
            raise ValueError("Reserve must be between zero and starting capital.")
        if Decimal(parsed[2]) <= 0 or Decimal(parsed[3]) <= 0:
            raise ValueError("Trade and daily loss limits must be positive.")
        now = int(self.clock())
        self.db.execute(
            """INSERT INTO jarvis_paper_settings (
                   owner_id, starting_capital, reserve_amount,
                   max_trade_loss_amount, daily_loss_limit_amount, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(owner_id) DO UPDATE SET
                   starting_capital = excluded.starting_capital,
                   reserve_amount = excluded.reserve_amount,
                   max_trade_loss_amount = excluded.max_trade_loss_amount,
                   daily_loss_limit_amount = excluded.daily_loss_limit_amount,
                   updated_at = excluded.updated_at""",
            [owner, *parsed, now],
        )
        return self.get_settings(owner)


    def create_recommendation(self, owner_id, *, recommendation_id, underlying,
                              option_symbol, payload):
        """Persist a pending recommendation separately from executed paper positions."""
        owner = self._owner(owner_id)
        if not isinstance(recommendation_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{8,80}", recommendation_id
        ):
            raise ValueError("Invalid recommendation ID.")
        market = str(underlying or "").strip().upper()
        if market not in {"NIFTY", "BANKNIFTY", "SENSEX"}:
            raise ValueError("Invalid recommendation underlying.")
        if not isinstance(option_symbol, str) or not option_symbol.strip() or len(option_symbol) > 120:
            raise ValueError("Invalid recommendation option symbol.")
        if not isinstance(payload, dict):
            raise ValueError("Recommendation payload must be an object.")
        now = int(self.clock())
        self.db.execute(
            """INSERT INTO jarvis_trade_recommendations (
                   recommendation_id, owner_id, status, underlying, option_symbol,
                   payload, created_at, updated_at
               ) VALUES (?, ?, 'PENDING', ?, ?, ?, ?, ?)""",
            [recommendation_id, owner, market, option_symbol.strip(),
             self._json(payload), now, now],
        )
        return {
            "recommendation_id": recommendation_id, "status": "PENDING",
            "underlying": market, "option_symbol": option_symbol.strip(),
            "recommendation": payload, "created_at": now, "updated_at": now,
        }

    def cleanup_recommendation_history(self, owner_id):
        """Delete only terminal recommendations whose outcome history is older than 15 days.

        Pending recommendations and recommendations linked to open paper positions
        are never removed. Closed paper-trade rows remain as the accounting source
        of truth for rebuilding lifetime ledger balances.
        """
        owner = self._owner(owner_id)
        cutoff = int(self.clock()) - HISTORY_RETENTION_SECONDS
        self.db.execute(
            """DELETE FROM jarvis_trade_recommendations
               WHERE owner_id = ? AND (
                   (status IN ('CANCELLED', 'NOT_TAKEN') AND updated_at < ?)
                   OR (
                       status = 'APPLIED' AND EXISTS (
                           SELECT 1 FROM jarvis_paper_trades AS trade
                           WHERE trade.owner_id = jarvis_trade_recommendations.owner_id
                             AND trade.trade_id = json_extract(
                                 jarvis_trade_recommendations.payload, '$.paper_trade_id'
                             )
                             AND trade.status = 'CLOSED'
                             AND trade.updated_at < ?
                       )
                   )
               )""",
            [owner, cutoff, cutoff],
        )

    def list_recommendations(self, owner_id, *, limit=100, offset=0):
        owner = self._owner(owner_id)
        self.cleanup_recommendation_history(owner)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500.")
        if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 10000000:
            raise ValueError("offset must be between 0 and 10000000.")
        rows = self.db.execute(
            """SELECT recommendation_id, status, underlying, option_symbol,
                      payload, created_at, updated_at
               FROM jarvis_trade_recommendations WHERE owner_id = ?
               ORDER BY created_at DESC, recommendation_id DESC LIMIT ? OFFSET ?""",
            [owner, limit, offset],
        ).fetchall()
        results = []
        for row in rows or []:
            try:
                payload = json.loads(row["payload"])
            except (TypeError, ValueError) as exc:
                raise PaperStoreError("Stored recommendation data is invalid.") from exc
            if not isinstance(payload, dict):
                raise PaperStoreError("Stored recommendation data is invalid.")
            results.append({
                "recommendation_id": row["recommendation_id"],
                "status": row["status"], "underlying": row["underlying"],
                "option_symbol": row["option_symbol"], "recommendation": payload,
                "created_at": int(row["created_at"]), "updated_at": int(row["updated_at"]),
            })
        return results


    def get_recommendation(self, owner_id, recommendation_id):
        owner = self._owner(owner_id)
        row = self.db.execute(
            """SELECT recommendation_id, status, underlying, option_symbol,
                      payload, created_at, updated_at
               FROM jarvis_trade_recommendations
               WHERE owner_id = ? AND recommendation_id = ?""",
            [owner, recommendation_id],
        ).fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError) as exc:
            raise PaperStoreError("Stored recommendation data is invalid.") from exc
        if not isinstance(payload, dict):
            raise PaperStoreError("Stored recommendation data is invalid.")
        return {
            "recommendation_id": row["recommendation_id"], "status": row["status"],
            "underlying": row["underlying"], "option_symbol": row["option_symbol"],
            "recommendation": payload, "created_at": int(row["created_at"]),
            "updated_at": int(row["updated_at"]),
        }

    def transition_recommendation(self, owner_id, *, recommendation_id,
                                  expected_status, new_status, payload=None):
        """Compare-and-set a recommendation state; terminal states cannot be changed."""
        owner = self._owner(owner_id)
        allowed = {"PENDING", "APPLYING", "APPLIED", "CANCELLED", "NOT_TAKEN"}
        if expected_status not in allowed or new_status not in allowed:
            raise ValueError("Invalid recommendation status.")
        valid_transition = (
            (expected_status == "PENDING" and new_status in {"PENDING", "APPLYING", "CANCELLED", "NOT_TAKEN"})
            or (expected_status == "APPLYING" and new_status in {"PENDING", "APPLIED"})
        )
        if not valid_transition:
            raise ValueError("Invalid recommendation status transition.")
        if not isinstance(recommendation_id, str) or not recommendation_id:
            raise ValueError("Invalid recommendation ID.")
        now = int(self.clock())
        if payload is None:
            row = self.db.execute(
                """UPDATE jarvis_trade_recommendations SET status = ?, updated_at = ?
                   WHERE owner_id = ? AND recommendation_id = ? AND status = ?
                   RETURNING recommendation_id""",
                [new_status, now, owner, recommendation_id, expected_status],
            ).fetchone()
        else:
            if not isinstance(payload, dict):
                raise ValueError("Recommendation payload must be an object.")
            row = self.db.execute(
                """UPDATE jarvis_trade_recommendations
                   SET status = ?, payload = ?, updated_at = ?
                   WHERE owner_id = ? AND recommendation_id = ? AND status = ?
                   RETURNING recommendation_id""",
                [new_status, self._json(payload), now, owner, recommendation_id, expected_status],
            ).fetchone()
        if not row:
            raise PaperStoreError("RECOMMENDATION_NOT_FOUND_OR_STATE_CONFLICT")
        return {"recommendation_id": recommendation_id, "status": new_status,
                "updated_at": now}

    def list_trades(self, owner_id, *, status=None, limit=200, offset=0, history_only=False):
        owner = self._owner(owner_id)
        if status not in (None, "OPEN", "CLOSED"):
            raise ValueError("Invalid paper trade status.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500.")
        if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 10000000:
            raise ValueError("offset must be between 0 and 10000000.")
        if not isinstance(history_only, bool):
            raise ValueError("history_only must be a boolean.")
        cutoff = int(self.clock()) - HISTORY_RETENTION_SECONDS
        if history_only and status == "OPEN":
            history_clause = " AND status = 'OPEN'"
            params = [owner, limit, offset]
        elif history_only and status == "CLOSED":
            history_clause = " AND status = 'CLOSED' AND updated_at >= ?"
            params = [owner, cutoff, limit, offset]
        elif history_only:
            history_clause = " AND (status = 'OPEN' OR (status = 'CLOSED' AND updated_at >= ?))"
            params = [owner, cutoff, limit, offset]
        elif status:
            history_clause = " AND status = ?"
            params = [owner, status, limit, offset]
        else:
            history_clause = ""
            params = [owner, limit, offset]
        rows = self.db.execute(
            """SELECT trade_id, status, symbol, payload, created_at, updated_at
               FROM jarvis_paper_trades
               WHERE owner_id = ?""" + history_clause +
            " ORDER BY created_at DESC, trade_id DESC LIMIT ? OFFSET ?",
            params,
        ).fetchall()
        result = []
        for row in rows or []:
            try:
                payload = json.loads(row["payload"])
            except (TypeError, ValueError) as exc:
                raise PaperStoreError("Stored paper trade data is invalid.") from exc
            if not isinstance(payload, dict):
                raise PaperStoreError("Stored paper trade data is invalid.")
            result.append({
                "trade_id": row["trade_id"],
                "status": row["status"],
                "symbol": row["symbol"],
                "trade": payload,
                "created_at": int(row["created_at"]),
                "updated_at": int(row["updated_at"]),
            })
        return result

    def insert_trade(self, owner_id, *, trade_id, symbol, payload, lock_token):
        owner = self._owner(owner_id)
        if not isinstance(lock_token, str) or not lock_token or len(lock_token) > 120:
            raise ValueError("Invalid paper lock token.")
        if not isinstance(trade_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", trade_id):
            raise ValueError("Invalid paper trade ID.")
        if not isinstance(symbol, str) or not symbol.strip() or len(symbol) > 120:
            raise ValueError("Invalid paper trade symbol.")
        if not isinstance(payload, dict):
            raise ValueError("Paper trade payload must be an object.")
        now = int(self.clock())
        row = self.db.execute(
            """INSERT INTO jarvis_paper_trades (
                   trade_id, owner_id, status, symbol, payload, created_at, updated_at
               )
               SELECT ?, ?, 'OPEN', ?, ?, ?, ?
               WHERE EXISTS (
                   SELECT 1 FROM jarvis_paper_owner_locks
                   WHERE owner_id = ? AND lock_token = ? AND expires_at > ?
               )
               RETURNING trade_id""",
            [trade_id, owner, symbol.strip(), self._json(payload), now, now,
             owner, lock_token, now],
        ).fetchone()
        if not row:
            raise PaperStoreError("PAPER_LEDGER_LOCK_LOST")
        return True

    def update_trade(self, owner_id, *, trade_id, payload, lock_token):
        owner = self._owner(owner_id)
        if not isinstance(lock_token, str) or not lock_token or len(lock_token) > 120:
            raise ValueError("Invalid paper lock token.")
        if not isinstance(trade_id, str) or not trade_id:
            raise ValueError("Invalid paper trade ID.")
        if not isinstance(payload, dict):
            raise ValueError("Paper trade payload must be an object.")
        now = int(self.clock())
        row = self.db.execute(
            """UPDATE jarvis_paper_trades
               SET status = 'CLOSED', payload = ?, updated_at = ?
               WHERE owner_id = ? AND trade_id = ? AND status = 'OPEN'
                 AND EXISTS (
                     SELECT 1 FROM jarvis_paper_owner_locks
                     WHERE owner_id = ? AND lock_token = ? AND expires_at > ?
                 )
               RETURNING trade_id""",
            [self._json(payload), now, owner, trade_id, owner, lock_token, now],
        ).fetchone()
        if not row:
            raise PaperStoreError("PAPER_LEDGER_LOCK_LOST_OR_TRADE_UNAVAILABLE")
        return row.get("trade_id") == trade_id
