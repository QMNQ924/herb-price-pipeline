"""Durable storage for auditable NASA POWER weather batches."""

import csv
import hashlib
import io
import json
import math
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from herb_price_pipeline.storage import (
    _atomic_write,
    _project_relative_path,
    _validate_run_id,
)

from .models import WeatherRecord


WEATHER_FIELDS = [
    "area_id",
    "weather_date",
    "temperature_mean_c",
    "temperature_max_c",
    "temperature_min_c",
    "precipitation_mm",
    "relative_humidity_pct",
    "wind_speed_m_s",
    "solar_radiation_kwh_m2_day",
    "fetched_at",
    "raw_path",
    "raw_sha256",
]

_AREA_ID_PATTERN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_WINDOWS_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
}


def _validate_area_id(area_id: str) -> None:
    if not isinstance(area_id, str) or not _AREA_ID_PATTERN.fullmatch(area_id):
        raise ValueError("area_id must be a safe lowercase filesystem component")
    if area_id.split(".", 1)[0] in _WINDOWS_RESERVED_NAMES:
        raise ValueError("area_id must not be a Windows reserved name")


def _weather_artifacts_exist(data_root: Path, run_id: str) -> bool:
    run_date = datetime.strptime(run_id[:8], "%Y%m%d").date().isoformat()
    return any(
        path.exists()
        for path in (
            data_root / "raw" / "weather" / run_date / run_id,
            data_root / "processed" / "weather" / run_id,
            data_root / "reports" / run_id,
        )
    )


def reserve_weather_run(data_root: Path, run_id: str) -> Path:
    """Atomically reserve a run identifier before any artifacts are written."""

    _validate_run_id(run_id)
    data_root = Path(data_root)
    marker = data_root / ".runs" / run_id
    if marker.exists():
        raise FileExistsError(f"run_id already reserved: {run_id}")
    if _weather_artifacts_exist(data_root, run_id):
        raise FileExistsError(f"run_id has existing artifacts: {run_id}")
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        marker.mkdir()
    except FileExistsError:
        raise FileExistsError(f"run_id already reserved: {run_id}") from None
    if _weather_artifacts_exist(data_root, run_id):
        marker.rmdir()
        raise FileExistsError(f"run_id has existing artifacts: {run_id}")
    return marker


def save_weather_raw(
    data_root: Path,
    run_id: str,
    area_id: str,
    raw_bytes: bytes,
) -> tuple[Path, str]:
    _validate_run_id(run_id)
    _validate_area_id(area_id)
    if not isinstance(raw_bytes, bytes):
        raise TypeError("raw_bytes must be bytes")
    run_date = datetime.strptime(run_id[:8], "%Y%m%d").date().isoformat()
    path = (
        Path(data_root)
        / "raw"
        / "weather"
        / run_date
        / run_id
        / f"{area_id}.json"
    )
    _atomic_write(path, raw_bytes)
    return path.resolve(), hashlib.sha256(raw_bytes).hexdigest()


def write_weather_csv(
    data_root: Path,
    run_id: str,
    rows: list[dict[str, Any]],
) -> Path:
    _validate_run_id(run_id)
    path = Path(data_root) / "processed" / "weather" / run_id / "daily_weather.csv"
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=WEATHER_FIELDS, lineterminator="\n")
    writer.writeheader()
    for item in rows:
        record = item["record"]
        if not isinstance(record, WeatherRecord):
            raise TypeError("weather row record must be a WeatherRecord")
        _validate_area_id(record.area_id)
        if type(record.weather_date) is not date:
            raise ValueError("weather_date must be a date")
        for field in WEATHER_FIELDS[2:9]:
            value = getattr(record, field)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{field} must be null or a finite number")
            try:
                finite = math.isfinite(float(value))
            except (OverflowError, ValueError):
                finite = False
            if not finite:
                raise ValueError(f"{field} must be null or a finite number")
        fetched_at = item["fetched_at"]
        if (
            not isinstance(fetched_at, datetime)
            or fetched_at.tzinfo is None
            or fetched_at.utcoffset() is None
        ):
            raise ValueError("fetched_at must be a timezone-aware datetime")
        raw_sha256 = item["raw_sha256"]
        if not isinstance(raw_sha256, str) or not _SHA256_PATTERN.fullmatch(raw_sha256):
            raise ValueError("raw_sha256 must be 64 lowercase hexadecimal characters")
        row = {
            field: getattr(record, field)
            for field in WEATHER_FIELDS[:9]
        }
        row["weather_date"] = record.weather_date.isoformat()
        row["fetched_at"] = fetched_at.astimezone(timezone.utc).isoformat()
        row["raw_path"] = _project_relative_path(item["raw_path"])
        row["raw_sha256"] = raw_sha256
        writer.writerow(row)
    _atomic_write(path, text.getvalue().encode("utf-8-sig"))
    return path

def write_weather_report(data_root: Path, run_id: str, report: dict[str, Any]) -> Path:
    _validate_run_id(run_id)
    path = Path(data_root) / "reports" / run_id / "quality.json"
    data = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write(path, data)
    return path
