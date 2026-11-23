"""In-memory paper ledger for long-option simulations only.

The caller must persist returned snapshots separately. This class never calls a
broker, never submits orders, and requires all capital/risk amounts explicitly.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def _amount(value, name):
    raw = str(value)
    if len(raw) > 64:
        raise ValueError(f"{name} exceeds the supported numeric range")
    try:
        result = Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{name} must be a valid number")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if result:
        parts = result.as_tuple()
        digits = list(parts.digits)
        exponent = parts.exponent
        while digits and digits[-1] == 0:
            digits.pop()
            exponent += 1
        adjusted = len(digits) + exponent - 1
        if len(digits) > 24 or exponent < -8 or adjusted > 18:
            raise ValueError(f"{name} exceeds the supported numeric range")
    return result


def _rounded(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PaperTradingLedger:
    def __init__(
        self, *, starting_capital, reserve_amount,
        max_trade_loss_amount, daily_loss_limit_amount,
    ):
        self.starting_capital = _amount(starting_capital, "starting_capital")
        self.reserve_amount = _amount(reserve_amount, "reserve_amount")
        self.max_trade_loss_amount = _amount(max_trade_loss_amount, "max_trade_loss_amount")
        self.daily_loss_limit_amount = _amount(daily_loss_limit_amount, "daily_loss_limit_amount")
        if self.starting_capital <= 0:
            raise ValueError("starting_capital must be positive")
        if not (0 <= self.reserve_amount <= self.starting_capital):
            raise ValueError("reserve_amount must be between zero and starting_capital")
        if self.max_trade_loss_amount <= 0 or self.daily_loss_limit_amount <= 0:
            raise ValueError("owner-entered loss limits must be positive")
        self.positions = {}
        self.realized_pnl = Decimal("0")
        self._realized_daily_pnl = Decimal("0")

    @property
    def current_equity(self):
        return self.starting_capital + self.realized_pnl

    @property
    def deployable_capital(self):
        return max(Decimal("0"), self.current_equity - self.reserve_amount)

    @property
    def open_risk_exposure(self):
        return sum((p["estimated_max_loss"] for p in self.positions.values() if p["status"] == "OPEN"), Decimal("0"))

    @property
    def deployed_capital(self):
        return sum((p["entry_cost"] for p in self.positions.values() if p["status"] == "OPEN"), Decimal("0"))

    @property
    def available_capital(self):
        return self.deployable_capital - self.deployed_capital

    @property
    def realized_daily_pnl(self):
        return self._realized_daily_pnl

    def open_position(
        self, *, trade_id, symbol, side, entry_price, stop_price, target_price,
        lot_size, lots, entry_charges=0, exit_charges_estimate=0,
        slippage_per_unit=0, enforce_limits=True,
    ):
        if not isinstance(trade_id, str) or not trade_id.strip():
            raise ValueError("trade_id is required")
        if trade_id in self.positions:
            raise ValueError("trade_id already exists")
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("symbol is required")
        if side not in {"CE", "PE"}:
            raise ValueError("only CE and PE long-option paper positions are supported")
        if isinstance(lot_size, bool) or not isinstance(lot_size, int) or not 1 <= lot_size <= 100000:
            raise ValueError("lot_size must be an integer between 1 and 100000")
        if isinstance(lots, bool) or not isinstance(lots, int) or not 1 <= lots <= 100000:
            raise ValueError("lots must be an integer between 1 and 100000")
        quantity = lot_size * lots
        if quantity > 1000000:
            raise ValueError("total paper quantity exceeds the supported limit")
        entry = _amount(entry_price, "entry_price")
        stop = _amount(stop_price, "stop_price")
        target = _amount(target_price, "target_price")
        entry_fee = _amount(entry_charges, "entry_charges")
        exit_fee = _amount(exit_charges_estimate, "exit_charges_estimate")
        slip = _amount(slippage_per_unit, "slippage_per_unit")
        if entry <= 0 or stop < 0 or stop >= entry or target <= entry:
            raise ValueError("invalid long-option entry, stop or target")
        if min(entry_fee, exit_fee, slip) < 0:
            raise ValueError("charges and slippage cannot be negative")

        entry_cost = entry * quantity + entry_fee + slip * quantity
        stop_loss = (entry - stop) * quantity + entry_fee + exit_fee + (slip * quantity * 2)
        remaining_daily = min(
            self.daily_loss_limit_amount,
            max(Decimal("0"), self.daily_loss_limit_amount + self.realized_daily_pnl),
        )
        if enforce_limits:
            if entry_cost > self.available_capital:
                raise ValueError("ONE_LOT_OR_POSITION_EXCEEDS_AVAILABLE_CAPITAL")
            if stop_loss > self.max_trade_loss_amount:
                raise ValueError("MAX_STOP_LOSS_EXCEEDS_OWNER_TRADE_LIMIT")
            if (self.realized_daily_pnl <= -self.daily_loss_limit_amount or
                    self.open_risk_exposure + stop_loss > remaining_daily):
                raise ValueError("OWNER_DAILY_LOSS_LIMIT_REACHED")

        self.positions[trade_id] = {
            "trade_id": trade_id,
            "symbol": symbol.strip(),
            "side": side,
            "status": "OPEN",
            "entry_price": entry,
            "stop_price": stop,
            "target_price": target,
            "lot_size": lot_size,
            "lots": lots,
            "quantity": quantity,
            "entry_charges": entry_fee,
            "exit_charges_estimate": exit_fee,
            "slippage_per_unit": slip,
            "entry_cost": entry_cost,
            "estimated_max_loss": stop_loss,
            "exit_price": None,
            "exit_charges": None,
            "gross_pnl": None,
            "net_pnl": None,
        }
        return self.snapshot()

    def close_position(self, *, trade_id, exit_price, exit_charges=None, counts_toward_daily_limit=True):
        position = self.positions.get(trade_id)
        if not position:
            raise ValueError("paper position not found")
        if position["status"] != "OPEN":
            raise ValueError("paper position is already closed")
        exit_value = _amount(exit_price, "exit_price")
        exit_fee = _amount(
            position["exit_charges_estimate"] if exit_charges is None else exit_charges,
            "exit_charges",
        )
        if exit_value < 0 or exit_fee < 0:
            raise ValueError("exit price and charges cannot be negative")
        gross = (exit_value - position["entry_price"]) * position["quantity"]
        net = gross - position["entry_charges"] - exit_fee - (
            position["slippage_per_unit"] * position["quantity"] * 2
        )
        position.update({
            "status": "CLOSED",
            "exit_price": exit_value,
            "exit_charges": exit_fee,
            "gross_pnl": gross,
            "net_pnl": net,
        })
        self.realized_pnl += net
        if counts_toward_daily_limit:
            self._realized_daily_pnl += net
        return self.snapshot()

    def snapshot(self):
        positions = []
        for position in self.positions.values():
            item = {}
            for key, value in position.items():
                item[key] = _rounded(value) if isinstance(value, Decimal) else value
            positions.append(item)
        return {
            "mode": "PAPER",
            "live_orders_enabled": False,
            "currency": "INR",
            "starting_capital": _rounded(self.starting_capital),
            "current_equity": _rounded(self.current_equity),
            "reserve_amount": _rounded(self.reserve_amount),
            "reserve_protected": self.current_equity >= self.reserve_amount,
            "open_risk_exposure": _rounded(self.open_risk_exposure),
            "deployable_capital": _rounded(self.deployable_capital),
            "deployed_capital": _rounded(self.deployed_capital),
            "available_capital": _rounded(self.available_capital),
            "realized_pnl": _rounded(self.realized_pnl),
            "realized_daily_pnl": _rounded(self.realized_daily_pnl),
            "daily_loss_limit_amount": _rounded(self.daily_loss_limit_amount),
            "positions": positions,
        }
