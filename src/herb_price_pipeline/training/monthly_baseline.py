"""Calendar-month coverage and retrospective last-value evaluation."""

from decimal import Decimal

import numpy as np
import pandas as pd

from herb_price_pipeline.api.pricing import ObservationPoint, monthly_means
from herb_price_pipeline.training.metrics import score


IDENTITY = ["series_id", "source", "herb", "market", "origin", "specification", "unit", "unit_status"]
TOLERANCE = 1e-8
SPLITS = ("train", "validation", "test")


def split_for_month(month):
    year = pd.Period(month, freq="M").year
    if year <= 2024:
        return "train"
    if year == 2025:
        return "validation"
    return "test"


def aggregate_monthly(daily, as_of):
    daily = daily.copy()
    daily["quote_date"] = pd.to_datetime(daily.quote_date)
    daily["price"] = pd.to_numeric(daily.price, errors="raise")
    if daily.duplicated(["series_id", "quote_date"]).any():
        raise ValueError("duplicate daily series/date key")
    if daily.empty or not np.isfinite(daily.price).all() or (daily.price <= 0).any():
        raise ValueError("expected nonempty positive finite prices")
    end = pd.Timestamp(as_of).to_period("M")
    # An as-of date is a cutoff, even when a supplied snapshot contains later rows.
    daily = daily[(daily.quote_date >= "2020-01-01") & (daily.quote_date <= pd.Timestamp(as_of))]
    if daily.empty:
        raise ValueError("no observations within the research period")
    calendar = pd.period_range("2020-01", end, freq="M")
    frames = []
    for series_id, part in daily.groupby("series_id", sort=True):
        identities = part[IDENTITY].fillna("").drop_duplicates()
        if len(identities) != 1:
            raise ValueError(f"identity changed within series {series_id}")
        part = part.sort_values("quote_date")
        points = [ObservationPoint(row.quote_date.date(), Decimal(str(row.price)))
                  for row in part.itertuples(index=False)]
        means = {pd.Period(point.quote_date, freq="M"): float(point.price)
                 for point in monthly_means(points)}
        stats = part.groupby(part.quote_date.dt.to_period("M")).agg(
            observed_days=("quote_date", "size"), first_observation=("quote_date", "min"),
            last_observation=("quote_date", "max"), price_min=("price", "min"),
            price_max=("price", "max"), price_last=("price", "last"),
        ).reindex(calendar)
        stats["price_mean"] = pd.Series(means)
        stats["observed_days"] = stats.observed_days.fillna(0).astype(int)
        stats["calendar_days"] = calendar.days_in_month
        stats["coverage_ratio"] = stats.observed_days / stats.calendar_days
        stats["month_closed"] = calendar < end
        stats["complete_month"] = stats.month_closed & (stats.observed_days == stats.calendar_days)
        stats["month"] = calendar.astype(str)
        stats["split"] = [split_for_month(month) for month in calendar]
        for field in IDENTITY:
            stats[field] = identities.iloc[0][field]
        frames.append(stats.reset_index(drop=True))
    return pd.concat(frames, ignore_index=True)


def coverage_table(monthly, selected_count=8):
    rows = []
    for _, part in monthly.groupby("series_id", sort=True):
        part = part.sort_values("month")
        observed = part[part.observed_days > 0]
        train = part[part.split == "train"]
        adjacent = train.complete_month & train.complete_month.shift(1, fill_value=False)
        changed = (train.price_mean - train.price_mean.shift(1)).abs() > TOLERANCE
        row = part.iloc[0][IDENTITY].to_dict()
        row.update(first_month=observed.month.min(), last_month=observed.month.max(),
                   observed_months=len(observed), missing_months=int((part.observed_days == 0).sum()),
                   complete_months=int(part.complete_month.sum()),
                   incomplete_observed_months=int(((part.observed_days > 0) & ~part.complete_month).sum()),
                   daily_observations=int(part.observed_days.sum()),
                   train_month_changes=int((adjacent & changed).sum()))
        for split in SPLITS:
            subset = part[part.split == split]
            row[f"{split}_complete_months"] = int(subset.complete_month.sum())
            row[f"{split}_missing_months"] = int((subset.observed_days == 0).sum())
        rows.append(row)
    coverage = pd.DataFrame(rows)
    coverage["candidate_eligible"] = (coverage.train_complete_months >= 48) & (coverage.train_month_changes >= 12)
    ranked = coverage[coverage.candidate_eligible].sort_values(
        ["train_complete_months", "train_month_changes", "series_id"], ascending=[False, False, True]
    ).drop_duplicates("herb").head(selected_count)
    rank = {series_id: index + 1 for index, series_id in enumerate(ranked.series_id)}
    coverage["selection_rank"] = coverage.series_id.map(rank).astype("Int64")
    coverage["selected"] = coverage.series_id.isin(rank)
    return coverage


