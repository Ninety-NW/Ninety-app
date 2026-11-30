"""Small numerical tests of the reconstructed preprocessing contracts."""
import unittest
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from build_dataset import FEATURES, LABELS, export_historical_splits, features_from_aggregates, jerk_stats, six_decimals, stats, window


class PipelineTests(unittest.TestCase):
    def test_history_excludes_current_epoch(self):
        t = np.array([0., 29., 30., 59., 60.])
        np.testing.assert_array_equal(window(t, t, 0, 30), [0., 29.])
        np.testing.assert_array_equal(window(t, t, 30, 60), [30., 59.])

    def test_jerk_does_not_cross_window_boundary(self):
        t = np.array([0., 1., 2., 3.])
        magnitude = np.array([0., 100., 101., 102.])
        self.assertEqual(jerk_stats(t, magnitude, 1, 4)["mean"], 1.)
        self.assertEqual(jerk_stats(t, magnitude, 1, 4)["std"], 0.)

    def test_single_sample_jerk_is_zero(self):
        self.assertEqual(jerk_stats(np.array([0.]), np.array([1.]), 0, 30)["mean"], 0.)

    def test_population_standard_deviation(self):
        self.assertEqual(stats(np.array([1., 3.]))["std"], 1.)

    def test_six_decimal_serialization(self):
        source = np.array([.1234565, .9876545, 150.1234567])
        expected = np.array([float("%.6f" % x) for x in source])
        np.testing.assert_array_equal(six_decimals(source), expected)

    def test_sleep_label_mapping(self):
        self.assertEqual([LABELS[s] for s in [0, 1, 2, 3, 4, 5]], [0, 1, 1, 2, 2, 3])
        self.assertNotIn(-1, LABELS)

    def test_counter_is_lagged_and_uses_retained_epochs(self):
        rows = []
        for t, hr in [(150., 60.), (180., 65.), (240., 66.)]:
            row = {f"{group}_{measure}": 0. for group in ["me", "je", "he", "m2", "m5", "m10", "h5", "h10", "j5"]
                   for measure in ["mean", "std", "max", "sum", "range"]}
            row.update(subject_id="example", epoch_start_seconds=t, source_stage=0, target=0)
            row.update(he_mean=hr, h5_mean=60., h10_mean=60.)
            rows.append(row)
        features = features_from_aggregates(pd.DataFrame(rows))
        np.testing.assert_allclose(np.expm1(features.minutes_since_last_hr_jump_log1p), [0., .49998, .5], atol=1e-12)
        # The real elapsed time still retains the 60-second gap.
        self.assertEqual(features.time_hours_from_start.iloc[2], .025)

    def test_manifest_preserves_order_without_copying_features(self):
        features = pd.DataFrame(0., index=range(3), columns=FEATURES)
        features["subject_id"] = ["a", "b", "a"]
        features["epoch_start_seconds"] = [30., 30., 60.]
        features["target"] = [0, 2, 1]
        features["time_hours_from_start"] = [0., 0., .008333]
        manifest = pd.DataFrame([
            ["train", 0, "a", 60.], ["train", 1, "a", 30.], ["test", 0, "b", 30.]],
            columns=["split", "reference_row", "subject_id", "epoch_start_seconds"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest.to_csv(root / "manifest.csv", index=False)
            export_historical_splits(features, root / "manifest.csv", root)
            output = pd.read_csv(root / "train6_reconstructed.csv")
            self.assertEqual(output.columns.tolist(), FEATURES + ["target"])
            self.assertEqual(output.target.tolist(), [1, 0])
            self.assertEqual(output.time_hours_from_start.tolist(), [.008333, 0.])

    def test_manifest_rejects_participant_leakage(self):
        features = pd.DataFrame(0., index=range(2), columns=FEATURES)
        features["subject_id"] = ["same", "same"]
        features["epoch_start_seconds"] = [30., 60.]
        features["target"] = [0, 1]
        manifest = pd.DataFrame([
            ["train", 0, "same", 30.], ["test", 0, "same", 60.]],
            columns=["split", "reference_row", "subject_id", "epoch_start_seconds"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest.to_csv(root / "manifest.csv", index=False)
            with self.assertRaisesRegex(ValueError, "leakage"):
                export_historical_splits(features, root / "manifest.csv", root)


if __name__ == "__main__":
    unittest.main()
