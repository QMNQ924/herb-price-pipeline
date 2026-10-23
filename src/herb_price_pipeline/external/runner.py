"""Collect configured NASA POWER areas into one auditable weather batch."""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from herb_price_pipeline.storage import (
    _project_relative_path,
    _validate_run_id,
    validate_data_root,
)

from .config import load_production_areas
from .models import ProductionArea, WeatherRecord
from .storage import (
    reserve_weather_run,
    save_weather_raw,
    write_weather_csv,
    write_weather_report,
)
from .weather_client import NasaPowerClient, WeatherFetchError, WeatherRateLimitExceeded
from .weather_parser import (
    WeatherParseDiagnostics,
    WeatherParseError,
    parse_daily_weather_with_diagnostics,
)


WEATHER_VALUE_FIELDS = (
    "temperature_mean_c",
    "temperature_max_c",
    "temperature_min_c",
    "precipitation_mm",
    "relative_humidity_pct",
    "wind_speed_m_s",
    "solar_radiation_kwh_m2_day",
)

# These deliberately broad physical/sanity bounds flag only clearly unusable
# daily values while preserving plausible extremes for all configured regions.
# NASA POWER's agriculture-community daily precipitation unit is mm/day:
# https://power.larc.nasa.gov/docs/tutorials/parameters/
# WMO records 1,825 mm in 24 hours at Foc-Foc, La Reunion, so 2,000 mm/day
# retains a safety margin above the official record:
# https://wmo.int/asu-map?book=21486&map=Rain_081&original_nid=21824
WEATHER_VALUE_BOUNDS = {
    "temperature_mean_c": (-100.0, 70.0),
    "temperature_max_c": (-100.0, 70.0),
    "temperature_min_c": (-100.0, 70.0),
    "precipitation_mm": (0.0, 2000.0),
    "relative_humidity_pct": (0.0, 100.0),
    "wind_speed_m_s": (0.0, 100.0),
    "solar_radiation_kwh_m2_day": (0.0, 15.0),
}
TEMPERATURE_ORDER_TOLERANCE = 1e-9


@dataclass(frozen=True)
class WeatherRunResult:
    run_id: str
    exit_code: int
    csv_path: Path
    report_path: Path
    report: dict[str, Any]


_SAFE_FETCH_ERRORS = {
    "invalid JSON response",
    "JSON root must be an object",
    "network request failed after four attempts",
    "response decoding failed after four attempts",
}
_SAFE_HTTP_ERROR = re.compile(r"(?:unexpected HTTP \d{3}|HTTP \d{3} after four attempts)\Z")


def _safe_error(exc: Exception) -> str:
    kind = type(exc).__name__
    if isinstance(exc, WeatherRateLimitExceeded):
        return f"{kind}: HTTP 429 rate limit"
    if isinstance(exc, WeatherFetchError):
        reason = str(exc)
        if reason in _SAFE_FETCH_ERRORS:
            return f"{kind}: {reason}"
        if _SAFE_HTTP_ERROR.fullmatch(reason):
            return f"{kind}: {reason}"
        return f"{kind}: details omitted"
    if isinstance(exc, WeatherParseError):
        return f"{kind}: weather payload validation failed"
    return f"{kind}: details omitted"


def _default_run_id(data_root: Path) -> str:
    instant = datetime.now(timezone.utc)
    while True:
        run_id = instant.strftime("%Y%m%dT%H%M%S%fZ")
        try:
            reserve_weather_run(data_root, run_id)
        except FileExistsError:
            instant += timedelta(microseconds=1)
            continue
        return run_id


def _longest_gap_days(observed_dates: set[date], start_date: date, end_date: date) -> int:
    longest = 0
    current = 0
    cursor = start_date
    while cursor <= end_date:
        if cursor in observed_dates:
            current = 0
        else:
            current += 1
            longest = max(longest, current)
        cursor += timedelta(days=1)
    return longest


def _temperature_order_is_invalid(record: WeatherRecord) -> bool:
    minimum = record.temperature_min_c
    mean = record.temperature_mean_c
    maximum = record.temperature_max_c
    return (
        minimum is not None
        and mean is not None
        and minimum - TEMPERATURE_ORDER_TOLERANCE > mean
    ) or (
        mean is not None
        and maximum is not None
        and mean - TEMPERATURE_ORDER_TOLERANCE > maximum
    ) or (
        minimum is not None
        and maximum is not None
        and minimum - TEMPERATURE_ORDER_TOLERANCE > maximum
    )