def build_pairs(monthly, *, horizons=(1, 3)):
    if not horizons or len(set(horizons)) != len(horizons) or not set(horizons) <= {1, 2, 3}:
        raise ValueError("expected distinct calendar horizons in 1..3")
    # Each calendar computation is shared across series with the same origin.
    dates, offsets = {}, {}
    for month in monthly.month.unique():
        period = pd.Period(month, freq="M")
        dates[month] = str(period.end_time.date()), str((period + 1).start_time.date())
        for horizon in horizons:
            target = period + horizon
            offsets[month, horizon] = str(target), split_for_month(target)
    rows = []
    for _, part in monthly.groupby("series_id", sort=True):
        targets = {row.month: row for row in part.itertuples(index=False)}
        if len(targets) != len(part):
            raise ValueError("duplicate monthly series/month key")
        for origin in targets.values():
            month_end, forecast_date = dates[origin.month]
            for horizon in horizons:
                target_month, target_split = offsets[origin.month, horizon]
                reason = ""
                target = None
                if not origin.complete_month:
                    reason = "origin_incomplete"
                elif target_month not in targets:
                    reason = "target_out_of_range"
                else:
                    target = targets[target_month]
                    if target_split != origin.split:
                        reason = "split_boundary"
                    elif not target.complete_month:
                        reason = "target_incomplete"
                row = {field: getattr(origin, field) for field in IDENTITY}
                row.update(origin_month=origin.month, target_month=target_month,
                           origin_month_end=month_end, forecast_origin_date=forecast_date,
                           split=origin.split, horizon_months=horizon,
                           prediction=origin.price_mean,
                           actual=target.price_mean if target is not None else np.nan,
                           eligible=not reason, exclusion_reason=reason)
                rows.append(row)
    return pd.DataFrame(rows)


def summarize(frame):
    actual = frame.actual.to_numpy(dtype=float)
    prediction = frame.prediction.to_numpy(dtype=float)
    result = score(actual, prediction, prediction)
    result.update(mape_pct=None, r2=None, direction_accuracy_pct=None,
                  actual_up_n=0, actual_flat_n=0, actual_down_n=0)
    if not len(actual):
        return result
    delta = actual - prediction
    changed = np.abs(delta) > TOLERANCE
    squared_total = float(np.sum((actual - actual.mean()) ** 2))
    result.update(
        changed_n=int(changed.sum()),
        changed_mae=float(np.abs(delta[changed]).mean()) if changed.any() else None,
        mape_pct=float(np.mean(np.abs(delta) / actual) * 100),
        r2=float(1 - np.sum(delta ** 2) / squared_total) if squared_total > TOLERANCE ** 2 else None,
        direction_accuracy_pct=float(np.mean(~changed) * 100),
        actual_up_n=int((delta > TOLERANCE).sum()), actual_flat_n=int((~changed).sum()),
        actual_down_n=int((delta < -TOLERANCE).sum()),
    )
    return result


def evaluate_pairs(pairs, coverage):
    selected_ids = set(coverage.loc[coverage.selected, "series_id"])
    valid = pairs[pairs.eligible]
    series_rows = []
    for identity in coverage.itertuples(index=False):
        part = valid[valid.series_id == identity.series_id]
        for split in SPLITS:
            for horizon in (1, 3):
                subset = part[(part.split == split) & (part.horizon_months == horizon)]
                row = {field: getattr(identity, field) for field in IDENTITY}
                row.update(split=split, horizon_months=horizon, selected=identity.selected, **summarize(subset))
                series_rows.append(row)
    by_series = pd.DataFrame(series_rows)
    rows = []
    for scope, identifiers in (("all_series", set(coverage.series_id)), ("selected_8", selected_ids)):
        for split in SPLITS:
            for horizon in (1, 3):
                subset = valid[valid.series_id.isin(identifiers) & (valid.split == split) & (valid.horizon_months == horizon)]
                per_series = by_series[by_series.series_id.isin(identifiers) & (by_series.split == split)
                                       & (by_series.horizon_months == horizon) & (by_series.n > 0)]
                metrics = summarize(subset)
                # Pooling price levels across different herbs makes R² misleading.
                metrics.pop("r2")
                row = dict(scope=scope, split=split, horizon_months=horizon,
                           evaluated_series=len(per_series), **metrics)
                for metric in ("mae", "mape_pct", "smape_pct"):
                    row[f"macro_{metric}"] = float(per_series[metric].mean()) if len(per_series) else None
                rows.append(row)
    return pd.DataFrame(rows), by_series
