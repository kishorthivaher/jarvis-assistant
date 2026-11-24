"""Per-option-contract research coordinator.

Each expiry/CE/PE contract is processed independently. This module deliberately
does not pool rows across contracts and never publishes a live probability.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from trading.backtesting.dataset import DatasetInputError, build_target_before_stop_dataset
from trading.backtesting.model import ModelInputError, train_evaluate_calibrated_logistic_baseline


class ContractBatchInputError(ValueError):
    """Raised when a multi-contract research batch is malformed."""


_ALLOWED_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "SENSEX"}
_ALLOWED_OPTION_TYPES = {"CE", "PE"}


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractBatchInputError(f"{field} must be a non-empty string.")
    return value.strip()


def _positive_integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ContractBatchInputError(f"{field} must be a positive integer.")
    return value


def _finite_nonnegative(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractBatchInputError(f"{field} must be a finite non-negative number.")
    try:
        parsed = float(value)
    except OverflowError as exc:
        raise ContractBatchInputError(f"{field} must be finite.") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ContractBatchInputError(f"{field} must be finite and non-negative.")
    return parsed


def _minimum_dataset_rows(
    minimum_train_samples: int,
    minimum_calibration_samples: int,
    minimum_test_samples: int,
) -> int:
    # The model uses fixed 60% / 20% / 20% chronological partitions.
    return max(
        math.ceil(minimum_train_samples / 0.60),
        math.ceil((minimum_train_samples + minimum_calibration_samples) / 0.80),
        math.ceil(minimum_test_samples / 0.20),
    )


def evaluate_option_contract_batch(
    contracts: Sequence[Mapping[str, Any]],
    *,
    round_trip_cost: float,
    slippage_bps: float,
    minimum_train_samples: int = 200,
    minimum_calibration_samples: int = 100,
    minimum_test_samples: int = 100,
) -> dict:
    """Evaluate a batch without ever mixing samples from different contracts.

    Each contract item must contain underlying, expiry, trading_symbol,
    option_type, strike, verified lot_size, and its own chronological CE/PE
    premium candles. The caller-supplied round-trip fee is charged per lot.
    Results are research diagnostics only; no current/live probability is
    emitted, even when a historical model evaluation completes.
    """
    if isinstance(contracts, (str, bytes)) or not isinstance(contracts, Sequence):
        raise ContractBatchInputError("contracts must be a sequence of contract objects.")
    if len(contracts) > 50:
        raise ContractBatchInputError("A batch may contain at most 50 contracts.")

    train_min = _positive_integer(minimum_train_samples, "minimum_train_samples")
    calibration_min = _positive_integer(minimum_calibration_samples, "minimum_calibration_samples")
    test_min = _positive_integer(minimum_test_samples, "minimum_test_samples")
    if not 100 <= train_min <= 50000:
        raise ContractBatchInputError("minimum_train_samples must be between 100 and 50,000.")
    if not 100 <= calibration_min <= 50000:
        raise ContractBatchInputError("minimum_calibration_samples must be between 100 and 50,000.")
    if not 30 <= test_min <= 50000:
        raise ContractBatchInputError("minimum_test_samples must be between 30 and 50,000.")
    costs = {
        "round_trip_cost": _finite_nonnegative(round_trip_cost, "round_trip_cost"),
        "slippage_bps": _finite_nonnegative(slippage_bps, "slippage_bps"),
    }
    if costs["slippage_bps"] >= 10000:
        raise ContractBatchInputError("slippage_bps must be below 10,000.")
    required_rows = _minimum_dataset_rows(train_min, calibration_min, test_min)

    results = []
    seen = set()
    for index, contract in enumerate(contracts):
        if not isinstance(contract, Mapping):
            raise ContractBatchInputError(f"Contract {index} must be an object.")

        underlying = _required_text(contract.get("underlying"), f"Contract {index} underlying").upper()
        expiry = _required_text(contract.get("expiry"), f"Contract {index} expiry")
        trading_symbol = _required_text(contract.get("trading_symbol"), f"Contract {index} trading_symbol")
        option_type = _required_text(contract.get("option_type"), f"Contract {index} option_type").upper()
        strike = contract.get("strike")
        lot_size = _positive_integer(contract.get("lot_size"), f"Contract {index} lot_size")
        if underlying not in _ALLOWED_UNDERLYINGS:
            raise ContractBatchInputError(f"Contract {index} has an unsupported underlying.")
        if option_type not in _ALLOWED_OPTION_TYPES:
            raise ContractBatchInputError(f"Contract {index} option_type must be CE or PE.")
        if isinstance(strike, bool) or not isinstance(strike, (int, float)) or not math.isfinite(float(strike)) or strike <= 0:
            raise ContractBatchInputError(f"Contract {index} strike must be a positive finite number.")

        identity = (underlying, expiry, trading_symbol, option_type, float(strike))
        if identity in seen:
            raise ContractBatchInputError(f"Duplicate contract identity at item {index}.")
        seen.add(identity)

        candles = contract.get("candles")
        if isinstance(candles, (str, bytes)) or not isinstance(candles, Sequence):
            raise ContractBatchInputError(f"Contract {index} candles must be a sequence.")

        identity_payload = {
            "underlying": underlying,
            "expiry": expiry,
            "trading_symbol": trading_symbol,
            "option_type": option_type,
            "strike": float(strike),
            "lot_size": lot_size,
        }
        if len(candles) < 30:
            results.append({
                **identity_payload,
                "status": "insufficient_data",
                "candle_count": len(candles),
                "label_count": 0,
                "model": None,
                "probability": None,
                "live_eligible": False,
                "note": "Not enough candles to build the exact-contract feature dataset.",
            })
            continue

        try:
            dataset = build_target_before_stop_dataset(
                candles,
                round_trip_cost=costs["round_trip_cost"],
                slippage_bps=costs["slippage_bps"],
                quantity=lot_size,
                minimum_samples=required_rows,
            )
        except DatasetInputError as exc:
            raise ContractBatchInputError(
                f"Invalid candle data for {underlying} {expiry} {trading_symbol}: {exc}"
            ) from exc

        model_result = None
        status = dataset["status"]
        if dataset["sample_count"] >= required_rows:
            try:
                model_result = train_evaluate_calibrated_logistic_baseline(
                    dataset["rows"],
                    minimum_train_samples=train_min,
                    minimum_calibration_samples=calibration_min,
                    minimum_test_samples=test_min,
                )
            except ModelInputError as exc:
                raise ContractBatchInputError(
                    f"Model evaluation failed for {underlying} {expiry} {trading_symbol}: {exc}"
                ) from exc
            status = model_result["status"]

        results.append({
            **identity_payload,
            "status": status,
            "candle_count": len(candles),
            "label_count": dataset["sample_count"],
            "dataset": {
                "target_before_stop_count": dataset["target_before_stop_count"],
                "stop_before_target_count": dataset["stop_before_target_count"],
                "excluded": dataset["excluded"],
            },
            "model": model_result,
            "probability": None,
            "live_eligible": False,
            "note": (
                "Contract-isolated historical research only. A completed model evaluation "
                "does not establish a live/current probability or trading eligibility."
            ),
        })

    return {
        "status": "complete" if results and all(item["status"] not in {"insufficient_data"} for item in results) else "insufficient_data",
        "contract_count": len(results),
        "processed_contracts": results,
        "pooled_contract_samples": False,
        "live_eligible": False,
        "probability": None,
        "note": "Every expiry and CE/PE contract is evaluated independently; no cross-contract rows are pooled.",
    }
