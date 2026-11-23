import unittest

from trading.backtesting.calibration import (
    CalibrationInputError,
    assess_probability_calibration,
    fit_and_evaluate_isotonic_calibrator,
)


def rows(count=120):
    return [
        {
            "timestamp": index + 1,
            "predicted_probability": 0.7 if index % 2 == 0 else 0.3,
            "outcome": 1 if index % 2 == 0 else 0,
        }
        for index in range(count)
    ]


class ProbabilityCalibrationTests(unittest.TestCase):
    def test_small_sample_never_publishes_probability(self):
        result = assess_probability_calibration(rows(99))
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["calibrated_probability"])
        self.assertIsNone(result["metrics"])

    def test_held_out_forecasts_return_proper_calibration_diagnostics(self):
        result = assess_probability_calibration(rows(120))
        self.assertEqual(result["status"], "evaluated_not_calibrated")
        self.assertEqual(result["sample_count"], 120)
        self.assertIsNone(result["calibrated_probability"])
        self.assertEqual(result["metrics"]["brier_score"], 0.09)
        self.assertIn("expected_calibration_error", result["metrics"])
        self.assertEqual(sum(item["sample_count"] for item in result["reliability_bins"]), 120)
        self.assertEqual(len(result["metrics"]["observed_rate_wilson_95_ci"]), 2)

    def test_rejects_non_chronological_forecasts(self):
        data = rows(30)
        data[10]["timestamp"] = data[9]["timestamp"]
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(data, minimum_samples=30)

    def test_rejects_invalid_probability_and_non_binary_outcome(self):
        data = rows(30)
        data[0]["predicted_probability"] = 1.1
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(data, minimum_samples=30)
        data = rows(30)
        data[0]["outcome"] = 2
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(data, minimum_samples=30)

    def test_rejects_integer_overflow_as_invalid_numeric_input(self):
        data = rows(30)
        data[0]["predicted_probability"] = 10 ** 400
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(data, minimum_samples=30)

    def test_rejects_invalid_configuration(self):
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(rows(30), minimum_samples=10)
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(rows(30), minimum_samples=30, bin_count=1)
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(rows(30), minimum_samples=True)
        with self.assertRaises(CalibrationInputError):
            assess_probability_calibration(rows(30), minimum_samples=30, bin_count=True)


    def test_isotonic_calibrator_fits_earlier_period_and_evaluates_later_period(self):
        calibration = [
            {"timestamp": i + 1, "predicted_probability": (i % 100) / 100,
             "outcome": 1 if (i % 100) >= 60 else 0}
            for i in range(300)
        ]
        test = [
            {"timestamp": 301 + i, "predicted_probability": (i % 100) / 100,
             "outcome": 1 if (i % 100) >= 60 else 0}
            for i in range(120)
        ]
        result = fit_and_evaluate_isotonic_calibrator(calibration, test)
        self.assertEqual(result["status"], "out_of_time_evaluated")
        self.assertEqual(result["calibration_sample_count"], 300)
        self.assertEqual(result["test_sample_count"], 120)
        self.assertEqual(len(result["predictions"]), 120)
        self.assertGreaterEqual(len(result["mapping"]), 1)
        rates = [item["calibrated_probability"] for item in result["mapping"]]
        self.assertEqual(rates, sorted(rates))
        self.assertIsNone(result["calibrated_probability"])

    def test_isotonic_calibrator_rejects_time_leakage_and_bad_rows(self):
        calibration = [
            {"timestamp": i + 1, "predicted_probability": 0.4, "outcome": i % 2}
            for i in range(200)
        ]
        test = [
            {"timestamp": 200 + i, "predicted_probability": 0.5, "outcome": i % 2}
            for i in range(100)
        ]
        with self.assertRaises(CalibrationInputError):
            fit_and_evaluate_isotonic_calibrator(calibration, test)
        test[0]["timestamp"] = 201
        test[1]["predicted_probability"] = 1.5
        with self.assertRaises(CalibrationInputError):
            fit_and_evaluate_isotonic_calibrator(calibration, test)

    def test_isotonic_calibrator_requires_both_periods_and_enough_bins(self):
        calibration = [
            {"timestamp": i + 1, "predicted_probability": 0.5, "outcome": i % 2}
            for i in range(150)
        ]
        test = [
            {"timestamp": 151 + i, "predicted_probability": 0.5, "outcome": i % 2}
            for i in range(40)
        ]
        result = fit_and_evaluate_isotonic_calibrator(calibration, test)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["metrics"])


if __name__ == "__main__":
    unittest.main()
