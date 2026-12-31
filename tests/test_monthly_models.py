from importlib import import_module

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training.monthly_baseline import IDENTITY, build_pairs, split_for_month


def module():
    return import_module("herb_price_pipeline.training.monthly_models")


def fixture(end="2026-10"):
    months = pd.period_range("2020-01", end, freq="M")
    monthly = pd.DataFrame({
        "month": months.astype(str), "split": [split_for_month(m) for m in months],
        "price_mean": 20 + np.arange(len(months)) * 0.13 + np.sin(np.arange(len(months))),
        "complete_month": True,
    })
    for key, value in dict(series_id="a", source="zyctd", herb="药材甲", market="市场",
                           origin="产地", specification="统", unit="", unit_status="unknown").items():
        monthly[key] = value
    return monthly, build_pairs(monthly), monthly.iloc[:1][IDENTITY].copy()


def at(samples, origin="2025-06", horizon=1):
    return samples[(samples.origin_month == origin) & (samples.horizon_months == horizon)].iloc[0]


def test_twelve_complete_calendar_months_and_baseline_exclusion_priority():
    monthly, _, selected = fixture()
    monthly.loc[monthly.month == "2020-06", ["complete_month", "price_mean"]] = [False, np.nan]
    samples = module().prepare_samples(monthly, build_pairs(monthly), selected)
    assert not at(samples, "2021-04").eligible
    assert at(samples, "2021-04").exclusion_reason == "window_incomplete"
    assert at(samples, "2021-05").exclusion_reason == "window_incomplete"
    row = at(samples, "2021-06")
    assert row.eligible
    assert row.window_start == "2020-07"
    assert row.window_end == "2021-06"
    assert row.lag_0 == monthly.loc[monthly.month == "2021-06", "price_mean"].iloc[0]
    assert row.lag_11 == monthly.loc[monthly.month == "2020-07", "price_mean"].iloc[0]
    assert at(samples, "2020-03").exclusion_reason == "window_insufficient_history"
    assert at(samples, "2024-12").exclusion_reason == "split_boundary"
    assert "prediction" not in samples
    assert row.origin_price == row.lag_0


def test_calendar_batch_keeps_incomplete_prices_and_lags_separate_by_series():
    monthly, _, _ = fixture()
    second = monthly[monthly.month < "2026-04"].assign(series_id="b", price_mean=1000.0)
    second.loc[second.month == "2024-02", "complete_month"] = False
    mixed = pd.concat([monthly, second], ignore_index=True).sample(frac=1, random_state=8)
    selected = mixed[IDENTITY].drop_duplicates()
    pairs = build_pairs(mixed, horizons=(2, 1))
    part = pairs[(pairs.series_id == "b") & (pairs.origin_month == "2024-02")]
    assert part.horizon_months.tolist() == [2, 1]
    assert part.origin_month_end.eq("2024-02-29").all()
    assert part.forecast_origin_date.eq("2024-03-01").all()
    assert part.prediction.eq(1000.0).all() and part.actual.isna().all()
    samples = module().prepare_samples(mixed, pairs, selected, horizons=(2, 1))
    b = samples[samples.series_id == "b"]
    assert np.isnan(at(b, "2024-04", 2).lag_2)
    assert np.isnan(at(b, "2020-01").lag_1)
    assert at(b, "2026-03", 2).exclusion_reason == "target_out_of_range"
    assert at(b, "2025-02", 2).lag_11 == 1000.0


@pytest.mark.parametrize("corruption", ["monthly_duplicate", "pair_duplicate", "missing_calendar",
    "target_month", "split", "identity", "selected_identity", "actual", "eligibility", "infinite_price"])
def test_rejects_inconsistent_inputs(corruption):
    monthly, pairs, selected = fixture()
    if corruption == "monthly_duplicate":
        monthly = pd.concat([monthly, monthly.iloc[:1]])
    elif corruption == "pair_duplicate":
        pairs = pd.concat([pairs, pairs.iloc[:1]])
    elif corruption == "missing_calendar":
        monthly = monthly[monthly.month != "2020-03"]
    elif corruption == "target_month":
        pairs.loc[0, "target_month"] = "2020-03"
    elif corruption == "split":
        monthly.loc[0, "split"] = "validation"
    elif corruption == "identity":
        pairs.loc[0, "origin"] = "错误产地"
    elif corruption == "selected_identity":
        selected.loc[0, "specification"] = "错误规格"
    elif corruption == "actual":
        pairs.loc[0, "actual"] += 1
    elif corruption == "eligibility":
        pairs.loc[0, "eligible"] = False
    elif corruption == "infinite_price":
        monthly.loc[0, "price_mean"] = np.inf
    with pytest.raises(ValueError):
        module().prepare_samples(monthly, pairs, selected)


def prediction_frame():
    monthly, pairs, selected = fixture()
    samples = module().prepare_samples(monthly, pairs, selected)
    rows = samples[samples.eligible & (samples.split == "validation") & (samples.horizon_months == 1)].head(3)
    rows = rows[module().KEY_COLUMNS + IDENTITY[1:]].copy()
    rows["origin_price"] = 10.0
    rows["actual"] = [12.0, 8.0, 10 + 1e-10]
    naive = rows.assign(model="naive", prediction=10.0)
    learned = rows.assign(model="xgboost", prediction=[11.0, 9.0, 10 + 2e-10])
    return pd.concat([naive, learned], ignore_index=True)


