import importlib.util
from datetime import date
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location(
    "anguo_prospective", Path(__file__).resolve().parents[1] / "scripts" / "track_anguo_prospective.py"
)
tracker = importlib.util.module_from_spec(spec)
with pytest.MonkeyPatch.context() as path:
    path.syspath_prepend(str(Path(spec.origin).parent))
    spec.loader.exec_module(tracker)


def test_only_scores_the_exact_target_date():
    prediction = {"target_date": "2026-11-11", "series_id": "a", "prediction": "60"}
    observed = {date(2026, 11, 12): {"a": {"price": "55"}}}
    assert tracker.evaluate(prediction, observed, date(2026, 11, 11))["status"] == "pending"
    result = tracker.evaluate(prediction, observed, date(2026, 11, 12))
    assert result["status"] == "missing_target_day"
    assert result["actual"] is None
    observed[date(2026, 11, 11)] = {"a": {"price": "57", "observed_at": "2026-11-11T10:00:00+00:00"}}
    assert tracker.evaluate(prediction, observed, date(2026, 11, 12))["absolute_error"] == "3"


def test_forecast_file_is_never_replaced(tmp_path):
    path = tmp_path / "forecast.json"
    assert tracker.publish_once(path, {"prediction": "60"})
    assert not tracker.publish_once(path, {"prediction": "55"})
    assert '"60"' in path.read_text(encoding="utf-8")
