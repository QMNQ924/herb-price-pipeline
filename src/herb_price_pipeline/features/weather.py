from __future__ import annotations

import math
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

import numpy as np
import pandas as pd

from herb_price_pipeline.external.models import AreaMapping, ProductionArea
from herb_price_pipeline.features.weekly_panel import WeeklyPanel
from herb_price_pipeline.external.weather_quality import (
    WEATHER_VALUE_BOUNDS,
    temperature_order_is_invalid,
)


DAILY_WEATHER_FIELDS = (
    "temperature_mean_c",
    "temperature_max_c",
    "temperature_min_c",
    "precipitation_mm",
    "relative_humidity_pct",
    "wind_speed_m_s",
    "solar_radiation_kwh_m2_day",
)

WEEKLY_WEATHER_FEATURES = (
    *DAILY_WEATHER_FIELDS,
    "rain_day_count",
    "trailing_dry_day_count",
    "temperature_mean_c_anomaly_4w",
    "precipitation_mm_anomaly_4w",
    "temperature_mean_c_anomaly_climatology",
    "precipitation_mm_anomaly_climatology",
)

_WEEKLY_AUDIT_FIELDS = ("weather_observed_day_count", "weather_week_complete")
_WEEKLY_COLUMNS = ("area_id", "week_end", *_WEEKLY_AUDIT_FIELDS, *WEEKLY_WEATHER_FEATURES)


def _text_identity(value: Any, field: str, row_number: int) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"row {row_number} {field} must be non-empty text without whitespace")
    if any(unicodedata.category(character).startswith("C") for character in value):
        raise ValueError(f"row {row_number} {field} contains a control character")
    return value


def _calendar_date(value: Any, field: str, row_number: int) -> pd.Timestamp:
    parsed: date
    if isinstance(value, pd.Timestamp):
        if pd.isna(value) or value.tzinfo is not None or value != value.normalize():
            raise ValueError(f"row {row_number} {field} must be an unzoned calendar date")
        parsed = value.date()
    elif isinstance(value, datetime):
        if value.tzinfo is not None or value.time() != datetime.min.time():
            raise ValueError(f"row {row_number} {field} must be an unzoned calendar date")
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"row {row_number} {field} is invalid") from exc
        if value != parsed.isoformat():
            raise ValueError(f"row {row_number} {field} must use YYYY-MM-DD")
    else:
        raise ValueError(f"row {row_number} {field} is invalid")
    return pd.Timestamp(parsed)


def _optional_number(value: Any, field: str, row_number: int) -> float:
    if value is None or pd.isna(value):
        return math.nan
    if isinstance(value, (bool, np.bool_)) or not isinstance(
        value, (int, float, np.integer, np.floating, Decimal)
    ):
        raise ValueError(f"row {row_number} {field} must be numeric or missing")
    try:
        decimal = Decimal(str(value))
        result = float(decimal)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(f"row {row_number} {field} must be finite") from exc
    if not decimal.is_finite() or not math.isfinite(result):
        raise ValueError(f"row {row_number} {field} must be finite")
    return result


def _validate_text_column(values: pd.Series) -> None:
    seen: set[str] = set()
    for row_number, value in enumerate(values, 2):
        if not isinstance(value, str) or value not in seen:
            seen.add(_text_identity(value, values.name, row_number))


def _normalize_dates(values: pd.Series) -> pd.Series:
    if values.dtype == np.dtype("datetime64[ns]"):
        invalid = values.ne(values.dt.normalize())
        if invalid.any():
            raise ValueError(
                f"row {invalid.idxmax() + 2} {values.name} must be an unzoned calendar date"
            )
        dates = values
    else:
        dates = pd.Series(pd.to_datetime([
            _calendar_date(value, values.name, i) for i, value in enumerate(values, 2)
        ]), index=values.index)
    if values.name == "week_end":
        invalid = dates.dt.weekday.ne(6)
        if invalid.any():
            raise ValueError(f"row {invalid.idxmax() + 2} week_end must be a Sunday")
    return dates


