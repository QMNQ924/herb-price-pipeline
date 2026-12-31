from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.features.prices import PRICE_LAGS
from herb_price_pipeline.features.quality import assert_no_future_information


def sparse_weeks():
    # Same dates for distinct series, two missing Sundays and a split boundary.
    rows = []
    for code, base in (("a", 10), ("b", 100)):
        for i in (0, 1, 3, 4, 8, 13):
            day = pd.Timestamp("2024-12-15") + timedelta(weeks=i)
            rows.append(dict(series_id=code, week_end=day, price_close=float(base + i),
                             split="train" if i < 3 else "validation",
                             evidence_known_from=day.date() if i == 3 else None,
                             evidence_period_end="2024-01-01"))
    lookup = {(r["series_id"], r["week_end"]): r for r in rows}
    for row in rows:
        for n in PRICE_LAGS:
            prior = lookup.get((row["series_id"], row["week_end"] - timedelta(weeks=n)))
            row[f"price_lag_{n}w"] = prior["price_close"] if prior else np.nan
        for n in (1, 4):
            future = lookup.get((row["series_id"], row["week_end"] + timedelta(weeks=n)))
            same_partition = future and row["split"] == future["split"]
            row[f"target_price_{n}w"] = future["price_close"] if same_partition else np.nan
    return pd.DataFrame(rows).sample(frac=1, random_state=71)


def test_leakage_check_uses_exact_dates_and_series_for_unsorted_sparse_weeks():
    frame = sparse_weeks()
    original = frame.copy()
    assert_no_future_information(frame)
    pd.testing.assert_frame_equal(frame, original)
    assert_no_future_information(frame.assign(week_end=frame.week_end.dt.date))
    assert_no_future_information(frame.assign(week_end=frame.week_end.dt.strftime("%Y-%m-%d")))
    with pytest.raises(ValueError, match="duplicate"):
        assert_no_future_information(pd.concat([frame, frame.head(1)]))


@pytest.mark.parametrize("i,column,value,match", [
    (2, "price_lag_1w", 11, "calendar lag"),
    (2, "price_lag_2w", 101, "calendar lag"),
    (3, "target_price_4w", 108, "calendar target"),
    (0, "target_price_4w", 14, "same split"),
    (0, "series_id", " a", "series_id"),
    (0, "week_end", pd.Timestamp("2024-12-15 12:00"), "calendar date"),
    (0, "week_end", pd.Timestamp("2024-12-16"), "Sunday"),
    (0, "evidence_period_end", "20241210", "YYYY-MM-DD"),
    (0, "evidence_known_from", date(2024, 12, 16), "future information"),
    (0, "price_lag_1w", np.inf, "finite"),
    (0, "price_lag_1w", True, "numeric"),
])
def test_leakage_check_rejects_bad_evidence_and_neighbors(i, column, value, match):
    frame = sparse_weeks()
    if value is True:
        frame[column] = frame[column].astype(object)
    frame.loc[i, column] = value
    with pytest.raises(ValueError, match=match):
        assert_no_future_information(frame)


def test_inference_checks_lags_but_requires_all_labels_to_be_missing():
    frame = sparse_weeks().assign(split="inference", target_price_1w=np.nan, target_price_4w=np.nan)
    assert_no_future_information(frame, inference=True)
    with pytest.raises(ValueError, match="target_price_4w must be missing"):
        assert_no_future_information(frame.assign(target_price_4w=0.0), inference=True)


def test_leakage_check_does_not_materialize_each_row_as_a_series(monkeypatch):
    frame = sparse_weeks()
    def prohibit_row_iteration(*_):
        pytest.fail("the audit must perform batched calendar lookups")
    monkeypatch.setattr(pd.DataFrame, "iterrows", prohibit_row_iteration)
    assert_no_future_information(frame)
