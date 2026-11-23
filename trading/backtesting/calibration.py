"""Strict out-of-sample probability calibration diagnostics.

This module evaluates probabilities produced elsewhere; it never invents or
fits a probability model. Inputs must be chronological held-out forecasts.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


class CalibrationInputError(ValueError):
    """Raised when forecast/outcome pairs are malformed."""


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise CalibrationInputError(f"{field} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CalibrationInputError(f"{field} must be numeric.") from exc
    if not math.isfinite(result):
        raise CalibrationInputError(f"{field} must be finite.")
    return result


def _wilson_interval(successes: int, total: int, z: float = 1.959963984540054) -> list[float]:
    if total <= 0:
        return [0.0, 1.0]
    rate = successes / total
    z2 = z * z
    denominator = 1 + z2 / total
    center = (rate + z2 / (2 * total)) / denominator
    margin = z * math.sqrt((rate * (1 - rate) / total) + z2 / (4 * total * total)) / denominator
    return [round(max(0.0, center - margin), 6), round(min(1.0, center + margin), 6)]


def assess_probability_calibration(
    forecasts: Sequence[Mapping[str, Any]],
    *,
    minimum_samples: int = 100,
    bin_count: int = 10,
) -> dict:
    """Measure held-out forecast calibration without fitting a model.

    Each item requires a strictly increasing numeric timestamp, a predicted
    probability in [0, 1], and binary outcome (1=target before stop, 0=stop
    before target). Time exits must be excluded by the caller. The caller is
    responsible for ensuring forecasts are genuinely out-of-sample and
    independent enough for the intended interpretation.
    """
    if isinstance(forecasts, (str, bytes)) or not isinstance(forecasts, Sequence):
        raise CalibrationInputError("Forecasts must be a chronological sequence.")
    if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or not 30 <= minimum_samples <= 100000:
        raise CalibrationInputError("minimum_samples must be an integer between 30 and 100,000.")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise CalibrationInputError("bin_count must be an integer between 2 and 20.")
    if len(forecasts) > 100000:
        raise CalibrationInputError("At most 100,000 forecast rows are supported.")

    rows = []
    previous_timestamp = None
    for index, item in enumerate(forecasts):
        if not isinstance(item, Mapping):
            raise CalibrationInputError(f"Forecast {index} must be an object.")
        timestamp = _number(item.get("timestamp"), f"forecast {index} timestamp")
        probability = _number(item.get("predicted_probability"), f"forecast {index} predicted_probability")
        outcome = item.get("outcome")
        if isinstance(outcome, bool):
            outcome_value = int(outcome)
        elif isinstance(outcome, int) and outcome in (0, 1):
            outcome_value = outcome
        else:
            raise CalibrationInputError(f"Forecast {index} outcome must be 0 or 1.")
        if not 0 <= probability <= 1:
            raise CalibrationInputError(f"Forecast {index} probability must be between 0 and 1.")
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            raise CalibrationInputError("Forecast timestamps must be strictly increasing.")
        previous_timestamp = timestamp
        rows.append((probability, outcome_value))

    sample_count = len(rows)
    if sample_count < minimum_samples:
        return {
            "status": "insufficient_data",
            "sample_count": sample_count,
            "minimum_samples": minimum_samples,
            "calibrated_probability": None,
            "metrics": None,
            "note": "Need more chronological held-out target-before-stop outcomes; no probability is published.",
        }

    bins = [{
        "lower": index / bin_count,
        "upper": (index + 1) / bin_count,
        "sample_count": 0,
        "mean_predicted_probability": None,
        "observed_target_before_stop_rate": None,
    } for index in range(bin_count)]
    squared_error = 0.0
    log_loss = 0.0
    total_positive = 0
    for probability, outcome in rows:
        squared_error += (probability - outcome) ** 2
        clipped = min(1 - 1e-15, max(1e-15, probability))
        log_loss -= outcome * math.log(clipped) + (1 - outcome) * math.log(1 - clipped)
        total_positive += outcome
        bin_index = min(bin_count - 1, int(probability * bin_count))
        bins[bin_index]["sample_count"] += 1
        bins[bin_index]["_probability_sum"] = bins[bin_index].get("_probability_sum", 0.0) + probability
        bins[bin_index]["_outcome_sum"] = bins[bin_index].get("_outcome_sum", 0) + outcome

    expected_calibration_error = 0.0
    for item in bins:
        count = item["sample_count"]
        if count:
            mean_probability = item.pop("_probability_sum") / count
            observed_rate = item.pop("_outcome_sum") / count
            item["mean_predicted_probability"] = round(mean_probability, 6)
            item["observed_target_before_stop_rate"] = round(observed_rate, 6)
            expected_calibration_error += count / sample_count * abs(mean_probability - observed_rate)
        else:
            item.pop("_probability_sum", None)
            item.pop("_outcome_sum", None)

    return {
        "status": "evaluated_not_calibrated",
        "sample_count": sample_count,
        "minimum_samples": minimum_samples,
        "calibrated_probability": None,
        "metrics": {
            "brier_score": round(squared_error / sample_count, 6),
            "log_loss": round(log_loss / sample_count, 6),
            "expected_calibration_error": round(expected_calibration_error, 6),
            "observed_target_before_stop_rate": round(total_positive / sample_count, 6),
            "observed_rate_wilson_95_ci": _wilson_interval(total_positive, sample_count),
        },
        "reliability_bins": bins,
        "note": (
            "Diagnostics describe supplied held-out forecasts only. They do not fit "
            "a calibrator or establish future profitability; publish no probability "
            "until a separate calibration model and untouched test period are validated."
        ),
    }


def fit_and_evaluate_isotonic_calibrator(
    calibration_forecasts: Sequence[Mapping[str, Any]],
    test_forecasts: Sequence[Mapping[str, Any]],
    *,
    minimum_calibration_samples: int = 200,
    minimum_test_samples: int = 100,
    bin_count: int = 10,
    minimum_bin_samples: int = 30,
) -> dict:
    """Fit isotonic calibration on an earlier period and evaluate it later."""
    def config(value: Any, name: str, lower: int, upper: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
            raise CalibrationInputError(f"{name} must be an integer between {lower} and {upper}.")
        return value

    minimum_calibration_samples = config(minimum_calibration_samples, "minimum_calibration_samples", 100, 100000)
    minimum_test_samples = config(minimum_test_samples, "minimum_test_samples", 30, 100000)
    bin_count = config(bin_count, "bin_count", 2, 20)
    minimum_bin_samples = config(minimum_bin_samples, "minimum_bin_samples", 5, 10000)

    def parse(source: Sequence[Mapping[str, Any]], label: str) -> list[dict]:
        if isinstance(source, (str, bytes)) or not isinstance(source, Sequence) or len(source) > 100000:
            raise CalibrationInputError(f"{label} forecasts must be a sequence of at most 100,000 rows.")
        parsed, previous = [], None
        for index, item in enumerate(source):
            if not isinstance(item, Mapping):
                raise CalibrationInputError(f"{label} forecast {index} must be an object.")
            timestamp = _number(item.get("timestamp"), f"{label} forecast {index} timestamp")
            probability = _number(item.get("predicted_probability"), f"{label} forecast {index} predicted_probability")
            outcome = item.get("outcome")
            if isinstance(outcome, bool):
                outcome = int(outcome)
            if not isinstance(outcome, int) or outcome not in (0, 1):
                raise CalibrationInputError(f"{label} forecast {index} outcome must be 0 or 1.")
            if not 0 <= probability <= 1:
                raise CalibrationInputError(f"{label} forecast {index} probability must be between 0 and 1.")
            if previous is not None and timestamp <= previous:
                raise CalibrationInputError(f"{label} timestamps must be strictly increasing.")
            previous = timestamp
            parsed.append({"timestamp": timestamp, "probability": probability, "outcome": outcome})
        return parsed

    calibration = parse(calibration_forecasts, "Calibration")
    test = parse(test_forecasts, "Test")
    if len(calibration) < minimum_calibration_samples or len(test) < minimum_test_samples:
        return {
            "status": "insufficient_data",
            "calibration_sample_count": len(calibration),
            "test_sample_count": len(test),
            "minimum_calibration_samples": minimum_calibration_samples,
            "minimum_test_samples": minimum_test_samples,
            "calibrated_probability": None,
            "metrics": None,
            "note": "Need more earlier calibration forecasts and a separate untouched later test period.",
        }
    if calibration[-1]["timestamp"] >= test[0]["timestamp"]:
        raise CalibrationInputError("Calibration period must end strictly before the test period begins.")

    ordered = sorted(calibration, key=lambda row: row["probability"])
    group_count = min(bin_count, len(ordered) // minimum_bin_samples)
    if group_count < 2:
        return {
            "status": "insufficient_data",
            "calibration_sample_count": len(calibration),
            "test_sample_count": len(test),
            "minimum_calibration_samples": minimum_calibration_samples,
            "minimum_test_samples": minimum_test_samples,
            "calibrated_probability": None,
            "metrics": None,
            "note": "Not enough calibration samples to populate at least two reliable probability groups.",
        }

    groups = []
    for group_index in range(group_count):
        start = group_index * len(ordered) // group_count
        end = (group_index + 1) * len(ordered) // group_count
        chunk = ordered[start:end]
        groups.append({
            "count": len(chunk),
            "probability_sum": sum(row["probability"] for row in chunk),
            "outcome_sum": sum(row["outcome"] for row in chunk),
        })

    # Pool-adjacent-violators algorithm enforces a monotonic fitted mapping.
    blocks = []
    for group in groups:
        blocks.append(dict(group))
        while len(blocks) >= 2:
            left, right = blocks[-2], blocks[-1]
            if left["outcome_sum"] / left["count"] <= right["outcome_sum"] / right["count"]:
                break
            blocks[-2:] = [{
                "count": left["count"] + right["count"],
                "probability_sum": left["probability_sum"] + right["probability_sum"],
                "outcome_sum": left["outcome_sum"] + right["outcome_sum"],
            }]

    mapping = [{
        "mean_raw_probability": block["probability_sum"] / block["count"],
        "calibrated_probability": block["outcome_sum"] / block["count"],
        "sample_count": block["count"],
    } for block in blocks]

    def apply(raw: float) -> float:
        if raw <= mapping[0]["mean_raw_probability"]:
            return mapping[0]["calibrated_probability"]
        if raw >= mapping[-1]["mean_raw_probability"]:
            return mapping[-1]["calibrated_probability"]
        for left, right in zip(mapping, mapping[1:]):
            if raw <= right["mean_raw_probability"]:
                width = right["mean_raw_probability"] - left["mean_raw_probability"]
                fraction = 0.0 if width <= 0 else (raw - left["mean_raw_probability"]) / width
                return left["calibrated_probability"] + fraction * (
                    right["calibrated_probability"] - left["calibrated_probability"]
                )
        return mapping[-1]["calibrated_probability"]

    predictions, metric_rows = [], []
    for row in test:
        calibrated = min(1.0, max(0.0, apply(row["probability"])))
        predictions.append({
            "timestamp": row["timestamp"],
            "raw_probability": round(row["probability"], 6),
            "calibrated_probability": round(calibrated, 6),
            "outcome": row["outcome"],
        })
        metric_rows.append({
            "timestamp": row["timestamp"],
            "predicted_probability": calibrated,
            "outcome": row["outcome"],
        })

    diagnostics = assess_probability_calibration(
        metric_rows, minimum_samples=minimum_test_samples, bin_count=bin_count
    )
    return {
        "status": "out_of_time_evaluated",
        "calibration_sample_count": len(calibration),
        "test_sample_count": len(test),
        "calibrator": "isotonic_pool_adjacent_violators",
        "calibration_period": {"start_timestamp": calibration[0]["timestamp"], "end_timestamp": calibration[-1]["timestamp"]},
        "test_period": {"start_timestamp": test[0]["timestamp"], "end_timestamp": test[-1]["timestamp"]},
        "mapping": [{
            "mean_raw_probability": round(item["mean_raw_probability"], 6),
            "calibrated_probability": round(item["calibrated_probability"], 6),
            "sample_count": item["sample_count"],
        } for item in mapping],
        "metrics": diagnostics["metrics"],
        "reliability_bins": diagnostics["reliability_bins"],
        "predictions": predictions,
        "calibrated_probability": None,
        "note": (
            "Evaluated on a later untouched period only. This does not create raw forecasts, "
            "guarantee future calibration, or establish profitability. Do not publish a live "
            "probability until actual option-premium forecasts pass a separate live-like test."
        ),
    }
