"""Chronological logistic baseline with separate calibration and test periods.

Research-only: requires exact option-premium features and resolved outcomes.
No live trading signal or probability is exposed unless all data gates pass.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from trading.backtesting.calibration import CalibrationInputError, fit_and_evaluate_isotonic_calibrator
from trading.backtesting.dataset import _FEATURE_KEYS, DatasetInputError


class ModelInputError(ValueError):
    """Raised when training data or model settings are invalid."""


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-min(value, 700.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(value, -700.0))
    return z / (1.0 + z)


def _validate_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict]:
    if isinstance(rows, (str, bytes)) or not isinstance(rows, Sequence) or len(rows) > 100000:
        raise ModelInputError("Training rows must be a sequence of at most 100,000 items.")
    parsed, previous = [], None
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ModelInputError(f"Row {index} must be an object.")
        timestamp = row.get("timestamp")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            raise ModelInputError(f"Row {index} timestamp must be numeric.")
        try:
            if not math.isfinite(float(timestamp)):
                raise ModelInputError(f"Row {index} timestamp must be finite.")
        except OverflowError as exc:
            raise ModelInputError(f"Row {index} timestamp must be finite.") from exc
        if previous is not None and timestamp <= previous:
            raise ModelInputError("Rows must be strictly chronological.")
        previous = timestamp
        label_end_timestamp = row.get("label_end_timestamp")
        if isinstance(label_end_timestamp, bool) or not isinstance(label_end_timestamp, (int, float)):
            raise ModelInputError(f"Row {index} label_end_timestamp must be numeric.")
        try:
            if not math.isfinite(float(label_end_timestamp)) or label_end_timestamp <= timestamp:
                raise ModelInputError(f"Row {index} label_end_timestamp must be finite and later than its signal timestamp.")
        except OverflowError as exc:
            raise ModelInputError(f"Row {index} label_end_timestamp must be finite.") from exc
        outcome = row.get("outcome")
        if isinstance(outcome, bool):
            outcome = int(outcome)
        if not isinstance(outcome, int) or outcome not in (0, 1):
            raise ModelInputError(f"Row {index} outcome must be 0 or 1.")
        features = row.get("features")
        if not isinstance(features, Mapping):
            raise ModelInputError(f"Row {index} features must be an object.")
        vector = []
        for key in _FEATURE_KEYS:
            value = features.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ModelInputError(f"Row {index} feature {key} must be numeric.")
            try:
                value = float(value)
            except OverflowError as exc:
                raise ModelInputError(f"Row {index} feature {key} must be finite.") from exc
            if not math.isfinite(value):
                raise ModelInputError(f"Row {index} feature {key} must be finite.")
            vector.append(value)
        parsed.append({
            "timestamp": float(timestamp),
            "label_end_timestamp": float(label_end_timestamp),
            "features": vector,
            "outcome": outcome,
        })
    return parsed


def train_evaluate_calibrated_logistic_baseline(
    rows: Sequence[Mapping[str, Any]],
    *,
    minimum_train_samples: int = 200,
    minimum_calibration_samples: int = 100,
    minimum_test_samples: int = 100,
    iterations: int = 1200,
    learning_rate: float = 0.05,
    l2: float = 0.01,
) -> dict:
    """Train on earliest rows, calibrate on middle rows, evaluate on latest rows.

    Features are standardized using training-period statistics only.
    Isotonic calibration sees validation-period forecasts only. The final
    untouched test period is used once for evaluation. This is a simple
    interpretable baseline, not evidence of profitable trading edge.
    """
    for name, value, lower, upper in (
        ("minimum_train_samples", minimum_train_samples, 100, 50000),
        ("minimum_calibration_samples", minimum_calibration_samples, 100, 50000),
        ("minimum_test_samples", minimum_test_samples, 30, 50000),
        ("iterations", iterations, 100, 10000),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
            raise ModelInputError(f"{name} must be an integer between {lower} and {upper}.")
    for name, value, lower, upper in (
        ("learning_rate", learning_rate, 0.0001, 1.0),
        ("l2", l2, 0.0, 100.0),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ModelInputError(f"{name} must be finite numeric.")
        try:
            value = float(value)
        except OverflowError as exc:
            raise ModelInputError(f"{name} must be finite numeric.") from exc
        if not math.isfinite(value) or not lower <= value <= upper:
            raise ModelInputError(f"{name} must be between {lower} and {upper}.")
        if name == "learning_rate":
            learning_rate = value
        else:
            l2 = value

    parsed = _validate_rows(rows)
    required = minimum_train_samples + minimum_calibration_samples + minimum_test_samples
    if len(parsed) < required:
        return {
            "status": "insufficient_data",
            "sample_count": len(parsed),
            "required_sample_count": required,
            "purged_sample_counts": {
                "train_boundary": purged_train,
                "calibration_boundary": purged_calibration,
            },
            "raw_probability": None,
            "calibrated_probability": None,
            "metrics": None,
            "note": "Not enough chronological resolved option-premium outcomes for train/calibration/test periods.",
        }

    train_end = int(len(parsed) * 0.60)
    calibration_end = int(len(parsed) * 0.80)
    # Purge labels whose trade outcome resolves at or after the next period
    # begins. This prevents earlier labels consuming future-period candles.
    calibration_boundary = parsed[train_end]["timestamp"]
    test_boundary = parsed[calibration_end]["timestamp"]
    train_rows = [
        row for row in parsed[:train_end]
        if row["label_end_timestamp"] < calibration_boundary
    ]
    calibration_rows = [
        row for row in parsed[train_end:calibration_end]
        if row["label_end_timestamp"] < test_boundary
    ]
    test_rows = parsed[calibration_end:]
    purged_train = train_end - len(train_rows)
    purged_calibration = (calibration_end - train_end) - len(calibration_rows)
    if (len(train_rows) < minimum_train_samples
            or len(calibration_rows) < minimum_calibration_samples
            or len(test_rows) < minimum_test_samples):
        return {
            "status": "insufficient_data",
            "sample_count": len(parsed),
            "required_sample_count": required,
            "raw_probability": None,
            "calibrated_probability": None,
            "metrics": None,
            "note": "Chronological split did not meet the minimum sample count in every period.",
        }
    if len({row["outcome"] for row in train_rows}) < 2:
        return {
            "status": "insufficient_class_balance",
            "sample_count": len(parsed),
            "raw_probability": None,
            "calibrated_probability": None,
            "metrics": None,
            "note": "Training period must contain both target-before-stop and stop-before-target outcomes.",
        }

    width = len(_FEATURE_KEYS)
    means = [sum(row["features"][j] for row in train_rows) / len(train_rows) for j in range(width)]
    variances = [
        sum((row["features"][j] - means[j]) ** 2 for row in train_rows) / len(train_rows)
        for j in range(width)
    ]
    scales = [math.sqrt(value) if value > 1e-12 else 1.0 for value in variances]

    def vectorize(row: dict) -> list[float]:
        return [(row["features"][j] - means[j]) / scales[j] for j in range(width)]

    x_train = [vectorize(row) for row in train_rows]
    y_train = [row["outcome"] for row in train_rows]
    weights = [0.0] * width
    bias = math.log((sum(y_train) + 0.5) / (len(y_train) - sum(y_train) + 0.5))

    for _ in range(iterations):
        grad = [0.0] * width
        bias_grad = 0.0
        for vector, outcome in zip(x_train, y_train):
            probability = _sigmoid(bias + sum(w * x for w, x in zip(weights, vector)))
            error = probability - outcome
            bias_grad += error
            for j in range(width):
                grad[j] += error * vector[j]
        count = len(x_train)
        bias -= learning_rate * bias_grad / count
        for j in range(width):
            weights[j] -= learning_rate * (grad[j] / count + l2 * weights[j])

    def forecast(period: list[dict]) -> list[dict]:
        output = []
        for row in period:
            raw = _sigmoid(bias + sum(w * x for w, x in zip(weights, vectorize(row))))
            output.append({
                "timestamp": row["timestamp"],
                "predicted_probability": raw,
                "outcome": row["outcome"],
            })
        return output

    calibration_forecasts = forecast(calibration_rows)
    test_forecasts = forecast(test_rows)
    try:
        calibrated = fit_and_evaluate_isotonic_calibrator(
            calibration_forecasts,
            test_forecasts,
            minimum_calibration_samples=minimum_calibration_samples,
            minimum_test_samples=minimum_test_samples,
        )
    except CalibrationInputError as exc:
        raise ModelInputError(str(exc)) from exc

    return {
        "status": calibrated["status"],
        "model": "standardized_logistic_regression_l2",
        "feature_count": width,
        "feature_names": list(_FEATURE_KEYS),
        "sample_counts": {
            "total": len(parsed),
            "train": len(train_rows),
            "calibration": len(calibration_rows),
            "test": len(test_rows),
            "purged_train": purged_train,
            "purged_calibration": purged_calibration,
        },
        "periods": {
            "train": {"start": train_rows[0]["timestamp"], "end": train_rows[-1]["timestamp"]},
            "calibration": {"start": calibration_rows[0]["timestamp"], "end": calibration_rows[-1]["timestamp"]},
            "test": {"start": test_rows[0]["timestamp"], "end": test_rows[-1]["timestamp"]},
        },
        "calibration": calibrated,
        "raw_probability": None,
        "calibrated_probability": None,
        "live_eligible": False,
        "note": (
            "Research baseline only. The model is trained on earlier rows, calibrated on a later "
            "validation period and evaluated once on a final untouched period. No live probability "
            "is exposed; real option-premium data quality, adequate independent samples, stability, "
            "and paper-trading validation remain mandatory."
        ),
    }
