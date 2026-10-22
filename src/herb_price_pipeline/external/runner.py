"""Collect configured NASA POWER areas into one auditable weather batch."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from herb_price_pipeline.storage import _validate_run_id, validate_data_root

from .config import load_production_areas
from .models import ProductionArea, WeatherRecord
from .storage import (
    reserve_weather_run,
    save_weather_raw,
    write_weather_csv,
    write_weather_report,
)
from .weather_client import NasaPowerClient, WeatherFetchError, WeatherRateLimitExceeded
from .weather_parser import WeatherParseError, parse_daily_weather


WEATHER_VALUE_FIELDS = (
    "temperature_mean_c",
    "temperature_max_c",
    "temperature_min_c",
    "precipitation_mm",
    "relative_humidity_pct",
    "wind_speed_m_s",
    "solar_radiation_kwh_m2_day",
)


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


def _missing_quality(
    records: tuple[WeatherRecord, ...],
    start_date: date,
    end_date: date,
) -> tuple[int, dict[str, int]]:
    expected_days = (end_date - start_date).days + 1
    observed_days = {record.weather_date for record in records}
    missing_days = expected_days - len(observed_days)
    missing_by_field = {
        field: sum(getattr(record, field) is None for record in records)
        for field in WEATHER_VALUE_FIELDS
    }
    return missing_days, missing_by_field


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
    total_missing_days = 0
    total_missing_by_field = {field: 0 for field in WEATHER_VALUE_FIELDS}

    for area_id in sorted(areas):
        area = areas[area_id]
        raw_saved = False
        try:
            fetched = client.fetch(area, start_date, end_date)
            raw_path, raw_sha256 = save_weather_raw(
                data_root, run_id, area.area_id, fetched.raw_bytes
            )
            raw_saved = True
            records = parse_daily_weather(fetched.payload, area.area_id, start_date, end_date)
            missing_days, missing_by_field = _missing_quality(records, start_date, end_date)
            total_missing_days += missing_days
            for field, count in missing_by_field.items():
                total_missing_by_field[field] += count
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
                    "row_count": len(records),
                    "missing_days": missing_days,
                    "missing_by_field": missing_by_field,
                }
            )
        except Exception as exc:
            raw_bytes = getattr(exc, "raw_bytes", None)
            if not raw_saved and isinstance(raw_bytes, bytes):
                try:
                    save_weather_raw(data_root, run_id, area.area_id, raw_bytes)
                except Exception as save_exc:
                    exc = save_exc
            area_entries.append(
                {"area_id": area.area_id, "status": "failed", "error": _safe_error(exc)}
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
        "missing_days": total_missing_days,
        "missing_by_field": total_missing_by_field,
        "unresolved": unresolved,
        "areas": area_entries,
    }
    csv_path = write_weather_csv(data_root, run_id, csv_rows)
    report_path = write_weather_report(data_root, run_id, report)
    return WeatherRunResult(run_id, int(failed_areas != 0), csv_path, report_path, report)