def _area_quality(
    records: tuple[WeatherRecord, ...],
    start_date: date,
    end_date: date,
    diagnostics: WeatherParseDiagnostics | None = None,
) -> dict[str, Any]:
    expected_days = (end_date - start_date).days + 1
    all_dates = [record.weather_date for record in records]
    date_counts = Counter(all_dates)
    observed_dates = set(all_dates)
    in_range_dates = {
        weather_date
        for weather_date in observed_dates
        if start_date <= weather_date <= end_date
    }
    missing_days = expected_days - len(in_range_dates)
    missing_by_field = {
        field: sum(getattr(record, field) is None for record in records)
        for field in WEATHER_VALUE_FIELDS
    }
    out_of_range_by_field = {
        field: sum(
            value is not None and not (lower <= value <= upper)
            for record in records
            for value in (getattr(record, field),)
        )
        for field, (lower, upper) in WEATHER_VALUE_BOUNDS.items()
    }
    temperature_order_violation_count = sum(
        _temperature_order_is_invalid(record) for record in records
    )
    source_start = diagnostics.source_start if diagnostics is not None else None
    source_end = diagnostics.source_end if diagnostics is not None else None
    source_date_count = diagnostics.source_date_count if diagnostics is not None else None
    outside_requested_range_count = (
        diagnostics.outside_requested_range_count if diagnostics is not None else None
    )
    return {
        "requested_start": start_date.isoformat(),
        "requested_end": end_date.isoformat(),
        "observed_start": (
            source_start.isoformat()
            if source_start is not None
            else (min(observed_dates).isoformat() if observed_dates else None)
        ),
        "observed_end": (
            source_end.isoformat()
            if source_end is not None
            else (max(observed_dates).isoformat() if observed_dates else None)
        ),
        "expected_days": expected_days,
        "observed_days": source_date_count if source_date_count is not None else len(observed_dates),
        "duplicate_date_count": sum(count - 1 for count in date_counts.values()),
        "out_of_range_date_count": (
            outside_requested_range_count
            if outside_requested_range_count is not None
            else sum(not start_date <= weather_date <= end_date for weather_date in all_dates)
        ),
        "missing_days": missing_days,
        "longest_gap_days": _longest_gap_days(in_range_dates, start_date, end_date),
        "missing_by_field": missing_by_field,
        "out_of_range_by_field": out_of_range_by_field,
        "out_of_range_total": sum(out_of_range_by_field.values()),
        "temperature_order_violation_count": temperature_order_violation_count,
    }


def _evidence_fields(raw_path: Path | None, raw_sha256: str | None) -> dict[str, Any]:
    return {
        "raw_saved": raw_path is not None,
        "raw_path": _project_relative_path(raw_path) if raw_path is not None else None,
        "raw_sha256": raw_sha256,
    }


def _failed_entry(
    area_id: str,
    stage: str,
    error: str,
    quality: dict[str, Any],
    raw_path: Path | None,
    raw_sha256: str | None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "area_id": area_id,
        "status": "failed",
        "failure_stage": stage,
        "error": error,
        "row_count": quality["observed_days"] + quality["duplicate_date_count"],
        **quality,
        **_evidence_fields(raw_path, raw_sha256),
        **extra,
    }


def _aggregate_quality(
    area_entries: list[dict[str, Any]], start_date: date, end_date: date
) -> dict[str, Any]:
    observed_starts = [entry["observed_start"] for entry in area_entries if entry["observed_start"]]
    observed_ends = [entry["observed_end"] for entry in area_entries if entry["observed_end"]]
    return {
        "requested_start": start_date.isoformat(),
        "requested_end": end_date.isoformat(),
        "observed_start": min(observed_starts) if observed_starts else None,
        "observed_end": max(observed_ends) if observed_ends else None,
        "expected_days": sum(entry["expected_days"] for entry in area_entries),
        "observed_days": sum(entry["observed_days"] for entry in area_entries),
        "duplicate_date_count": sum(entry["duplicate_date_count"] for entry in area_entries),
        "out_of_range_date_count": sum(
            entry["out_of_range_date_count"] for entry in area_entries
        ),
        "missing_days": sum(entry["missing_days"] for entry in area_entries),
        "longest_gap_days": max(
            (entry["longest_gap_days"] for entry in area_entries), default=0
        ),
        "missing_by_field": {
            field: sum(entry["missing_by_field"][field] for entry in area_entries)
            for field in WEATHER_VALUE_FIELDS
        },
        "out_of_range_by_field": {
            field: sum(entry["out_of_range_by_field"][field] for entry in area_entries)
            for field in WEATHER_VALUE_FIELDS
        },
        "out_of_range_total": sum(entry["out_of_range_total"] for entry in area_entries),
        "temperature_order_violation_count": sum(
            entry["temperature_order_violation_count"] for entry in area_entries
        ),
        "raw_saved": {entry["area_id"]: entry["raw_saved"] for entry in area_entries},
        "raw_path": {entry["area_id"]: entry["raw_path"] for entry in area_entries},
        "raw_sha256": {entry["area_id"]: entry["raw_sha256"] for entry in area_entries},
    }


