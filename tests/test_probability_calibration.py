"""Tests for chronological, fail-closed probability calibration."""
import unittest

from trading.backtesting.calibration import (
    CalibrationInputError,
    assess_probability_calibration,
    fit_and_evaluate_isotonic_calibrator,
)


def forecasts(start, count, *, offset=0):
    rows = []
    for index in range(count):
        probability = ((index % 10) + 0.5) / 10
        rows.append({
            "timestamp": start + index + offset,
            "predicted_probability": probability,
            "outcome": int(probability >= 0.5),
        })
    return rows


class ProbabilityCalibrationTests(unittest.TestCase):
    def test_diagnostics_refuse_to_publish_probability_below_sample_floor(self):
        result = assess_probability_calibration(
            forecasts(1000, 99), minimum_samples=100
        )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["calibrated_probability"])
        self.assertIsNone(result["metrics"])

    def test_diagnostics_report_metrics_but_never_claim_calibrated_probability(self):
        result = assess_probability_calibration(
            forecasts(1000, 120), minimum_samples=100, bin_count=6
        )
        self.assertEqual(result["status"], "evaluated_not_calibrated")
        self.assertEqual(result["sample_count"], 120)
        self.assertIsNone(result["calibrated_probability"])
        self.assertIn("brier_score", result["metrics"])
        self.assertIn("log_loss", result["metrics"])
        self.assertIn("expected_calibration_error", result["metrics"])

    def test_diagnostics_reject_duplicate_or_out_of_order_timestamps(self):
        rows = forecasts(1000, 30)
        rows[10]["timestamp"] = rows[9]["timestamp"]
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(rows, minimum_samples=30)

    def test_diagnostics_reject_nonfinite_and_boolean_probabilities(self):
        for invalid in (True, float("nan"), float("inf"), -0.01, 1.01):
            rows = forecasts(1000, 30)
            rows[0]["predicted_probability"] = invalid
            with self.subTest(invalid=invalid):
                with self.assertRaises(CalibrationInputError):
                    assess_probability_calibration(rows, minimum_samples=30)

    def test_isotonic_fit_requires_earlier_calibration_and_later_test_period(self):
        calibration = forecasts(1000, 120)
        test = forecasts(1100, 30)
        with self.assertRaises(CalibrationInputError):
            fit_and_evaluate_isotonic_calibrator(
                calibration, test,
                minimum_calibration_samples=100,
                minimum_test_samples=30,
                bin_count=6,
                minimum_bin_samples=10,
            )

    def test_isotonic_fit_returns_insufficient_without_enough_test_rows(self):
        result = fit_and_evaluate_isotonic_calibrator(
            forecasts(1000, 120), forecasts(1200, 29),
            minimum_calibration_samples=100,
            minimum_test_samples=30,
            bin_count=6,
            minimum_bin_samples=10,
        )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["calibrated_probability"])

    def test_isotonic_fit_is_out_of_time_and_keeps_live_probability_unpublished(self):
        result = fit_and_evaluate_isotonic_calibrator(
            forecasts(1000, 120), forecasts(1200, 60),
            minimum_calibration_samples=100,
            minimum_test_samples=30,
            bin_count=6,
            minimum_bin_samples=10,
        )
        self.assertEqual(result["status"], "out_of_time_evaluated")
        self.assertEqual(result["calibration_sample_count"], 120)
        self.assertEqual(result["test_sample_count"], 60)
        self.assertLess(
            result["calibration_period"]["end_timestamp"],
            result["test_period"]["start_timestamp"],
        )
        self.assertIsNone(result["calibrated_probability"])
        mapping = result["mapping"]
        self.assertGreaterEqual(len(mapping), 2)
        for left, right in zip(mapping, mapping[1:]):
            self.assertLessEqual(
                left["calibrated_probability"],
                right["calibrated_probability"],
            )
        self.assertEqual(len(result["predictions"]), 60)

    def test_isotonic_fit_rejects_overlapping_or_reversed_time_periods(self):
        with self.assertRaises(CalibrationInputError):
            fit_and_evaluate_isotonic_calibrator(
                forecasts(1000, 120), forecasts(1119, 30),
                minimum_calibration_samples=100,
                minimum_test_samples=30,
                bin_count=6,
                minimum_bin_samples=10,
            )

    def test_calibration_config_rejects_boolean_sample_threshold(self):
        with self.assertRaises(CalibrationInputError):
            fit_and_evaluate_isotonic_calibrator(
                forecasts(1000, 120), forecasts(1200, 30),
                minimum_calibration_samples=True,
            )


if __name__ == "__main__":
    unittest.main()
