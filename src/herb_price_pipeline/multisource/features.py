"""Related-source features with explicit historical availability assumptions."""
from __future__ import annotations

import numpy as np
import pandas as pd

SOURCES = ("yt1998", "kmzyw")
AVAILABILITY_MODES = ("strict", "retrospective_next_day")
MAX_QUOTE_AGE_DAYS = 7
FIELDS = ("return_1w", "return_4w", "quote_age_days", "missing")
TIMEZONE = "Asia/Shanghai"


def _publication(value: str, quote_day: pd.Timestamp) -> pd.Timestamp:
    try:
        stamp = pd.Timestamp(value)
    except (ValueError, TypeError) as exc:
        raise ValueError("verified known_from must be a timezone-aware timestamp") from exc
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError("verified known_from must be a timezone-aware timestamp")
    stamp = stamp.tz_convert(TIMEZONE)
    if stamp < quote_day:
        raise ValueError("known_from cannot precede quote_date")
    return stamp


def enrich_features(base_frame: pd.DataFrame, quotes: pd.DataFrame,
                    availability_mode: str = "strict") -> tuple[pd.DataFrame, list[str], dict]:
    """Add dimensionless within-series changes; never modify targets or identities.

    A forecast origin is the end of its Shanghai-local ``week_end`` day.
    Each lag uses the last quote available at that historical origin, with a
    seven-day age limit independently applied to the current and lag quotes.
    Unknown publication times remain unknown in the source data.
    """
    if availability_mode not in AVAILABILITY_MODES:
        raise ValueError(f"unsupported availability_mode: {availability_mode}")
    required = {"source", "series_id", "herb", "market", "origin", "specification", "frequency",
                "quote_date", "price", "unit", "unit_status", "availability_status", "known_from"}
    if missing := required.difference(quotes.columns):
        raise ValueError(f"quotes are missing columns: {sorted(missing)}")
    if not {"herb", "week_end"}.issubset(base_frame.columns):
        raise ValueError("base_frame requires herb and week_end")
    names = [f"ms_{source}_{field}" for source in SOURCES for field in FIELDS]
    if set(names).intersection(base_frame.columns):
        raise ValueError("base_frame already contains multisource feature columns")
    result = base_frame.copy(deep=True)
    for name in names:
        result[name] = 1.0 if name.endswith("_missing") else np.nan
    rows = quotes.copy(deep=True)
    if not rows.source.isin(SOURCES).all() or not rows.frequency.isin(["daily", "monthly"]).all():
        raise ValueError("unsupported source or frequency")
    audit = dict(availability_mode=availability_mode, timezone=TIMEZONE,
                 forecast_cutoff="week_end local day end", max_quote_age_days=MAX_QUOTE_AGE_DAYS,
                 excluded_monthly=int(rows.frequency.eq("monthly").sum()),
                 excluded_unknown_availability=0, assumed_next_day_rows=0,
                 historical_snapshot=True, historical_revisions_verified=False,
                 absolute_price_comparability_verified=False,
                 publication_assumption=("unknown publication excluded" if availability_mode == "strict"
                                         else "unknown publication assumed available at next Shanghai-local day 00:00; not real known_from"))
    rows = rows.loc[rows.frequency.eq("daily")].copy()
    if rows.empty:
        audit["coverage_rows"] = {source: 0 for source in SOURCES}
        return result, names, audit
    if rows.market.eq("").any():
        raise ValueError("daily quotes require market identity")
    if (rows.groupby(["source", "herb"]).series_id.nunique() > 1).any():
        raise ValueError("only one daily series per source and herb is allowed")
    for _, part in rows.groupby(["source", "series_id"]):
        if any(part[column].nunique(dropna=False) != 1 for column in
               ("herb", "market", "origin", "specification", "unit", "unit_status")):
            raise ValueError("source series identity or unit changes within batch")
    try:
        rows["_price"] = pd.to_numeric(rows.price, errors="raise").astype(float)
    except (ValueError, TypeError) as exc:
        raise ValueError("quote prices must be positive finite numbers") from exc
    if not (np.isfinite(rows._price) & rows._price.gt(0)).all():
        raise ValueError("quote prices must be positive finite numbers")
    if not rows.quote_date.astype(str).str.fullmatch(r"\d{4}-\d{2}-\d{2}").all():
        raise ValueError("quote_date must use YYYY-MM-DD")
    rows["_day"] = pd.to_datetime(rows.quote_date, format="%Y-%m-%d", errors="raise").dt.tz_localize(TIMEZONE)
    if not rows.availability_status.isin(["verified", "unknown"]).all():
        raise ValueError("unsupported availability_status")
    available, keep = [], []
    for row in rows.itertuples(index=False):
        # itertuples renames underscore columns, so use the original quote_date.
        day = pd.Timestamp(row.quote_date, tz=TIMEZONE)
        if row.availability_status == "verified":
            available.append(_publication(row.known_from, day))
            keep.append(True)
        elif availability_mode == "retrospective_next_day":
            available.append(day + pd.Timedelta(days=1))
            keep.append(True)
            audit["assumed_next_day_rows"] += 1
        else:
            available.append(pd.NaT)
            keep.append(False)
            audit["excluded_unknown_availability"] += 1
    rows["_available"] = available
    rows = rows.loc[keep].copy()
    if (rows.groupby(["source", "series_id", "quote_date"])._price.nunique() > 1).any():
        raise ValueError("conflicting same-day source quotes")
    rows = rows.drop_duplicates(["source", "series_id", "quote_date"])
    weeks = pd.to_datetime(base_frame.week_end, errors="raise")
    if weeks.isna().any() or weeks.dt.tz is not None or weeks.ne(weeks.dt.normalize()).any():
        raise ValueError("week_end must contain timezone-naive dates")
    # Work positionally to preserve the caller's index and row order.
    for (source, herb), part in rows.groupby(["source", "herb"], sort=False):
        part = part.sort_values("_day")
        day_ns = np.array([value.value for value in part._day], dtype=np.int64)
        available_ns = np.array([value.value for value in part._available], dtype=np.int64)
        prices = part._price.to_numpy()

        def value_at(origin):
            day = origin.tz_localize(TIMEZONE)
            cutoff = day + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
            indices = np.flatnonzero((day_ns <= day.value) & (available_ns <= cutoff.value))
            if not len(indices):
                return None
            i = indices[-1]
            age = (day.value - day_ns[i]) // pd.Timedelta(days=1).value
            return (prices[i], float(age)) if age <= MAX_QUOTE_AGE_DAYS else None

        for position in np.flatnonzero(base_frame.herb.eq(herb).to_numpy()):
            origin = weeks.iloc[position]
            current = value_at(origin)
            if current is None:
                continue
            result.iat[position, result.columns.get_loc(f"ms_{source}_missing")] = 0.0
            result.iat[position, result.columns.get_loc(f"ms_{source}_quote_age_days")] = current[1]
            for lag in (1, 4):
                previous = value_at(origin - pd.Timedelta(weeks=lag))
                if previous is not None:
                    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
                        change = current[0] / previous[0] - 1
                    if not np.isfinite(change):
                        raise ValueError("source return must be finite")
                    result.iat[position, result.columns.get_loc(f"ms_{source}_return_{lag}w")] = change
    audit["coverage_rows"] = {source: int(result[f"ms_{source}_missing"].eq(0).sum()) for source in SOURCES}
    return result, names, audit
