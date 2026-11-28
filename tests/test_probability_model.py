import unittest

from trading.backtesting.dataset import _FEATURE_KEYS
from trading.backtesting.model import ModelInputError, train_evaluate_calibrated_logistic_baseline


def rows(count=600):
    output = []
    for index in range(count):
        value = (index % 20) / 20
        features = {key: value + feature_index * 0.01 for feature_index, key in enumerate(_FEATURE_KEYS)}
        outcome = 1 if value >= 0.5 else 0
        output.append({
            "timestamp": index + 1,
            "label_end_timestamp": index + 1.5,
            "features": features,
            "outcome": outcome,
        })
    return output


class LogisticBaselineTests(unittest.TestCase):
    def test_trains_chronologically_calibrates_and_holds_out_final_test(self):
        result = train_evaluate_calibrated_logistic_baseline(rows())
        self.assertEqual(result["status"], "out_of_time_evaluated")
        self.assertEqual(result["sample_counts"], {
            "total": 600, "train": 360, "calibration": 120, "test": 120,
            "purged_train": 0, "purged_calibration": 0,
        })
        self.assertEqual(result["model"], "standardized_logistic_regression_l2")
        self.assertFalse(result["live_eligible"])
        self.assertIsNone(result["calibrated_probability"])
        self.assertEqual(result["calibration"]["test_sample_count"], 120)

    def test_requires_minimum_data_and_both_training_classes(self):
        small = train_evaluate_calibrated_logistic_baseline(rows(250))
        self.assertEqual(small["status"], "insufficient_data")
        one_class = rows()
        for row in one_class[:360]:
            row["outcome"] = 1
        result = train_evaluate_calibrated_logistic_baseline(one_class)
        self.assertEqual(result["status"], "insufficient_class_balance")

    def test_rejects_nonchronological_and_nonfinite_features(self):
        data = rows()
        data[2]["timestamp"] = data[1]["timestamp"]
        with self.assertRaises(ModelInputError):
            train_evaluate_calibrated_logistic_baseline(data)
        data = rows()
        data[0]["features"][_FEATURE_KEYS[0]] = float("nan")
        with self.assertRaises(ModelInputError):
            train_evaluate_calibrated_logistic_baseline(data)

    def test_purges_training_and_calibration_labels_crossing_period_boundaries(self):
        data = rows(600)
        # 60/20/20 split boundaries are rows 360 and 480.
        data[359]["label_end_timestamp"] = 361
        data[479]["label_end_timestamp"] = 481
        result = train_evaluate_calibrated_logistic_baseline(data)
        self.assertEqual(result["sample_counts"]["purged_train"], 1)
        self.assertEqual(result["sample_counts"]["purged_calibration"], 1)
        self.assertEqual(result["sample_counts"]["train"], 359)
        self.assertEqual(result["sample_counts"]["calibration"], 119)

    def test_rejects_missing_or_non_future_label_end_timestamp(self):
        data = rows()
        del data[0]["label_end_timestamp"]
        with self.assertRaises(ModelInputError):
            train_evaluate_calibrated_logistic_baseline(data)
        data = rows()
        data[0]["label_end_timestamp"] = data[0]["timestamp"]
        with self.assertRaises(ModelInputError):
            train_evaluate_calibrated_logistic_baseline(data)

    def test_rejects_invalid_training_parameters(self):
        with self.assertRaises(ModelInputError):
            train_evaluate_calibrated_logistic_baseline(rows(), iterations=True)
        with self.assertRaises(ModelInputError):
            train_evaluate_calibrated_logistic_baseline(rows(), learning_rate=float("inf"))


if __name__ == "__main__":
    unittest.main()
