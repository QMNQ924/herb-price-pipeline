"""Choose one conservative monthly forecast per horizon using 2025 labels only.

All history is a revised retrospective snapshot. Calendar cutoffs constrain
model inputs but cannot establish when historical prices were first published.
"""
import numpy as np
import pandas as pd

from .monthly_baseline import IDENTITY, TOLERANCE
from .monthly_models import _bools, _identity, _months, _positive, _require

HORIZONS = (1, 2, 3)
ORDERS = {"arima_110": (1, 1, 0), "arima_011": (0, 1, 1), "arima_100": (1, 0, 0)}
BASE = ("last_value", 0.)
GRID = (BASE,) + tuple((name, weight) for name in (*ORDERS, "momentum")
                       for weight in (0.25, 0.5, 0.75, 1.))


def arima(history, order, steps):
    from statsmodels.tsa.arima.model import ARIMA

    fit = ARIMA(history, order=order, trend="n" if order[1] else "c").fit(method_kwargs={"maxiter": 200})
    if not fit.mle_retvals.get("converged", False):
        raise ValueError(f"ARIMA did not converge for {order} at {history.index[-1]}")
    return np.asarray(fit.forecast(steps=steps), dtype=float)


def _panel(calendar, end):
    _require(calendar, IDENTITY + ["month", "complete_month", "price_mean"], "calendar")
    _identity(calendar, "calendar")
    _months(calendar.month, "month")
    complete = _bools(calendar.complete_month, "complete_month")
    _positive(calendar.loc[complete, "price_mean"], "closed prices")
    months = pd.period_range("2020-01", end, freq="M")
    for _, part in calendar.assign(complete_month=complete).groupby("series_id", sort=True):
        part = part.sort_values("month")
        if part.month.tolist() != months.astype(str).tolist():
            raise ValueError(f"calendar coverage must be unique and continuous through {end}")
        prices = part.price_mean.where(part.complete_month).to_numpy(float)
        yield part.iloc[0][IDENTITY].to_dict(), pd.Series(prices, index=months)


def _predictions(history, options):
    """Fit each distinct order once per origin, never using the target labels."""
    if len(history) < 12 or history.iloc[-12:].isna().any():
        raise ValueError("incomplete input window")
    base = float(history.iloc[-1])
    curves = {"last_value": np.full(3, base), "momentum": np.full(3, base + (base - history.iloc[-2]))}
    for h, candidates in options.items():
        for name, weight in candidates:
            if (name, weight) not in GRID:
                raise ValueError("unsupported monthly selector configuration")
            if name not in curves:
                steps = max(k for k, values in options.items() if any(n == name for n, _ in values))
                curves[name] = arima(history, ORDERS[name], steps)
                _positive(curves[name], "ARIMA price")
            prediction = (1 - weight) * base + weight * float(curves[name][h - 1])
            _positive([prediction], "selected prediction")
            yield dict(origin_month=str(history.index[-1]), target_month=str(history.index[-1] + h),
                       horizon=h, model=name, weight=weight, baseline=base, prediction=prediction,
                       train_end=str(history.index[-1]), observed_months=int(history.count()))


def _rolling(calendar, year, end, options):
    rows = []
    for identity, prices in _panel(calendar, end):
        for i, month in enumerate(prices.index):
            if month.year != year or i == len(prices) - 1:
                continue
            available = {h: options[h] for h in HORIZONS if i + h < len(prices)}
            for point in _predictions(prices.iloc[:i + 1], available):
                value = float(prices.iloc[i + point["horizon"]])
                _positive([value], "target price")
                rows.append(dict(identity, **point, actual=value))
    return pd.DataFrame(rows)


def metrics(rows):
    actual, baseline, prediction = (rows[k].to_numpy(float) for k in ("actual", "baseline", "prediction"))
    if not len(rows):
        raise ValueError("empty comparison")
    _positive([actual, baseline, prediction], "comparison values")
    error = np.abs(prediction - actual)
    naive = np.abs(baseline - actual)
    changed = naive > TOLERANCE
    return dict(n=len(rows), mae=float(error.mean()), baseline_mae=float(naive.mean()),
                reduction_pct=float(100 * (1 - error.mean() / naive.mean())) if naive.sum() else None,
                changed_n=int(changed.sum()), changed_mae=float(error[changed].mean()) if changed.any() else None,
                baseline_changed_mae=float(naive[changed].mean()) if changed.any() else None,
                flat_mae=float(error[~changed].mean()) if (~changed).any() else None,
                mape_pct=float(100 * (error / actual).mean()), baseline_mape_pct=float(100 * (naive / actual).mean()))


def select(calendar):
    """Reject the entire grid if a candidate fails or loses any paired row."""
    if (calendar.month > "2025-12").any():
        raise ValueError("selection requires a calendar capped at 2025-12")
    rows = _rolling(calendar, 2025, "2025-12", {h: GRID for h in HORIZONS})
    choices, scores, chosen = {}, [], []
    for h, group in rows.groupby("horizon"):
        ranked = []
        for (name, weight), part in group.groupby(["model", "weight"]):
            if len(part) != (12 - h) * calendar.series_id.nunique():
                raise ValueError("incomplete validation coverage")
            summary = metrics(part)
            scores.append(dict(horizon=h, model=name, weight=weight, **summary))
            ranked.append((summary["mae"], weight, name))
        # Prefer smaller departures from the baseline in an exact tie.
        _, weight, name = min(ranked)
        choices[h] = (name, weight)
        chosen.append(group[(group.model == name) & (group.weight == weight)])
    return choices, pd.DataFrame(scores), pd.concat(chosen, ignore_index=True)


