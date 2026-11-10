from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

import pandas as pd

from herb_price_pipeline.external.models import AreaMapping
from herb_price_pipeline.features.prices import PRICE_LAGS


_TARGET_COLUMNS = ("target_price_1w", "target_price_4w")
_TARGET_HORIZONS = {"target_price_1w": 1, "target_price_4w": 4}


def _missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _calendar_date(value: Any, field: str, row_number: int) -> date:
    if isinstance(value, pd.Timestamp):
        if pd.isna(value) or value.tzinfo is not None or value != value.normalize():
            raise ValueError(f"row {row_number} {field} must be an unzoned calendar date")
        return value.date()
    if isinstance(value, datetime):
        if value.tzinfo is not None or value.time() != datetime.min.time():
            raise ValueError(f"row {row_number} {field} must be an unzoned calendar date")
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"row {row_number} {field} must use YYYY-MM-DD") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"row {row_number} {field} must use YYYY-MM-DD")
        return parsed
    raise ValueError(f"row {row_number} {field} must be a calendar date")


def _numeric_or_missing(value: Any, field: str, row_number: int) -> float | None:
    if _missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"row {row_number} {field} must be numeric or missing")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"row {row_number} {field} must be numeric or missing") from exc
    if not math.isfinite(number):
        raise ValueError(f"row {row_number} {field} must be finite or missing")
    return number


def _same_optional_number(actual: Any, expected: Any, field: str, row_number: int) -> bool:
    left = _numeric_or_missing(actual, field, row_number)
    right = _numeric_or_missing(expected, "price_close", row_number)
    if left is None or right is None:
        return left is None and right is None
    return left == right


def assert_no_future_information(frame: pd.DataFrame, *, inference: bool = False) -> None:
    """Reject future-dated audit evidence and broken exact-week lag/target values."""

    if not isinstance(frame, pd.DataFrame):
        raise TypeError("frame must be a pandas DataFrame")
    required = {
        "series_id",
        "week_end",
        "split",
        "price_close",
        *(f"price_lag_{lag}w" for lag in PRICE_LAGS),
        *_TARGET_COLUMNS,
    }
    missing_columns = sorted(required.difference(frame.columns))
    if missing_columns:
        raise ValueError(f"feature frame is missing leakage-check columns: {missing_columns}")

    normalized = frame.copy().reset_index(drop=True)
    normalized_dates: list[date] = []
    for row_number, row in enumerate(normalized.itertuples(index=False), start=2):
        series_id = getattr(row, "series_id")
        if not isinstance(series_id, str) or not series_id or series_id != series_id.strip():
            raise ValueError(f"row {row_number} series_id must be non-empty text")
        week_end = _calendar_date(getattr(row, "week_end"), "week_end", row_number)
        if week_end.weekday() != 6:
            raise ValueError(f"row {row_number} week_end must be a Sunday")
        split = getattr(row, "split")
        valid_splits = {"inference"} if inference else {"train", "validation", "test"}
        if split not in valid_splits:
            raise ValueError(
                f"row {row_number} split must be "
                + ("inference" if inference else "train, validation, or test")
            )
        normalized_dates.append(week_end)
    normalized["_validated_week_end"] = normalized_dates
    if normalized.duplicated(["series_id", "_validated_week_end"], keep=False).any():
        raise ValueError("duplicate series_id/week_end row in feature frame")

    dated_audit_columns = [
        column
        for column in normalized.columns
        if column.endswith("_known_from") or column.endswith("_period_end")
    ]
    for index, row in normalized.iterrows():
        row_number = int(index) + 2
        week_end = row["_validated_week_end"]
        for column in dated_audit_columns:
            value = row[column]
            if _missing(value):
                continue
            evidence_date = _calendar_date(value, column, row_number)
            if evidence_date > week_end:
                raise ValueError(
                    f"row {row_number} contains future information: {column} "
                    f"{evidence_date.isoformat()} exceeds week_end {week_end.isoformat()}"
                )

    for series_id, rows in normalized.groupby("series_id", sort=False, observed=True):
        by_date = {
            row["_validated_week_end"]: row
            for _, row in rows.iterrows()
        }
        for _, row in rows.iterrows():
            row_number = int(row.name) + 2
            current = row["_validated_week_end"]
            for lag in PRICE_LAGS:
                field = f"price_lag_{lag}w"
                prior = by_date.get(current - pd.Timedelta(weeks=lag))
                expected = None if prior is None else prior["price_close"]
                if not _same_optional_number(row[field], expected, field, row_number):
                    raise ValueError(
                        f"row {row_number} {field} violates exact calendar lag for series {series_id!r}"
                    )
            for field, horizon in _TARGET_HORIZONS.items():
                if inference:
                    if not _missing(row[field]):
                        raise ValueError(f"row {row_number} inference {field} must be missing")
                    continue
                future = by_date.get(current + pd.Timedelta(weeks=horizon))
                same_split = future is not None and future["split"] == row["split"]
                if future is not None and same_split:
                    expected = future["price_close"]
                else:
                    expected = None
                if not _same_optional_number(row[field], expected, field, row_number):
                    if future is not None and not same_split:
                        raise ValueError(
                            f"row {row_number} {field} must be missing unless its exact "
                            f"future week is in the same split for series {series_id!r}"
                        )
                    raise ValueError(
                        f"row {row_number} {field} violates exact calendar target for series {series_id!r}"
                    )


