from __future__ import annotations

import math
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

import numpy as np
import pandas as pd

from herb_price_pipeline.external.models import AreaMapping, ProductionArea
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


def _normalize_daily_weather(daily_weather: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(daily_weather, pd.DataFrame):
        raise TypeError("daily_weather must be a pandas DataFrame")
    required = ("area_id", "weather_date", *DAILY_WEATHER_FIELDS)
    missing = [column for column in required if column not in daily_weather.columns]
    if missing:
        raise ValueError(f"daily weather is missing required columns: {missing}")
    result = daily_weather.loc[:, required].copy().reset_index(drop=True)
    for row_number, index in enumerate(result.index, start=2):
        result.at[index, "area_id"] = _text_identity(
            result.at[index, "area_id"], "area_id", row_number
        )
        result.at[index, "weather_date"] = _calendar_date(
            result.at[index, "weather_date"], "weather_date", row_number
        )
        for field in DAILY_WEATHER_FIELDS:
            result.at[index, field] = _optional_number(result.at[index, field], field, row_number)
        for field, (lower, upper) in WEATHER_VALUE_BOUNDS.items():
            value = result.at[index, field]
            if not pd.isna(value) and not lower <= float(value) <= upper:
                raise ValueError(
                    f"row {row_number} {field} must be between {lower} and {upper}"
                )
        minimum = result.at[index, "temperature_min_c"]
        mean = result.at[index, "temperature_mean_c"]
        maximum = result.at[index, "temperature_max_c"]
        if temperature_order_is_invalid(
            None if pd.isna(minimum) else float(minimum),
            None if pd.isna(mean) else float(mean),
            None if pd.isna(maximum) else float(maximum),
        ):
            raise ValueError(f"row {row_number} has invalid temperature order")
    result["weather_date"] = pd.to_datetime(result["weather_date"])
    for field in DAILY_WEATHER_FIELDS:
        result[field] = pd.to_numeric(result[field], errors="raise").astype("float64")
    duplicated = result.duplicated(["area_id", "weather_date"], keep=False)
    if duplicated.any():
        duplicate = result.loc[duplicated, ["area_id", "weather_date"]].iloc[0]
        raise ValueError(
            "duplicate area_id/weather_date row: "
            f"{duplicate['area_id']} {duplicate['weather_date'].date().isoformat()}"
        )
    return result.sort_values(["area_id", "weather_date"], kind="stable").reset_index(drop=True)


def _daily_dry_streak(rows: pd.DataFrame) -> pd.Series:
    streaks: list[float] = []
    previous_date: pd.Timestamp | None = None
    streak: int | None = None
    for row in rows.itertuples(index=False):
        current_date = row.weather_date
        precipitation = row.precipitation_mm
        if previous_date is not None and (current_date - previous_date).days != 1:
            streak = None
        if pd.isna(precipitation):
            streaks.append(math.nan)
            streak = None
        elif precipitation > 0:
            streak = 0
            streaks.append(0.0)
        elif streak is None:
            streaks.append(math.nan)
        else:
            streak += 1
            streaks.append(float(streak))
        previous_date = current_date
    return pd.Series(streaks, index=rows.index, dtype="float64")


def _add_rolling_anomalies(observed: pd.DataFrame) -> pd.DataFrame:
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
    result = observed.copy()
    result["temperature_mean_c_anomaly_climatology"] = math.nan
    result["precipitation_mm_anomaly_climatology"] = math.nan
    for _, rows in result.groupby("area_id", sort=False, observed=True):
        ordered = rows.sort_values("week_end", kind="stable")
        history: dict[tuple[int, str], list[tuple[int, float]]] = {}
        for index in ordered.index:
            stamp = result.at[index, "week_end"]
            iso_calendar = stamp.isocalendar()
            iso_year = int(iso_calendar.year)
            iso_week = int(iso_calendar.week)
            for field in ("temperature_mean_c", "precipitation_mm"):
                value = result.at[index, field]
                observations = history.get((iso_week, field), [])
                prior_values = [item for year, item in observations if year < iso_year]
                if prior_values and not pd.isna(value):
                    result.at[index, f"{field}_anomaly_climatology"] = (
                        float(value) - math.fsum(prior_values) / len(prior_values)
                    )
                if not pd.isna(value):
                    observations.append((iso_year, float(value)))
                    history[(iso_week, field)] = observations
    return result


def _aggregate_observed_weeks(daily: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for (area_id, week_end), week in daily.groupby(
        ["area_id", "week_end"], sort=True, observed=True
    ):
        expected_dates = set(pd.date_range(week_end - pd.Timedelta(days=6), week_end, freq="D"))
        observed_dates = set(week["weather_date"])
        calendar_complete = len(week) == 7 and observed_dates == expected_dates
        output: dict[str, Any] = {
            "area_id": area_id,
            "week_end": week_end,
            "weather_observed_day_count": len(week),
            "weather_week_complete": calendar_complete,
        }
        aggregators = {
            "temperature_mean_c": "mean",
            "temperature_max_c": "max",
            "temperature_min_c": "min",
            "relative_humidity_pct": "mean",
            "wind_speed_m_s": "mean",
            "solar_radiation_kwh_m2_day": "mean",
        }
        for field, operation in aggregators.items():
            if calendar_complete and week[field].notna().all():
                output[field] = float(getattr(week[field], operation)())
            else:
                output[field] = math.nan
        precipitation_complete = calendar_complete and week["precipitation_mm"].notna().all()
        if precipitation_complete:
            output["precipitation_mm"] = float(week["precipitation_mm"].sum())
            output["rain_day_count"] = float((week["precipitation_mm"] > 0).sum())
            sunday = week.loc[week["weather_date"] == week_end, "_dry_streak"]
            output["trailing_dry_day_count"] = (
                float(sunday.iloc[0]) if len(sunday) == 1 and not pd.isna(sunday.iloc[0]) else math.nan
            )
        else:
            output["precipitation_mm"] = math.nan
            output["rain_day_count"] = math.nan
            output["trailing_dry_day_count"] = math.nan
        rows.append(output)
    return pd.DataFrame(rows)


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
    for row_number, index in enumerate(result.index, start=2):
        for field in ("series_id", "herb", "origin"):
            result.at[index, field] = _text_identity(result.at[index, field], field, row_number)
        result.at[index, "week_end"] = _calendar_date(
            result.at[index, "week_end"], "week_end", row_number
        )
        if result.at[index, "week_end"].weekday() != 6:
            raise ValueError(f"row {row_number} week_end must be a Sunday")
    result["week_end"] = pd.to_datetime(result["week_end"])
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
    for row_number, index in enumerate(result.index, start=2):
        result.at[index, "area_id"] = _text_identity(result.at[index, "area_id"], "area_id", row_number)
        result.at[index, "week_end"] = _calendar_date(result.at[index, "week_end"], "week_end", row_number)
        if result.at[index, "week_end"].weekday() != 6:
            raise ValueError(f"row {row_number} week_end must be a Sunday")
        observed_count = result.at[index, "weather_observed_day_count"]
        if isinstance(observed_count, bool) or not isinstance(observed_count, (int, np.integer)):
            raise ValueError(f"row {row_number} weather_observed_day_count must be an integer")
        if not 1 <= int(observed_count) <= 7:
            raise ValueError(f"row {row_number} weather_observed_day_count must be in [1, 7]")
        if not isinstance(result.at[index, "weather_week_complete"], (bool, np.bool_)):
            raise ValueError(f"row {row_number} weather_week_complete must be boolean")
        if bool(result.at[index, "weather_week_complete"]) and int(observed_count) != 7:
            raise ValueError(
                f"row {row_number} a complete weather week must contain seven observed days"
            )
        for field in WEEKLY_WEATHER_FEATURES:
            result.at[index, field] = _optional_number(result.at[index, field], field, row_number)
    result["week_end"] = pd.to_datetime(result["week_end"])
    if result.duplicated(["area_id", "week_end"], keep=False).any():
        raise ValueError("duplicate area_id/week_end row in weather_weekly")
    for field in WEEKLY_WEATHER_FEATURES:
        result[field] = pd.to_numeric(result[field], errors="raise").astype("float64")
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
    indexed_weather = weather.set_index(["area_id", "week_end"], verify_integrity=True)

    production_area_ids: list[str | None] = []
    missing_flags: list[bool] = []
    feature_values: dict[str, list[float]] = {field: [] for field in WEEKLY_WEATHER_FEATURES}
    for row in prices.itertuples(index=False):
        key = (row.herb, row.origin)
        if key not in validated_mappings:
            raise ValueError(f"price row has no production-area mapping: {key!r}")
        mapping = validated_mappings[key]
        if mapping.status == "unresolved":
            production_area_ids.append(None)
            missing_flags.append(True)
            for field in WEEKLY_WEATHER_FEATURES:
                feature_values[field].append(math.nan)
            continue
        production_area_ids.append("|".join(area.area_id for area in mapping.areas))
        area_rows: list[tuple[ProductionArea, pd.Series]] = []
        complete = True
        for area in mapping.areas:
            index_key = (area.area_id, row.week_end)
            if index_key not in indexed_weather.index:
                complete = False
                break
            area_row = indexed_weather.loc[index_key]
            if (
                not bool(area_row["weather_week_complete"])
                or int(area_row["weather_observed_day_count"]) != 7
            ):
                complete = False
                break
            area_rows.append((area, area_row))
        feature_missing = complete and any(
            pd.isna(area_row[field])
            for _, area_row in area_rows
            for field in WEEKLY_WEATHER_FEATURES
        )
        missing_flags.append(not complete or feature_missing)
        if not complete:
            for field in WEEKLY_WEATHER_FEATURES:
                feature_values[field].append(math.nan)
            continue
        for field in WEEKLY_WEATHER_FEATURES:
            values = [(area.weight, area_row[field]) for area, area_row in area_rows]
            if any(pd.isna(value) for _, value in values):
                feature_values[field].append(math.nan)
            else:
                feature_values[field].append(
                    math.fsum(weight * float(value) for weight, value in values)
                )

    result = prices.copy()
    result["production_area_id"] = pd.Series(
        production_area_ids, index=result.index, dtype="object"
    )
    for field in WEEKLY_WEATHER_FEATURES:
        result[field] = pd.Series(feature_values[field], dtype="float64")
    result["weather_missing"] = pd.Series(missing_flags, dtype="bool")
    return result
