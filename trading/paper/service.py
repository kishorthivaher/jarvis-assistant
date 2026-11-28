"""Persistence-backed paper ledger orchestration.

Rehydrates the ledger from owner-scoped Turso rows on each request. It never
submits broker orders. Daily realized P&L is rebuilt from trades closed today;
positions opened on earlier days remain part of open exposure.
"""
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import secrets

from trading.paper.ledger import PaperTradingLedger

IST = ZoneInfo("Asia/Kolkata")


def _today_epoch_start(now):
    local = datetime.fromtimestamp(int(now), IST)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp())


def _json_value(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    return value


class PaperTradingService:
    def __init__(self, store, owner_id, *, clock=None):
        import time
        self.store = store
        self.owner_id = owner_id
        self.clock = clock or time.time

    def _ledger(self, *, lock_token=None):
        if lock_token and not self.store.renew_owner_lock(
            self.owner_id, lock_token, lease_seconds=30
        ):
            raise ValueError("PAPER_LEDGER_LOCK_LOST")
        settings = self.store.get_settings(self.owner_id)
        if not settings:
            raise ValueError("PAPER_SETTINGS_REQUIRED")
        ledger = PaperTradingLedger(
            starting_capital=settings["starting_capital"],
            reserve_amount=settings["reserve_amount"],
            max_trade_loss_amount=settings["max_trade_loss_amount"],
            daily_loss_limit_amount=settings["daily_loss_limit_amount"],
        )
        today_start = _today_epoch_start(self.clock())
        records = []
        offset = 0
        while True:
            if lock_token and not self.store.renew_owner_lock(
                self.owner_id, lock_token, lease_seconds=30
            ):
                raise ValueError("PAPER_LEDGER_LOCK_LOST")
            page = self.store.list_trades(
                self.owner_id, limit=500, offset=offset
            )
            records.extend(page)
            if len(page) < 500:
                break
            offset += len(page)
        records.sort(key=lambda item: (int(item["created_at"]), item["trade_id"]))
        for index, record in enumerate(records):
            if lock_token and index % 500 == 0 and not self.store.renew_owner_lock(
                self.owner_id, lock_token, lease_seconds=30
            ):
                raise ValueError("PAPER_LEDGER_LOCK_LOST")
            payload = record["trade"]
            open_args = payload.get("open_args")
            if not isinstance(open_args, dict):
                raise RuntimeError("Stored paper trade is missing entry data.")
            ledger.open_position(**open_args, enforce_limits=False)
            if record["status"] == "CLOSED":
                close_args = payload.get("close_args")
                if not isinstance(close_args, dict):
                    raise RuntimeError("Stored paper trade is missing exit data.")
                ledger.close_position(
                    **close_args,
                    counts_toward_daily_limit=int(record["updated_at"]) >= today_start,
                )
        return ledger, settings

    def snapshot(self, *, lock_token=None):
        owns_lock = lock_token is None
        if owns_lock:
            lock_token = self._acquire_mutation_lock()
        try:
            ledger, settings = self._ledger(lock_token=lock_token)
            if not self.store.renew_owner_lock(
                self.owner_id, lock_token, lease_seconds=30
            ):
                raise ValueError("PAPER_LEDGER_LOCK_LOST")
            cutoff = int(self.clock()) - (15 * 24 * 60 * 60)
            trades = [
                item for item in self.store.list_trades(self.owner_id, limit=200)
                if item.get("status") != "CLOSED" or int(item.get("updated_at", 0)) >= cutoff
            ]
            return {
                "success": True,
                "mode": "PAPER",
                "live_orders_enabled": False,
                "settings": settings,
                "ledger": _json_value(ledger.snapshot()),
                "trades": trades,
            }
        finally:
            if owns_lock:
                self.store.release_owner_lock(self.owner_id, lock_token)

    def _acquire_mutation_lock(self):
        token = secrets.token_urlsafe(24)
        if not self.store.acquire_owner_lock(self.owner_id, token, lease_seconds=30):
            raise ValueError("PAPER_LEDGER_BUSY_TRY_AGAIN")
        return token


    def preview_trade(self, **open_args):
        """Run the exact ledger risk checks without persisting a paper position."""
        lock_token = None
        try:
            lock_token = self._acquire_mutation_lock()
            ledger, settings = self._ledger(lock_token=lock_token)
            available_before = ledger.available_capital
            exposure_before = ledger.open_risk_exposure
            preview_id = "preview_" + secrets.token_urlsafe(12)
            snapshot = ledger.open_position(
                trade_id=preview_id, **open_args
            )
            snapshot = _json_value(snapshot)
            position = next(
                item for item in snapshot["positions"]
                if item.get("trade_id") == preview_id
            )
            return {
                "success": True,
                "approved": True,
                "decision": "RISK_CHECK_PASSED",
                "mode": "PAPER",
                "live_orders_enabled": False,
                "preview_only": True,
                "settings": settings,
                "risk": {
                    "entry_cost": position["entry_cost"],
                    "estimated_max_loss": position["estimated_max_loss"],
                    "available_capital_before": format(available_before, "f"),
                    "available_capital_after": snapshot["available_capital"],
                    "open_risk_exposure_before": format(exposure_before, "f"),
                    "open_risk_exposure_after": snapshot["open_risk_exposure"],
                    "reserve_protected": snapshot["reserve_protected"],
                },
                "ledger": snapshot,
            }
        except ValueError as exc:
            return {
                "success": False,
                "approved": False,
                "decision": "NO_TRADE",
                "blockers": [str(exc)],
                "error": "Paper risk validation did not pass.",
                "mode": "PAPER",
                "live_orders_enabled": False,
                "preview_only": True,
            }
        finally:
            if lock_token is not None:
                self.store.release_owner_lock(self.owner_id, lock_token)

    def open_trade(self, *, trade_id, **open_args):
        lock_token = self._acquire_mutation_lock()
        try:
            ledger, _ = self._ledger(lock_token=lock_token)
            ledger.open_position(trade_id=trade_id, **open_args)
            if not self.store.renew_owner_lock(
                self.owner_id, lock_token, lease_seconds=30
            ):
                raise ValueError("PAPER_LEDGER_LOCK_LOST")
            symbol = open_args.get("symbol")
            self.store.insert_trade(
                self.owner_id,
                trade_id=trade_id,
                symbol=symbol,
                payload={"open_args": _json_value({"trade_id": trade_id, **open_args})},
                lock_token=lock_token,
            )
            return self.snapshot(lock_token=lock_token)
        finally:
            self.store.release_owner_lock(self.owner_id, lock_token)

    def close_trade(
        self, *, trade_id, exit_price, exit_charges=None,
        exit_reason="MANUAL", market_price_observed_at=None,
    ):
        lock_token = self._acquire_mutation_lock()
        try:
            ledger, _ = self._ledger(lock_token=lock_token)
            ledger.close_position(
                trade_id=trade_id,
                exit_price=exit_price,
                exit_charges=exit_charges,
            )
            record = None
            offset = 0
            while True:
                if not self.store.renew_owner_lock(
                    self.owner_id, lock_token, lease_seconds=30
                ):
                    raise ValueError("PAPER_LEDGER_LOCK_LOST")
                page = self.store.list_trades(
                    self.owner_id, limit=500, offset=offset
                )
                record = next(
                    (item for item in page if item["trade_id"] == trade_id),
                    None,
                )
                if record or len(page) < 500:
                    break
                offset += len(page)
            if not record or record["status"] != "OPEN":
                raise ValueError("paper position not found or already closed")
            if not self.store.renew_owner_lock(
                self.owner_id, lock_token, lease_seconds=30
            ):
                raise ValueError("PAPER_LEDGER_LOCK_LOST")
            payload = dict(record["trade"])
            payload["close_args"] = {
                "trade_id": trade_id,
                "exit_price": str(exit_price),
                "exit_charges": None if exit_charges is None else str(exit_charges),
            }
            if exit_reason not in {"MANUAL", "TARGET", "STOP_LOSS"}:
                raise ValueError("Invalid paper trade exit reason.")
            payload["exit_reason"] = exit_reason
            if market_price_observed_at is not None:
                if isinstance(market_price_observed_at, bool) or not isinstance(market_price_observed_at, int) or market_price_observed_at <= 0:
                    raise ValueError("Invalid market quote observation time.")
                payload["market_price_observed_at"] = market_price_observed_at
            payload["exit_price_source"] = (
                "INDstocks_option_chain" if exit_reason in {"TARGET", "STOP_LOSS"} else "manual"
            )
            if not self.store.update_trade(
                self.owner_id, trade_id=trade_id, payload=payload,
                lock_token=lock_token,
            ):
                raise ValueError("paper position was already closed or is unavailable")
            return self.snapshot(lock_token=lock_token)
        finally:
            self.store.release_owner_lock(self.owner_id, lock_token)
