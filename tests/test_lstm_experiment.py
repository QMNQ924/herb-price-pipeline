import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd


spec = importlib.util.spec_from_file_location(
    "lstm_experiment", Path(__file__).resolve().parents[1] / "scripts" / "run_weekly_lstm.py"
)
experiment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(experiment)


def test_windows_do_not_cross_series_or_gaps_and_can_use_earlier_observations():
    frame = pd.DataFrame({
        "series_id": ["a", "a", "a", "a", "a", "b", "b"],
        "week_end": pd.to_datetime([
            "2024-12-29", "2025-01-05", "2025-01-12", "2025-01-26", "2025-02-02",
            "2025-02-02", "2025-02-09",
        ]),
        "split": ["train", "validation", "validation", "validation", "validation", "validation", "validation"],
        "target_price_1w": [np.nan, 11, np.nan, 13, np.nan, 14, 14],
    })
    order, windows = experiment.window_indices(frame, 2)
    np.testing.assert_array_equal(order, np.arange(len(frame)))
    np.testing.assert_array_equal(windows, [[0, 1], [5, 6]])


def test_scaling_uses_training_only_and_retains_missing_mask():
    values = np.array([[[1.0, np.nan], [3.0, 8.0]], [[100.0, 500.0], [np.nan, 9.0]]])
    result, stats = experiment.scale_features(values, np.array([True, False]), missing_flags=True)
    np.testing.assert_array_equal(stats["center"], [2.0, 8.0])
    np.testing.assert_array_equal(result[0], [[-1, 0, 0, 1], [1, 0, 0, 0]])
    np.testing.assert_array_equal(result[1, 1], [0, 1, 1, 0])