def run_weather_collection(
    areas_path: Path,
    data_root: Path,
    start_date: date,
    end_date: date,
    client: NasaPowerClient,
    run_id: str | None = None,
) -> WeatherRunResult:
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be dates")
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")

    data_root = Path(data_root).resolve()
    validate_data_root(data_root)
    mappings = load_production_areas(Path(areas_path))
    if run_id is None:
        run_id = _default_run_id(data_root)
    else:
        _validate_run_id(run_id)
        reserve_weather_run(data_root, run_id)

    resolved_mappings = [mapping for mapping in mappings.values() if mapping.status == "resolved"]
    unresolved_mappings = [mapping for mapping in mappings.values() if mapping.status == "unresolved"]
    areas: dict[str, ProductionArea] = {}
    for mapping in resolved_mappings:
        for area in mapping.areas:
            areas.setdefault(area.area_id, area)

    csv_rows: list[dict[str, Any]] = []
    area_entries: list[dict[str, Any]] = []
    for area_id in sorted(areas):
        area = areas[area_id]
        empty_quality = _area_quality((), start_date, end_date)
        raw_path: Path | None = None
        raw_sha256: str | None = None
        try:
            fetched = client.fetch(area, start_date, end_date)
        except WeatherFetchError as exc:
            source_error = _safe_error(exc)
            evidence_error: str | None = None
            if exc.raw_bytes is not None:
                if not isinstance(exc.raw_bytes, bytes):
                    raise TypeError("WeatherFetchError.raw_bytes must be bytes or None")
                try:
                    raw_path, raw_sha256 = save_weather_raw(
                        data_root, run_id, area.area_id, exc.raw_bytes
                    )
                except OSError:
                    evidence_error = "raw persistence failed"
            extras: dict[str, Any] = {"source_error": source_error}
            if evidence_error is not None:
                extras["evidence_error"] = evidence_error
            area_entries.append(
                _failed_entry(
                    area.area_id,
                    "fetch",
                    source_error,
                    empty_quality,
                    raw_path,
                    raw_sha256,
                    **extras,
                )
            )
            continue

        try:
            raw_path, raw_sha256 = save_weather_raw(
                data_root, run_id, area.area_id, fetched.raw_bytes
            )
        except OSError:
            area_entries.append(
                _failed_entry(
                    area.area_id,
                    "save_raw",
                    "OSError: raw persistence failed",
                    empty_quality,
                    None,
                    None,
                    evidence_error="raw persistence failed",
                )
            )
            continue

        try:
            parsed = parse_daily_weather_with_diagnostics(
                fetched.payload, area.area_id, start_date, end_date
            )
        except WeatherParseError as exc:
            area_entries.append(
                _failed_entry(
                    area.area_id,
                    "parse",
                    _safe_error(exc),
                    empty_quality,
                    raw_path,
                    raw_sha256,
                )
            )
            continue

        records = parsed.records
        quality = _area_quality(records, start_date, end_date, parsed.diagnostics)
        quality_failed = (
            quality["duplicate_date_count"] > 0
            or quality["out_of_range_date_count"] > 0
            or quality["out_of_range_total"] > 0
            or quality["temperature_order_violation_count"] > 0
        )
        if quality_failed:
            area_entries.append(
                _failed_entry(
                    area.area_id,
                    "quality",
                    "WeatherQualityError: quality validation failed",
                    quality,
                    raw_path,
                    raw_sha256,
                )
            )
            continue

        csv_rows.extend(
            {
                "record": record,
                "fetched_at": fetched.fetched_at,
                "raw_path": raw_path,
                "raw_sha256": raw_sha256,
            }
            for record in records
        )
        area_entries.append(
            {
                "area_id": area.area_id,
                "status": "success",
                "failure_stage": None,
                "row_count": len(records),
                **quality,
                **_evidence_fields(raw_path, raw_sha256),
            }
        )

    csv_rows.sort(key=lambda item: (item["record"].area_id, item["record"].weather_date))
    successful_areas = sum(entry["status"] == "success" for entry in area_entries)
    failed_areas = sum(entry["status"] == "failed" for entry in area_entries)
    unresolved = sorted(
        (
            {"herb": mapping.herb, "origin": mapping.origin, "reason": mapping.reason}
            for mapping in unresolved_mappings
        ),
        key=lambda item: (item["herb"], item["origin"]),
    )
    report: dict[str, Any] = {
        "run_id": run_id,
        "requested_mappings": len(mappings),
        "resolved_mappings": len(resolved_mappings),
        "unresolved_mappings": len(unresolved_mappings),
        "requested_areas": len(areas),
        "successful_areas": successful_areas,
        "failed_areas": failed_areas,
        **_aggregate_quality(area_entries, start_date, end_date),
        "unresolved": unresolved,
        "areas": area_entries,
    }
    csv_path = write_weather_csv(data_root, run_id, csv_rows)
    report_path = write_weather_report(data_root, run_id, report)
    return WeatherRunResult(run_id, int(failed_areas != 0), csv_path, report_path, report)
