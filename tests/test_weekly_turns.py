import importlib.util
from pathlib import Path

import numpy as np
import pytest


spec = importlib.util.spec_from_file_location(
    "weekly_turns", Path(__file__).resolve().parents[1] / "scripts" / "run_weekly_turns.py"
)
turns = importlib.util.module_from_spec(spec)
with pytest.MonkeyPatch.context() as path:
    path.syspath_prepend(str(Path(spec.origin).parent))
    spec.loader.exec_module(turns)


def test_forecast_only_uses_magnitude_after_a_direction_alarm():
    probabilities = np.array([[.10, .80, .10], [.22, .70, .08], [.21, .50, .29]])
    direction = turns.alerts(probabilities, (.20, .25))
    np.testing.assert_array_equal(direction, [1, 0, 2])
    np.testing.assert_allclose(turns.point_price(np.full(3, 100), direction,
                                                 np.log([[2, 3], [2, 3], [2, 3]])), [100, 50, 300])


def test_thresholds_tune_to_validation_labels_only():
    probabilities = np.array([[.70, .25, .05], [.06, .24, .70], [.1, .8, .1]])
    thresholds = turns.select_thresholds(probabilities, np.array([0, 2, 1]))
    np.testing.assert_array_equal(turns.alerts(probabilities, thresholds), [0, 2, 1])