def _normalize_measurements(frame: pd.DataFrame, fields: tuple[str, ...]) -> None:
    for field in fields:
        values = frame[field]
        if values.dtype == np.dtype("float64"):
            invalid = np.isinf(values)
            if invalid.any():
                raise ValueError(f"row {invalid.idxmax() + 2} {field} must be finite")
        else:
            frame[field] = np.array([
                _optional_number(value, field, i) for i, value in enumerate(values.array, 2)
            ], dtype="float64")


def _normalize_daily_weather(daily_weather: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(daily_weather, pd.DataFrame):
        raise TypeError("daily_weather must be a pandas DataFrame")
    required = ("area_id", "weather_date", *DAILY_WEATHER_FIELDS)
    missing = [column for column in required if column not in daily_weather.columns]
    if missing:
        raise ValueError(f"daily weather is missing required columns: {missing}")
    result = daily_weather.loc[:, required].copy().reset_index(drop=True)
    _validate_text_column(result["area_id"])
    result["weather_date"] = _normalize_dates(result["weather_date"])
    _normalize_measurements(result, DAILY_WEATHER_FIELDS)
    for field, (lower, upper) in WEATHER_VALUE_BOUNDS.items():
        values = result[field]
        invalid = (values < lower) | (values > upper)
        if invalid.any():
            raise ValueError(
                f"row {invalid.idxmax() + 2} {field} must be between {lower} and {upper}"
            )
    temperatures = result[["temperature_min_c", "temperature_mean_c", "temperature_max_c"]]
    for row_number, row in enumerate(temperatures.itertuples(index=False, name=None), 2):
        if temperature_order_is_invalid(*(None if math.isnan(v) else v for v in row)):
            raise ValueError(f"row {row_number} has invalid temperature order")
    duplicated = result.duplicated(["area_id", "weather_date"], keep=False)
    if duplicated.any():
        duplicate = result.loc[duplicated, ["area_id", "weather_date"]].iloc[0]
        raise ValueError(
            "duplicate area_id/weather_date row: "
            f"{duplicate['area_id']} {duplicate['weather_date'].date().isoformat()}"
        )
    return result.sort_values(["area_id", "weather_date"], kind="stable").reset_index(drop=True)


def _daily_dry_streak(rows: pd.DataFrame) -> pd.Series:
    # A dry run is known only after a wet day in the current continuous,
    # observed segment. At a gap a wet first day is itself a valid reset.
    rain = rows["precipitation_mm"].to_numpy()
    days = rows["weather_date"].to_numpy(dtype="datetime64[D]").astype(np.int64)
    reset = np.isnan(rain) | np.r_[True, np.diff(days) != 1]
    positions = np.arange(len(rows))
    start = np.maximum.accumulate(np.where(reset, positions, 0))
    wet = np.maximum.accumulate(np.where(rain > 0, positions, -1))
    return pd.Series(np.where(wet >= start, positions - wet, np.nan), index=rows.index)


def _add_rolling_anomalies(observed: pd.DataFrame) -> pd.DataFrame:
    ordered = observed.sort_values(["area_id", "week_end"], kind="stable").reset_index(drop=True)
    panel = WeeklyPanel.for_frame(ordered, "area_id")
    if panel is not None:
        for field in ("temperature_mean_c", "precipitation_mm"):
            values = panel.values(ordered[field])
            previous = values.shift(1).rolling(4, min_periods=4).mean()
            ordered[f"{field}_anomaly_4w"] = ordered[field].to_numpy() - panel.observed(previous)
        return ordered
    pieces: list[pd.DataFrame] = []
    for _, rows in observed.groupby("area_id", sort=True, observed=True):
        rows = rows.sort_values("week_end", kind="stable").copy()
        calendar = rows.set_index("week_end").reindex(
            pd.date_range(rows["week_end"].min(), rows["week_end"].max(), freq="W-SUN")
        )
        for field in ("temperature_mean_c", "precipitation_mm"):
            baseline = calendar[field].shift(1).rolling(window=4, min_periods=4).mean()
            calendar[f"{field}_anomaly_4w"] = calendar[field] - baseline
        anomaly_columns = [
            "temperature_mean_c_anomaly_4w",
            "precipitation_mm_anomaly_4w",
        ]
        rows = rows.merge(
            calendar.loc[:, anomaly_columns].rename_axis("week_end").reset_index(),
            on="week_end",
            how="left",
            validate="one_to_one",
            sort=False,
        )
        pieces.append(rows)
    return pd.concat(pieces, ignore_index=True) if pieces else observed.copy()


def _add_historical_anomalies(observed: pd.DataFrame) -> pd.DataFrame:
    # The rolling stage returns unique Sundays in ascending order per area.
    # Earlier Sundays with the same ISO week must belong to earlier ISO years.
    result = observed.copy()
    iso_weeks = result["week_end"].dt.isocalendar().week.to_numpy()
    for field in ("temperature_mean_c", "precipitation_mm"):
        history: dict[tuple[str, int], list[float]] = {}
        anomaly = np.full(len(result), np.nan)
        rows = zip(result["area_id"], iso_weeks, result[field], strict=True)
        for index, (area_id, iso_week, value) in enumerate(rows):
            if math.isnan(value):
                continue
            prior = history.setdefault((area_id, iso_week), [])
            if prior:
                anomaly[index] = value - math.fsum(prior) / len(prior)
            prior.append(value)
        result[f"{field}_anomaly_climatology"] = anomaly
    return result


def _aggregate_observed_weeks(daily: pd.DataFrame) -> pd.DataFrame:
    # The input is sorted by area/date and has unique, normalized calendar
    # dates. Seven observations sharing a W-SUN key therefore span Mon-Sun.
    counts = daily.groupby(["area_id", "week_end"], sort=False, observed=True).size()
    weekly = counts.rename("weather_observed_day_count").reset_index()
    complete = counts.to_numpy() == 7
    weekly["weather_week_complete"] = complete
    full_days = np.repeat(complete, counts.to_numpy())

    def weeks(field: str) -> np.ndarray:
        return daily[field].to_numpy()[full_days].reshape(-1, 7)

    # Keep the original seven-day summation order and propagate missing
    # values independently for each field. GroupBy.mean would skip missing
    # days and can round differently from a seven-element Series.mean.
    operations = {
        "temperature_mean_c": np.mean,
        "temperature_max_c": np.max,
        "temperature_min_c": np.min,
        "relative_humidity_pct": np.mean,
        "wind_speed_m_s": np.mean,
        "solar_radiation_kwh_m2_day": np.mean,
    }
    for field, operation in operations.items():
        weekly[field] = np.nan
        weekly.loc[complete, field] = operation(weeks(field), axis=1)

    rain = weeks("precipitation_mm")
    known = ~np.isnan(rain).any(axis=1)
    weekly["precipitation_mm"] = weekly["rain_day_count"] = weekly["trailing_dry_day_count"] = np.nan
    weekly.loc[complete, "precipitation_mm"] = rain.sum(axis=1)
    weekly.loc[complete, "rain_day_count"] = np.where(known, (rain > 0).sum(axis=1), np.nan)
    weekly.loc[complete, "trailing_dry_day_count"] = np.where(known, weeks("_dry_streak")[:, -1], np.nan)
    return weekly


def build_weekly_weather(daily_weather: pd.DataFrame) -> pd.DataFrame:
    """Aggregate daily observations into observed W-SUN weeks without future leakage.

    The four-week anomaly is the current value minus the mean of the previous
    four exact calendar weeks. All four prior values are required. Missing
    calendar weeks remain gaps, so a long gap cannot pull an old observation
    into the baseline. The climatology anomaly compares an ISO week only with
    observations from earlier ISO years.
    """

    daily = _normalize_daily_weather(daily_weather)
    if daily.empty:
        result = pd.DataFrame(columns=_WEEKLY_COLUMNS)
        result["week_end"] = pd.to_datetime(result["week_end"])
        result["weather_observed_day_count"] = result["weather_observed_day_count"].astype("int64")
        result["weather_week_complete"] = result["weather_week_complete"].astype("bool")
        for column in WEEKLY_WEATHER_FEATURES:
            result[column] = result[column].astype("float64")
        return result
    dry_streak_parts = []
    for _, rows in daily.groupby("area_id", sort=True, observed=True):
        part = rows.copy()
        part["_dry_streak"] = _daily_dry_streak(part)
        dry_streak_parts.append(part)
    daily = pd.concat(dry_streak_parts, ignore_index=True)

    daily["week_end"] = daily["weather_date"] + pd.to_timedelta(
        6 - daily["weather_date"].dt.weekday, unit="D"
    )
    weekly = _aggregate_observed_weeks(daily)
    weekly = _add_rolling_anomalies(weekly)
    weekly = _add_historical_anomalies(weekly)
    weekly = weekly.loc[:, _WEEKLY_COLUMNS]
    weekly["weather_observed_day_count"] = weekly["weather_observed_day_count"].astype("int64")
    weekly["weather_week_complete"] = weekly["weather_week_complete"].astype("bool")
    for field in WEEKLY_WEATHER_FEATURES:
        weekly[field] = weekly[field].astype("float64")
    return weekly.sort_values(["area_id", "week_end"], kind="stable").reset_index(drop=True)


def _validate_price_rows(price_weekly: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(price_weekly, pd.DataFrame):
        raise TypeError("price_weekly must be a pandas DataFrame")
    required = ("series_id", "herb", "origin", "week_end")
    missing = [column for column in required if column not in price_weekly.columns]
    if missing:
        raise ValueError(f"price_weekly is missing required columns: {missing}")
    result = price_weekly.copy(deep=True).reset_index(drop=True)
    for field in ("series_id", "herb", "origin"):
        _validate_text_column(result[field])
    result["week_end"] = _normalize_dates(result["week_end"])
    if result.duplicated(["series_id", "week_end"], keep=False).any():
        raise ValueError("duplicate series_id/week_end row in price_weekly")
    return result


def _validate_area(area: ProductionArea, mapping_key: tuple[str, str]) -> None:
    if not isinstance(area, ProductionArea):
        raise TypeError(f"mapping {mapping_key!r} contains a non-ProductionArea value")
    _text_identity(area.area_id, "area_id", 0)
    if isinstance(area.weight, bool) or not math.isfinite(area.weight) or not 0 < area.weight <= 1:
        raise ValueError(f"mapping {mapping_key!r} contains an invalid area weight")


def _validate_mappings(
    mappings: Mapping[tuple[str, str], AreaMapping],
) -> dict[tuple[str, str], AreaMapping]:
    if not isinstance(mappings, Mapping):
        raise TypeError("mappings must be a mapping")
    result: dict[tuple[str, str], AreaMapping] = {}
    definitions: dict[str, ProductionArea] = {}
    for key, mapping in mappings.items():
        if not isinstance(key, tuple) or len(key) != 2 or not isinstance(mapping, AreaMapping):
            raise ValueError("invalid production-area mapping entry")
        if key != (mapping.herb, mapping.origin):
            raise ValueError(f"mapping key does not match mapping identity: {key!r}")
        if mapping.status not in {"resolved", "unresolved"}:
            raise ValueError(f"mapping {key!r} has an invalid status")
        if mapping.status == "unresolved":
            if mapping.areas:
                raise ValueError(f"unresolved mapping {key!r} must not contain areas")
        else:
            if not mapping.areas:
                raise ValueError(f"resolved mapping {key!r} has no areas")
            for area in mapping.areas:
                _validate_area(area, key)
                previous = definitions.get(area.area_id)
                if previous is not None and previous != area:
                    raise ValueError(f"conflicting definition for area_id {area.area_id!r}")
                definitions[area.area_id] = area
            if len({area.area_id for area in mapping.areas}) != len(mapping.areas):
                raise ValueError(f"mapping {key!r} contains duplicate area_id")
            if not math.isclose(math.fsum(area.weight for area in mapping.areas), 1.0, abs_tol=1e-9):
                raise ValueError(f"mapping {key!r} area weights must sum to 1")
        result[key] = mapping
    return result


def _normalize_weekly_weather(weather_weekly: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(weather_weekly, pd.DataFrame):
        raise TypeError("weather_weekly must be a pandas DataFrame")
    if weather_weekly.empty and not set(_WEEKLY_COLUMNS).issubset(weather_weekly.columns):
        empty = pd.DataFrame(columns=_WEEKLY_COLUMNS)
        empty["week_end"] = pd.to_datetime(empty["week_end"])
        empty["weather_observed_day_count"] = empty["weather_observed_day_count"].astype("int64")
        empty["weather_week_complete"] = empty["weather_week_complete"].astype("bool")
        return empty
    missing = [column for column in _WEEKLY_COLUMNS if column not in weather_weekly.columns]
    if missing:
        raise ValueError(f"weather_weekly is missing required columns: {missing}")
    result = weather_weekly.loc[:, _WEEKLY_COLUMNS].copy().reset_index(drop=True)
    _validate_text_column(result["area_id"])
    result["week_end"] = _normalize_dates(result["week_end"])
    audit = result.loc[:, _WEEKLY_AUDIT_FIELDS].itertuples(index=False, name=None)
    for row_number, (observed_count, complete) in enumerate(audit, start=2):
        if isinstance(observed_count, bool) or not isinstance(observed_count, (int, np.integer)):
            raise ValueError(f"row {row_number} weather_observed_day_count must be an integer")
        if not 1 <= int(observed_count) <= 7:
            raise ValueError(f"row {row_number} weather_observed_day_count must be in [1, 7]")
        if not isinstance(complete, (bool, np.bool_)):
            raise ValueError(f"row {row_number} weather_week_complete must be boolean")
        if bool(complete) and int(observed_count) != 7:
            raise ValueError(
                f"row {row_number} a complete weather week must contain seven observed days"
            )
    _normalize_measurements(result, WEEKLY_WEATHER_FEATURES)
    if result.duplicated(["area_id", "week_end"], keep=False).any():
        raise ValueError("duplicate area_id/week_end row in weather_weekly")
    result["weather_observed_day_count"] = result["weather_observed_day_count"].astype("int64")
    result["weather_week_complete"] = result["weather_week_complete"].astype("bool")
    return result


def attach_weather(
    price_weekly: pd.DataFrame,
    mappings: Mapping[tuple[str, str], AreaMapping],
    weather_weekly: pd.DataFrame,
) -> pd.DataFrame:
    """Attach exact-week, all-required-area weather without implicit reweighting."""

    prices = _validate_price_rows(price_weekly)
    validated_mappings = _validate_mappings(mappings)
    weather = _normalize_weekly_weather(weather_weekly)
    # Complete observations only. A partial/missing area invalidates the
    # entire weighted week, while a missing measurement affects just its field.
    indexed_weather = {
        (area, week): values
        for area, week, days, complete, *values in weather.itertuples(index=False, name=None)
        if complete and days == 7
    }

    production_area_ids: list[str | None] = []
    features = np.full((len(prices), len(WEEKLY_WEATHER_FEATURES)), np.nan)
    keys = prices[["herb", "origin", "week_end"]]
    for index, herb, origin, week_end in keys.itertuples(name=None):
        key = (herb, origin)
        if key not in validated_mappings:
            raise ValueError(f"price row has no production-area mapping: {key!r}")
        mapping = validated_mappings[key]
        if mapping.status == "unresolved":
            production_area_ids.append(None)
            continue
        production_area_ids.append("|".join(area.area_id for area in mapping.areas))
        area_rows = []
        for area in mapping.areas:
            values = indexed_weather.get((area.area_id, week_end))
            if values is None:
                break
            area_rows.append((area.weight, values))
        else:
            for column in range(len(WEEKLY_WEATHER_FEATURES)):
                features[index, column] = math.fsum(
                    weight * values[column] for weight, values in area_rows
                )

    result = prices.copy()
    result["production_area_id"] = pd.Series(
        production_area_ids, index=result.index, dtype="object"
    )
    result[list(WEEKLY_WEATHER_FEATURES)] = features
    result["weather_missing"] = np.isnan(features).any(axis=1)
    return result