def _target_counts(frame: pd.DataFrame, column: str, *, inference: bool = False) -> dict[str, Any]:
    available = int(frame[column].notna().sum())
    by_split: dict[str, dict[str, int]] = {}
    for split in (("inference",) if inference else ("train", "validation", "test")):
        subset = frame.loc[frame["split"] == split, column]
        split_available = int(subset.notna().sum())
        by_split[split] = {
            "available": split_available,
            "missing": int(len(subset) - split_available),
        }
    return {
        "available": available,
        "missing": int(len(frame) - available),
        "by_split": by_split,
    }


def _normalized_last_dates(
    values: Mapping[str, date | datetime | pd.Timestamp | None] | None,
    *,
    label: str,
    allow_none: bool,
) -> dict[str, str | None]:
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise TypeError(f"{label} must be a mapping")
    result: dict[str, str | None] = {}
    for key in sorted(values):
        if not isinstance(key, str) or not key or key != key.strip():
            raise ValueError(f"{label} keys must be non-empty text")
        value = values[key]
        if value is None:
            if not allow_none:
                raise ValueError(f"{label}[{key!r}] must be a calendar date")
            result[key] = None
        else:
            result[key] = _calendar_date(value, label, 0).isoformat()
    return result


def build_feature_quality(
    frame: pd.DataFrame,
    mappings: Mapping[tuple[str, str], AreaMapping],
    source_counts: Mapping[str, int],
    *,
    series_last_price_dates: Mapping[str, date | datetime | pd.Timestamp] | None = None,
    external_last_dates: Mapping[str, date | datetime | pd.Timestamp | None] | None = None,
    inference: bool = False,
) -> dict[str, Any]:
    """Build a JSON-safe, deterministic quality summary for a feature batch."""

    if not isinstance(frame, pd.DataFrame):
        raise TypeError("frame must be a pandas DataFrame")
    required = {"series_id", "week_end", "split", "weather_missing", *_TARGET_COLUMNS}
    missing_columns = sorted(required.difference(frame.columns))
    if missing_columns:
        raise ValueError(f"feature frame is missing quality columns: {missing_columns}")
    if not isinstance(mappings, Mapping):
        raise TypeError("mappings must be a mapping")
    if not isinstance(source_counts, Mapping):
        raise TypeError("source_counts must be a mapping")

    week_dates = [
        _calendar_date(value, "week_end", row_number)
        for row_number, value in enumerate(frame["week_end"], start=2)
    ]
    split_counts = {
        split: int((frame["split"] == split).sum())
        for split in (("inference",) if inference else ("train", "validation", "test"))
    }
    missing_rates = {
        column: float(frame[column].isna().sum() / len(frame)) if len(frame) else 0.0
        for column in frame.columns
    }

    mapping_counts = {"resolved": 0, "unresolved": 0}
    warnings: list[dict[str, str | None]] = []
    for key in sorted(mappings):
        mapping = mappings[key]
        if not isinstance(mapping, AreaMapping) or mapping.status not in mapping_counts:
            raise ValueError(f"invalid area mapping for {key!r}")
        mapping_counts[mapping.status] += 1
        if mapping.status == "unresolved":
            warnings.append(
                {
                    "herb": mapping.herb,
                    "origin": mapping.origin,
                    "reason": mapping.reason,
                }
            )

    normalized_source_counts: dict[str, int] = {}
    for source_level, count in sorted(source_counts.items()):
        if not isinstance(source_level, str) or not source_level:
            raise ValueError("supply source tier must be non-empty text")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("supply source tier count must be a non-negative integer")
        normalized_source_counts[source_level] = count

    normalized_series_dates = _normalized_last_dates(
        series_last_price_dates,
        label="series_last_price_dates",
        allow_none=False,
    )
    normalized_external_dates: dict[str, str | None] = {
        source: None for source in ("policy", "production", "supply", "weather")
    }
    normalized_external_dates.update(
        _normalized_last_dates(
            external_last_dates,
            label="external_last_dates",
            allow_none=True,
        )
    )

    core_weather_columns = (
        "temperature_mean_c",
        "temperature_max_c",
        "temperature_min_c",
        "precipitation_mm",
        "relative_humidity_pct",
        "wind_speed_m_s",
        "solar_radiation_kwh_m2_day",
    )
    present_core_columns = [column for column in core_weather_columns if column in frame.columns]
    if len(present_core_columns) != len(core_weather_columns):
        missing_weather_columns = sorted(set(core_weather_columns).difference(frame.columns))
        raise ValueError(f"feature frame is missing weather columns: {missing_weather_columns}")
    core_available = frame.loc[:, present_core_columns].notna().all(axis=1)
    weather_missing = frame["weather_missing"].map(lambda value: bool(value))
    available_weather = int(core_available.sum())
    fully_available_weather = int((~weather_missing).sum())
    return {
        "series_count": int(frame["series_id"].nunique()),
        "row_count": int(len(frame)),
        "split_counts": split_counts,
        "target_availability": {
            column: _target_counts(frame, column, inference=inference) for column in _TARGET_COLUMNS
        },
        "missing_rates": missing_rates,
        "mapping_counts": mapping_counts,
        "mapping_warnings": warnings,
        "supply_source_tier_counts": normalized_source_counts,
        "series_last_price_dates": normalized_series_dates,
        "external_last_dates": normalized_external_dates,
        "min_week_end": min(week_dates).isoformat() if week_dates else None,
        "max_week_end": max(week_dates).isoformat() if week_dates else None,
        "weather_coverage": {
            "available_rows": available_weather,
            "missing_rows": int(len(frame) - available_weather),
            "coverage_rate": float(available_weather / len(frame)) if len(frame) else 0.0,
            "all_derived_features_available_rows": fully_available_weather,
        },
    }