def test_non_naive_direction_changed_metrics_and_macro_scores():
    summary, by_series = module().evaluate_predictions(prediction_frame())
    naive = summary[summary.model == "naive"].iloc[0]
    learned = summary[summary.model == "xgboost"].iloc[0]
    assert naive.direction_accuracy_pct == pytest.approx(100 / 3)
    assert learned.direction_accuracy_pct == 100
    assert learned.changed_n == 2
    assert learned.changed_mae == 1
    assert learned.actual_up_n == learned.actual_flat_n == learned.actual_down_n == 1
    assert learned.mae_improvement_pct == pytest.approx(50)
    assert learned.macro_mae == learned.mae
    assert learned.evaluated_series == 1
    assert "r2" not in summary
    assert "r2" in by_series


@pytest.mark.parametrize("corruption", ["missing_key", "duplicate", "actual", "origin_price", "identity", "missing_group"])
def test_evaluation_rejects_noncommon_samples(corruption):
    frame = prediction_frame()
    if corruption == "missing_key":
        frame = frame.iloc[1:]
    elif corruption == "duplicate":
        frame = pd.concat([frame, frame.iloc[:1]])
    elif corruption in ("actual", "origin_price"):
        frame.loc[0, corruption] += 0.1
    elif corruption == "identity":
        frame.loc[0, "herb"] = "错误药材"
    elif corruption == "missing_group":
        extra = frame[frame.model == "naive"].copy()
        extra["horizon_months"] = 3
        extra["target_month"] = [str(pd.Period(m, "M") + 3) for m in extra.origin_month]
        frame = pd.concat([frame, extra])
    with pytest.raises(ValueError):
        module().evaluate_predictions(frame)


def test_constant_actual_has_undefined_per_series_r2():
    frame = prediction_frame()
    frame["actual"] = 10.0
    _, by_series = module().evaluate_predictions(frame)
    assert by_series.r2.isna().all()


@pytest.mark.parametrize("model,params", [("arima", {"order": [1, 0, 0]}),
    ("xgboost", {"max_depth": 2, "n_estimators": 10})])
@pytest.mark.parametrize("horizon", [1, 3])
def test_real_model_smoke_and_future_perturbation_invariance(model, params, horizon):
    monthly, pairs, selected = fixture()
    samples = module().prepare_samples(monthly, pairs, selected)
    row = at(samples, horizon=horizon)
    result = module().predict_one(monthly, samples, row, model, params)
    future_monthly = monthly.copy()
    future_monthly.loc[future_monthly.month > row.origin_month, "price_mean"] = 1e8
    future_samples = module().prepare_samples(future_monthly, build_pairs(future_monthly), selected)
    changed = module().predict_one(future_monthly, future_samples, at(future_samples, horizon=horizon), model, params)
    assert result["prediction"] == pytest.approx(changed["prediction"], abs=1e-12)
    assert np.isfinite(result["prediction"]) and result["prediction"] > 0
    assert result["train_end_month"] <= row.origin_month
    assert isinstance(result["warnings"], str)
    if model == "xgboost":
        expected = samples[samples.eligible & (samples.horizon_months == horizon)
                           & (samples.target_month <= row.origin_month) & (samples.origin_month < row.origin_month)]
        assert result["train_n"] == len(expected)
        assert result["train_target_end_month"] == row.origin_month
        assert result["train_origin_end_month"] == str(pd.Period(row.origin_month, 'M') - horizon)
    else:
        assert result["history_months"] == 66


def test_arima_history_keeps_incomplete_month_as_nan(monkeypatch):
    from statsmodels.tsa.arima.model import ARIMA

    monthly, _, selected = fixture()
    monthly.loc[monthly.month == "2020-06", "complete_month"] = False
    samples = module().prepare_samples(monthly, build_pairs(monthly), selected)
    captured = {}
    original_init = ARIMA.__init__

    def recording_init(self, endog, *args, **kwargs):
        captured.setdefault("history", endog.copy())
        return original_init(self, endog, *args, **kwargs)

    monkeypatch.setattr(ARIMA, "__init__", recording_init)
    result = module().predict_one(monthly, samples, at(samples), "arima", {"order": [1, 0, 0]})
    assert len(captured["history"]) == 66
    assert pd.isna(captured["history"].iloc[5])
    assert result["train_n"] == 65


def test_xgboost_requires_twelve_observable_training_labels():
    monthly, pairs, selected = fixture()
    samples = module().prepare_samples(monthly, pairs, selected)
    with pytest.raises(ValueError, match="12"):
        module().predict_one(monthly, samples, at(samples, "2021-03"), "xgboost",
                             {"max_depth": 2, "n_estimators": 10})


def test_arima_nonconvergence_fails_without_naive_fallback(monkeypatch):
    from statsmodels.tsa.arima.model import ARIMA

    class Unconverged:
        mle_retvals = {"converged": False}

    monkeypatch.setattr(ARIMA, "fit", lambda *args, **kwargs: Unconverged())
    monthly, pairs, selected = fixture()
    samples = module().prepare_samples(monthly, pairs, selected)
    with pytest.raises(ValueError, match="converg"):
        module().predict_one(monthly, samples, at(samples), "arima", {"order": [1, 0, 0]})
