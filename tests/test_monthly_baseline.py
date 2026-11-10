from importlib import import_module

import pandas as pd
import pytest


def module():
    return import_module("herb_price_pipeline.training.monthly_baseline")


def daily_frame(month_prices):
    rows = []
    for month, price in month_prices.items():
        period = pd.Period(month, freq="M")
        dates = pd.date_range(period.start_time, period.end_time, freq="D")
        for date in dates:
            rows.append(dict(series_id="a", source="zyctd", herb="药材甲", market="市场",
                             origin="产地", specification="统", unit="", unit_status="unknown",
                             quote_date=date, price=price))
    return pd.DataFrame(rows)


def test_missing_calendar_month_does_not_shorten_forecast_horizon():
    monthly = module().aggregate_monthly(daily_frame({"2025-01": 10, "2025-03": 30, "2025-04": 40}), "2025-05-01")
    february = monthly[monthly.month == "2025-02"].iloc[0]
    assert pd.isna(february.price_mean)
    assert february.observed_days == 0
    pairs = module().build_pairs(monthly)
    january = pairs[(pairs.origin_month == "2025-01") & (pairs.horizon_months == 1)].iloc[0]
    assert january.target_month == "2025-02"
    assert january.exclusion_reason == "target_incomplete"
    april = pairs[(pairs.origin_month == "2025-01") & (pairs.horizon_months == 3)].iloc[0]
    assert april.eligible
    assert april.actual == 40
    assert april.prediction == 10


def test_split_boundary_and_current_month_are_not_scored():
    monthly = module().aggregate_monthly(daily_frame({"2024-12": 10, "2025-01": 11, "2025-02": 12}), "2025-02-15")
    pairs = module().build_pairs(monthly)
    cross = pairs[(pairs.origin_month == "2024-12") & (pairs.horizon_months == 1)].iloc[0]
    assert cross.exclusion_reason == "split_boundary"
    current = pairs[(pairs.origin_month == "2025-01") & (pairs.horizon_months == 1)].iloc[0]
    assert current.exclusion_reason == "target_incomplete"


def test_partial_month_mean_uses_observed_days_but_is_excluded_from_scoring():
    daily = daily_frame({"2025-01": 10, "2025-02": 20})
    daily = daily[daily.quote_date != pd.Timestamp("2025-01-02")]
    monthly = module().aggregate_monthly(daily, "2025-03-01")
    jan = monthly[monthly.month == "2025-01"].iloc[0]
    assert jan.observed_days == 30
    assert jan.price_mean == 10
    pairs = module().build_pairs(monthly)
    assert not pairs[pairs.origin_month == "2025-01"].eligible.any()


def test_selection_ignores_validation_and_test_prices():
    months = pd.period_range("2020-01", "2025-12", freq="M")
    daily = daily_frame({str(month): 10 + index % 2 for index, month in enumerate(months)})
    original = module().coverage_table(module().aggregate_monthly(daily, "2026-01-01"))
    daily.loc[daily.quote_date >= "2025-01-01", "price"] = 100000
    revised = module().coverage_table(module().aggregate_monthly(daily, "2026-01-01"))
    assert original.selected.tolist() == revised.selected.tolist() == [True]
    assert original.train_month_changes.tolist() == revised.train_month_changes.tolist() == [59]


def test_constant_baseline_direction_and_undefined_r_squared():
    frame = pd.DataFrame({"actual": [10, 20, 10 + 1e-10], "prediction": [10, 10, 10]})
    scores = module().summarize(frame)
    assert scores["changed_n"] == 1
    assert scores["direction_accuracy_pct"] == pytest.approx(200 / 3)
    assert scores["actual_up_n"] == 1
    assert scores["actual_flat_n"] == 2
    assert module().summarize(pd.DataFrame({"actual": [10, 10], "prediction": [10, 10]}))["r2"] is None


def test_duplicate_daily_key_is_rejected():
    daily = daily_frame({"2025-01": 10})
    with pytest.raises(ValueError, match="duplicate"):
        module().aggregate_monthly(pd.concat([daily, daily.iloc[:1]]), "2025-02-01")