def replay(calendar, choices):
    """Replay the complete 2026 origin/target pairs in the November freeze."""
    return _rolling(calendar, 2026, "2026-11", {h: [choices[h]] for h in HORIZONS})


def pending(calendar, choices, today):
    """Produce unscored forecasts only for target months that have not begun."""
    latest = pd.Period(calendar.month.max(), freq="M")
    current = pd.Period(today, freq="M")
    if latest >= current:
        raise ValueError("origin must be a closed month")
    options = {h: [choices[h]] for h in HORIZONS if latest + h > current}
    rows = [dict(identity, **point) for identity, prices in _panel(calendar, latest)
            for point in _predictions(prices, options)]
    return pd.DataFrame(rows)


CLOSE_GRID = (("close_gap", 0.),) + tuple((signal, factor) for signal in ("close_gap", "move14")
                                          for factor in (-1., -.5, -.25, .25, .5, 1.))


def daily_closes(calendar, quotes):
    """Reconcile each closed month's daily prices before using its last observation."""
    _require(calendar, IDENTITY + ["month", "price_mean", "complete_month"], "calendar")
    _require(quotes, IDENTITY + ["quote_date", "price"], "quotes")
    _months(calendar.month, "month")
    if not _bools(calendar.complete_month, "month status").all():
        raise ValueError("incomplete reference month")
    used = quotes[quotes.series_id.isin(calendar.series_id)
                  & quotes.quote_date.str[:7].isin(calendar.month)].copy()
    if not _identity(calendar, "monthly").equals(_identity(used, "daily")):
        raise ValueError("daily and monthly series identity differs")
    dates = pd.to_datetime(used.quote_date, format="%Y-%m-%d")
    if not used.quote_date.eq(dates.dt.strftime("%Y-%m-%d")).all() or used.duplicated(["series_id", "quote_date"]).any():
        raise ValueError("invalid or duplicate day")
    _positive(used.price, "daily prices")
    keys = ["series_id", "month"]
    used["month"] = dates.dt.strftime("%Y-%m")
    used = used.sort_values(["series_id", "quote_date"])
    grouped = used.groupby(keys)
    used["lag14"] = grouped.price.shift(14)
    stats = used.groupby(keys).agg(days=("price", "size"), mean=("price", "mean"), close=("price", "last"),
                                   closing_date=("quote_date", "last"), prev=("lag14", "last")).reset_index()
    stats = stats.merge(calendar[keys + ["price_mean"]], on=keys, how="outer", validate="1:1")
    months = pd.PeriodIndex(stats.month, freq="M")
    if not stats.days.eq(months.days_in_month).all() or not stats.closing_date.eq(months.end_time.strftime("%Y-%m-%d")).all():
        raise ValueError("incomplete daily month or missing closing date")
    stats["mean_diff"] = (stats["mean"] - stats.price_mean).abs()
    if not np.isfinite(stats.mean_diff).all() or stats.mean_diff.max() > TOLERANCE:
        raise ValueError("daily mean does not match frozen monthly price")
    stats["close_gap"] = stats.close - stats.price_mean
    stats["move14"] = stats.close - stats.prev
    return stats.rename(columns={"month": "origin_month"})


def with_close(rows, closes):
    data = rows.rename(columns={"baseline": "month_mean", "prediction": "selector_prediction",
                                "model": "selector_model", "weight": "selector_weight"})
    data = data.merge(closes, on=["series_id", "origin_month"], how="left", validate="m:1")
    if not np.allclose(data.month_mean, data.price_mean, rtol=0, atol=TOLERANCE):
        raise ValueError("missing closing quote or mismatched origin")
    return data.rename(columns={"close": "baseline"})


def select_close(validation):
    """Use the same 2025 cohort for every correction to the latest daily price."""
    if not (validation.origin_month.str.startswith("2025-") & validation.target_month.str.startswith("2025-")).all():
        raise ValueError("daily correction selection only accepts 2025")
    choices, scores = {}, []
    for h in HORIZONS:
        rows = validation[validation.horizon == h]
        ranked = []
        for signal, factor in CLOSE_GRID:
            summary = metrics(rows.assign(prediction=rows.baseline + factor * rows[signal]))
            ranked.append((summary["mae"], abs(factor), signal, factor))
            scores.append(dict(horizon=h, signal=signal, factor=factor, **summary))
        _, _, signal, factor = min(ranked)
        choices[h] = (signal, factor)
    return choices, pd.DataFrame(scores)


def predict_close(rows, choices):
    """Apply a frozen correction without consulting any label."""
    result = rows.copy()
    corrections = [choices[h] for h in rows.horizon]
    if any(pair not in CLOSE_GRID for pair in corrections):
        raise ValueError("unsupported close correction")
    result["signal"] = [s for s, _ in corrections]
    result["factor"] = [f for _, f in corrections]
    change = np.where(result.signal == "move14", result.move14, result.close_gap)
    result["prediction"] = result.baseline + result.factor * change
    _positive(result.prediction, "daily correction")
    return result
