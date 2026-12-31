"""Calendar-preserving rolling monthly models on strictly common samples.

The snapshot is retrospective. These time cutoffs prevent model leakage within
that snapshot, but cannot establish when revised source prices were published.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from herb_price_pipeline.training.monthly_baseline import (
    IDENTITY, TOLERANCE, build_pairs, split_for_month,
)

KEY_COLUMNS = ["series_id", "split", "origin_month", "target_month", "horizon_months"]
FEATURE_COLUMNS = [f"lag_{lag}" for lag in range(12)]


def _require(frame, columns, name):
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError(f"{name} missing columns: {sorted(missing)}")
    if frame.empty:
        raise ValueError(f"{name} must not be empty")


def _months(values, name):
    try:
        canonical = pd.PeriodIndex(values, freq="M").astype(str)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {name} calendar month") from exc
    if not np.array_equal(np.asarray(values), canonical):
        raise ValueError(f"{name} must use YYYY-MM calendar months")


def _bools(values, name):
    if values.isna().any() or not values.isin([True, False]).all():
        raise ValueError(f"{name} must contain boolean values")
    return values.astype(bool)


def _identity(frame, name):
    if frame.series_id.isna().any() or (frame.series_id == "").any():
        raise ValueError(f"{name} has missing series identity")
    unique = frame[IDENTITY].fillna("").drop_duplicates()
    if unique.series_id.duplicated().any():
        raise ValueError(f"{name} has inconsistent series identity")
    return unique.set_index("series_id").sort_index()


def _positive(values, name):
    numbers = np.asarray(values, dtype=float)
    if not np.isfinite(numbers).all() or (numbers <= 0).any():
        raise ValueError(f"{name} must be finite and positive")


def prepare_samples(monthly, pairs, selected, *, horizons=(1, 3)):
    """Validate frozen inputs and add a complete 12-calendar-month price window.

    All original candidate pairs for selected identities are retained, including
    exclusions. Ineligible baseline pairs keep their original exclusion reason.
    Missing or partial months are never filled or compressed into adjacent lags.
    """
    _require(monthly, IDENTITY + ["month", "split", "price_mean", "complete_month"], "monthly")
    _require(pairs, IDENTITY + KEY_COLUMNS + ["prediction", "actual", "eligible", "exclusion_reason"], "pairs")
    _require(selected, IDENTITY, "selected")
    if selected.series_id.duplicated().any():
        raise ValueError("duplicate selected series_id")
    if monthly.duplicated(["series_id", "month"]).any():
        raise ValueError("duplicate monthly series/month key")
    if pairs.duplicated(KEY_COLUMNS).any():
        raise ValueError("duplicate evaluation pair key")
    selected_ids = set(selected.series_id)
    if not selected_ids <= set(monthly.series_id) or not selected_ids <= set(pairs.series_id):
        raise ValueError("selected series missing from monthly or pairs")
    calendar = monthly[monthly.series_id.isin(selected_ids)].copy()
    samples = pairs[pairs.series_id.isin(selected_ids)].copy()
    for frame, column in ((calendar, "month"), (samples, "origin_month"), (samples, "target_month")):
        _months(frame[column], column)
    calendar["complete_month"] = _bools(calendar.complete_month, "complete_month")
    samples["eligible"] = _bools(samples.eligible, "eligible")
    if not samples.horizon_months.isin(horizons).all():
        raise ValueError("unexpected calendar-month horizon")
    splits = {month: split_for_month(month) for month in calendar.month.unique()}
    if not calendar.split.eq(calendar.month.map(splits)).all():
        raise ValueError("monthly partition disagrees with calendar")
    _positive(calendar.loc[calendar.complete_month, "price_mean"], "complete monthly prices")
    nonmissing = pd.to_numeric(calendar.price_mean, errors="raise").dropna()
    _positive(nonmissing, "observed monthly prices")
    identities = _identity(calendar, "monthly")
    if not identities.equals(_identity(selected, "selected")) or not identities.equals(_identity(samples, "pairs")):
        raise ValueError("identity differs between monthly, selected and pairs")
    for _, part in calendar.groupby("series_id", sort=True):
        expected_months = pd.period_range("2020-01", part.month.max(), freq="M").astype(str)
        if sorted(part.month) != list(expected_months):
            raise ValueError("monthly calendar must include every month from 2020-01; mark gaps incomplete")

    # Recompute the original protocol before extending it; malformed eligibility,
    # labels, prices, target offsets or split boundaries must never enter fitting.
    expected = build_pairs(calendar, horizons=horizons).set_index(KEY_COLUMNS).sort_index()
    samples = samples.set_index(KEY_COLUMNS).sort_index()
    if not samples.index.equals(expected.index):
        raise ValueError("pair keys disagree with monthly calendar, horizon or partition")
    for column in ("prediction", "actual"):
        if not np.allclose(samples[column].to_numpy(float), expected[column].to_numpy(float),
                           rtol=0, atol=TOLERANCE, equal_nan=True):
            raise ValueError(f"pair {column} disagrees with monthly calendar")
    for column in ("eligible", "exclusion_reason", "origin_month_end", "forecast_origin_date"):
        if column in samples and not samples[column].fillna("").equals(expected[column].fillna("")):
            raise ValueError(f"pair {column} disagrees with baseline protocol")
    samples = samples.reset_index().rename(columns={"prediction": "origin_price"})
    samples["exclusion_reason"] = samples.exclusion_reason.fillna("")
    # The validated calendar has one row per month from 2020-01. Shift each
    # series separately before joining to the differently ordered horizon rows.
    calendar = calendar.sort_values(["series_id", "month"])
    observed = calendar.price_mean.where(calendar.complete_month).astype(float)
    grouped = observed.groupby(calendar.series_id)
    lags = pd.concat([grouped.shift(i) for i in range(12)], axis=1)
    lags.columns = FEATURE_COLUMNS
    lags.index = pd.MultiIndex.from_frame(calendar[["series_id", "month"]])
    keys = pd.MultiIndex.from_frame(samples[["series_id", "origin_month"]])
    values = lags.reindex(keys).to_numpy(float)
    samples[FEATURE_COLUMNS] = values
    starts = {month: str(pd.Period(month, "M") - 11) for month in splits}
    samples["window_start"] = samples.origin_month.map(starts)
    samples["window_end"] = samples.origin_month
    reasons = samples.pop("exclusion_reason")
    eligible = samples.pop("eligible")
    short = samples.window_start < "2020-01"
    reasons = reasons.mask(eligible & short, "window_insufficient_history")
    reasons = reasons.mask(eligible & ~short & np.isnan(values).any(axis=1), "window_incomplete")
    samples["eligible"] = reasons.eq("")
    samples["exclusion_reason"] = reasons
    return samples


def predict_one(monthly, samples, row, model, params):
    """Fit one series at one origin using only currently observable data.

    ``row`` accepts a dict or pandas Series from ``prepare_samples``. XGBoost
    learns direct horizon-specific targets; ARIMA forecasts along the complete
    calendar, with incomplete observations supplied as NaN to state-space fitting.
    Failures propagate, rather than silently substituting a last-value forecast.
    """
    row = dict(row)
    if not row.get("eligible", False):
        raise ValueError("cannot predict an ineligible sample")
    _positive([row[name] for name in FEATURE_COLUMNS], "prediction features")
    origin = row["origin_month"]
    horizon = int(row["horizon_months"])
    if horizon not in (1, 2, 3) or str(pd.Period(origin, "M") + horizon) != row["target_month"]:
        raise ValueError("invalid prediction horizon")
    if row["split"] != split_for_month(origin) or row["split"] != split_for_month(row["target_month"]):
        raise ValueError("prediction crosses partition boundary")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        if model == "arima":
            from statsmodels.tsa.arima.model import ARIMA

            part = monthly[(monthly.series_id == row["series_id"]) & (monthly.month >= "2020-01")
                           & (monthly.month <= origin)].copy()
            if part.duplicated("month").any():
                raise ValueError("duplicate ARIMA history month")
            history_index = pd.period_range("2020-01", origin, freq="M")
            part = part.set_index("month").reindex(history_index.astype(str))
            history = pd.Series(part.price_mean.where(part.complete_month.eq(True)).to_numpy(float),
                                index=history_index)
            observed = history.dropna()
            if len(observed) < 12:
                raise ValueError("ARIMA requires at least 12 complete monthly observations")
            _positive(observed, "ARIMA training prices")
            order = tuple(params["order"])
            fit = ARIMA(history, order=order, trend="n" if order[1] > 0 else "c").fit(
                method_kwargs={"maxiter": 200})
            if not fit.mle_retvals.get("converged", False):
                raise ValueError("ARIMA fit did not converge")
            forecast = np.asarray(fit.forecast(steps=horizon), dtype=float)
            _positive(forecast, "ARIMA forecasts")
            prediction = float(forecast[-1])
            diagnostic = dict(train_n=len(observed), train_end_month=str(observed.index[-1]),
                              train_start_month=str(observed.index[0]), history_months=len(history))
        elif model == "xgboost":
            from xgboost import XGBRegressor

            _require(samples, KEY_COLUMNS + FEATURE_COLUMNS + ["eligible", "actual"], "samples")
            if samples.duplicated(KEY_COLUMNS).any():
                raise ValueError("duplicate XGBoost training sample")
            train = samples[samples.eligible & (samples.series_id == row["series_id"])
                            & (samples.horizon_months == horizon) & (samples.target_month <= origin)
                            & (samples.origin_month < origin)].sort_values(["origin_month", "target_month"])
            if len(train) < 12:
                raise ValueError("XGBoost requires at least 12 observable training samples")
            _positive(train[FEATURE_COLUMNS], "XGBoost training features")
            _positive(train.actual, "XGBoost training labels")
            estimator = XGBRegressor(objective="reg:squarederror", learning_rate=0.05,
                random_state=20261110, n_jobs=1, tree_method="hist", subsample=1.0, colsample_bytree=1.0,
                max_depth=params["max_depth"], n_estimators=params["n_estimators"])
            estimator.fit(train[FEATURE_COLUMNS], train.actual)
            prediction = float(estimator.predict(pd.DataFrame([{key: row[key] for key in FEATURE_COLUMNS}]))[0])
            diagnostic = dict(train_n=len(train), train_end_month=train.target_month.max(),
                              train_start_month=train.target_month.min(),
                              train_origin_end_month=train.origin_month.max(),
                              train_target_end_month=train.target_month.max())
        else:
            raise ValueError(f"unknown monthly model: {model}")
    _positive([prediction], "model prediction")
    return dict(prediction=prediction, **diagnostic,
                warnings=" | ".join(dict.fromkeys(f"{type(w.message).__name__}: {w.message}" for w in caught)))


def _metrics(frame):
    actual, predicted, origin = (frame[name].to_numpy(float) for name in ("actual", "prediction", "origin_price"))
    error = np.abs(actual - predicted)
    delta = actual - origin
    forecast_delta = predicted - origin
    changed = np.abs(delta) > TOLERANCE
    direction = lambda values: np.where(values > TOLERANCE, 1, np.where(values < -TOLERANCE, -1, 0))
    naive_mae = float(np.mean(np.abs(delta)))
    mae = float(error.mean())
    squared_total = float(np.sum((actual - actual.mean()) ** 2))
    return dict(n=len(frame), mae=mae, rmse=float(np.sqrt(np.mean(error ** 2))),
                mape_pct=float(np.mean(error / actual) * 100),
                smape_pct=float(np.mean(200 * error / (actual + predicted))),
                changed_n=int(changed.sum()), changed_mae=float(error[changed].mean()) if changed.any() else None,
                naive_mae=naive_mae, mae_improvement_pct=100 * (1 - mae / naive_mae) if naive_mae else None,
                direction_accuracy_pct=float(np.mean(direction(delta) == direction(forecast_delta)) * 100),
                actual_up_n=int((delta > TOLERANCE).sum()), actual_flat_n=int((~changed).sum()),
                actual_down_n=int((delta < -TOLERANCE).sum()),
                r2=float(1 - np.sum(error ** 2) / squared_total) if squared_total > TOLERANCE ** 2 else None)


def evaluate_predictions(predictions):
    """Score only identical model keys and labels; report R² per series only."""
    _require(predictions, ["model"] + KEY_COLUMNS + IDENTITY + ["actual", "origin_price", "prediction"], "predictions")
    if predictions.duplicated(["model"] + KEY_COLUMNS).any():
        raise ValueError("duplicate model/sample key")
    if predictions[["model"] + KEY_COLUMNS].isna().any().any():
        raise ValueError("missing prediction model/sample key")
    _identity(predictions, "predictions")
    for column in ("actual", "origin_price", "prediction"):
        _positive(predictions[column], column)
    models = sorted(predictions.model.unique())
    reference = None
    for model in models:
        part = predictions[predictions.model == model].set_index(KEY_COLUMNS).sort_index()
        if reference is None:
            reference = part
        elif not part.index.equals(reference.index):
            raise ValueError("models must have identical common sample keys in every split/horizon")
        elif not np.array_equal(part[["actual", "origin_price"]].to_numpy(float),
                                reference[["actual", "origin_price"]].to_numpy(float)):
            raise ValueError("models disagree on actual or origin_price")
    by_series_rows = []
    for (model, series_id, split, horizon), part in predictions.groupby(
            ["model", "series_id", "split", "horizon_months"], sort=True):
        by_series_rows.append(dict(part.iloc[0][IDENTITY], model=model, split=split,
                                   horizon_months=horizon, **_metrics(part)))
    by_series = pd.DataFrame(by_series_rows)
    summary_rows = []
    for (model, split, horizon), part in predictions.groupby(["model", "split", "horizon_months"], sort=True):
        per_series = by_series[(by_series.model == model) & (by_series.split == split)
                               & (by_series.horizon_months == horizon)]
        metrics = _metrics(part)
        metrics.pop("r2")
        summary_rows.append(dict(model=model, split=split, horizon_months=horizon,
            evaluated_series=len(per_series), **metrics,
            **{f"macro_{key}": float(per_series[key].mean()) for key in ("mae", "mape_pct", "smape_pct")}))
    return pd.DataFrame(summary_rows), by_series
