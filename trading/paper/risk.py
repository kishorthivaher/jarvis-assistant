"""Deterministic pre-trade risk checks for long-option paper trades.

All budget and loss limits are explicit owner-supplied INR amounts. No fixed
capital, reserve, percentage or default risk budget is assumed. No broker
orders are submitted by this module.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def _money(value, field):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid number")
    if not number.is_finite():
        raise ValueError(f"{field} must be finite")
    return number


def _rupees(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def evaluate_long_option_candidate(
    *,
    entry_price,
    stop_price,
    target_price,
    lot_size,
    starting_capital,
    reserve_amount,
    max_trade_loss_amount,
    daily_loss_limit_amount,
    estimated_entry_charges=0,
    estimated_exit_charges=0,
    slippage_per_unit=0,
    available_funds=None,
    realized_daily_pnl=0,
):
    """Evaluate affordability and explicit owner-entered INR risk limits."""
    entry = _money(entry_price, "entry_price")
    stop = _money(stop_price, "stop_price")
    target = _money(target_price, "target_price")
    capital = _money(starting_capital, "starting_capital")
    reserve = _money(reserve_amount, "reserve_amount")
    trade_limit = _money(max_trade_loss_amount, "max_trade_loss_amount")
    daily_limit = _money(daily_loss_limit_amount, "daily_loss_limit_amount")
    entry_fees = _money(estimated_entry_charges, "estimated_entry_charges")
    exit_fees = _money(estimated_exit_charges, "estimated_exit_charges")
    slip = _money(slippage_per_unit, "slippage_per_unit")
    daily_pnl = _money(realized_daily_pnl, "realized_daily_pnl")

    if isinstance(lot_size, bool) or not isinstance(lot_size, int) or lot_size <= 0:
        raise ValueError("lot_size must be a positive integer")
    if entry <= 0 or stop < 0 or target <= 0 or stop >= entry or target <= entry:
        raise ValueError("invalid long-option entry, stop or target prices")
    if min(entry_fees, exit_fees, slip) < 0:
        raise ValueError("charges and slippage cannot be negative")
    if capital <= 0 or reserve < 0 or reserve > capital:
        raise ValueError("reserve_amount must be between zero and starting_capital")
    if trade_limit <= 0 or daily_limit <= 0:
        raise ValueError("owner-entered trade and daily loss limits must be positive")

    deployable = capital - reserve
    if available_funds is not None:
        funds = _money(available_funds, "available_funds")
        if funds < 0:
            raise ValueError("available_funds cannot be negative")
        deployable = min(deployable, funds)

    premium = entry * lot_size
    entry_slippage = slip * lot_size
    capital_required = premium + entry_fees + entry_slippage
    stop_loss = (entry - stop) * lot_size + entry_fees + exit_fees + (slip * lot_size * 2)
    target_gain = (target - entry) * lot_size - entry_fees - exit_fees - (slip * lot_size * 2)
    daily_loss_remaining = min(daily_limit, max(Decimal("0"), daily_limit + daily_pnl))

    reasons = []
    if capital_required > deployable:
        reasons.append("ONE_LOT_EXCEEDS_DEPLOYABLE_CAPITAL")
    if stop_loss > trade_limit:
        reasons.append("MAX_STOP_LOSS_EXCEEDS_OWNER_TRADE_LIMIT")
    if daily_pnl <= -daily_limit:
        reasons.append("OWNER_DAILY_LOSS_LIMIT_REACHED")
    elif stop_loss > daily_loss_remaining:
        reasons.append("STOP_LOSS_EXCEEDS_REMAINING_OWNER_DAILY_LIMIT")
    if target_gain <= 0:
        reasons.append("TARGET_GAIN_DOES_NOT_COVER_ESTIMATED_COSTS")

    return {
        "decision": "NO_TRADE" if reasons else "PAPER_TRADE_ELIGIBLE",
        "reasons": reasons,
        "currency": "INR",
        "lot_size": lot_size,
        "starting_capital": _rupees(capital),
        "reserve_amount": _rupees(reserve),
        "deployable_capital": _rupees(deployable),
        "estimated_one_lot_capital_required": _rupees(capital_required),
        "estimated_max_loss_at_stop": _rupees(stop_loss),
        "estimated_net_gain_at_target": _rupees(target_gain),
        "owner_max_trade_loss_amount": _rupees(trade_limit),
        "owner_daily_loss_limit_amount": _rupees(daily_limit),
        "daily_loss_remaining": _rupees(daily_loss_remaining),
        "live_orders_enabled": False,
        "broker_funds_verified": available_funds is not None,
        "costs_are_estimates": True,
    }
