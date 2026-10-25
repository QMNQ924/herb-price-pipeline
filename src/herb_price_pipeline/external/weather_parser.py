"""Parse validated daily NASA POWER parameter series."""

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .models import WeatherRecord


FIELD_BY_PARAMETER = {
    "T2M": "temperature_mean_c",
    "T2M_MAX": "temperature_max_c",
    "T2M_MIN": "temperature_min_c",
    "PRECTOTCORR": "precipitation_mm",
    "RH2M": "relative_humidity_pct",
    "WS2M": "wind_speed_m_s",
    "ALLSKY_SFC_SW_DWN": "solar_radiation_kwh_m2_day",
}

SOURCE_UNITS_BY_PARAMETER = {
    "T2M": "C",
    "T2M_MAX": "C",
    "T2M_MIN": "C",
    "PRECTOTCORR": "mm/day",
    "RH2M": "%",
    "WS2M": "m/s",
    "ALLSKY_SFC_SW_DWN": "MJ/m^2/day",
}

SOURCE_TO_CANONICAL_FACTOR = {
    **{parameter: 1.0 for parameter in FIELD_BY_PARAMETER},
    # POWER daily values are means of 24 hourly values. PRECTOTCORR is
    # converted to mm/day before that mean, so divide by 24 to recover the
    # day's accumulated millimetres. This is cross-checked against POWER's
    # monthly endpoint, whose monthly/annual mean equals daily mean / 24.
    "PRECTOTCORR": 1.0 / 24.0,
    "ALLSKY_SFC_SW_DWN": 1.0 / 3.6,
}


class WeatherParseError(ValueError):
    """NASA POWER payload structure or values are invalid."""


@dataclass(frozen=True)
class WeatherParseDiagnostics:
    source_start: date | None
    source_end: date | None
    source_date_count: int
    outside_requested_range_count: int


@dataclass(frozen=True)
class WeatherParseResult:
    records: tuple[WeatherRecord, ...]
    diagnostics: WeatherParseDiagnostics


def _parse_date_key(value: Any) -> date:
    if not isinstance(value, str) or len(value) != 8 or not value.isascii() or not value.isdecimal():
        raise WeatherParseError("weather date keys must use YYYYMMDD")
    try:
        parsed = datetime.strptime(value, "%Y%m%d").date()
    except ValueError as exc:
        raise WeatherParseError("weather date keys must be valid YYYYMMDD dates") from exc
    if parsed.strftime("%Y%m%d") != value:
        raise WeatherParseError("weather date keys must use canonical YYYYMMDD")
    return parsed


def _parse_value(parameter: str, date_key: str, value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WeatherParseError(f"{parameter}.{date_key} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise WeatherParseError(f"{parameter}.{date_key} must be a finite number") from exc
    if not math.isfinite(result):
        raise WeatherParseError(f"{parameter}.{date_key} must be a finite number")
    if result == -999.0:
        return None
    return result * SOURCE_TO_CANONICAL_FACTOR[parameter]


def _validate_source_units(payload: dict[str, Any]) -> None:
    metadata = payload.get("parameters")
    if not isinstance(metadata, dict):
        raise WeatherParseError("parameters metadata must be an object")
    missing = tuple(parameter for parameter in FIELD_BY_PARAMETER if parameter not in metadata)
    if missing:
        raise WeatherParseError(f"missing parameter metadata: {', '.join(missing)}")
    for parameter, expected_unit in SOURCE_UNITS_BY_PARAMETER.items():
        entry = metadata[parameter]
        if not isinstance(entry, dict):
            raise WeatherParseError(f"{parameter} parameter metadata must be an object")
        if entry.get("units") != expected_unit:
            raise WeatherParseError(
                f"{parameter} units must be {expected_unit!r}"
            )


def parse_daily_weather_with_diagnostics(
    payload: dict[str, Any],
    area_id: str,
    start_date: date,
    end_date: date,
) -> WeatherParseResult:
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be dates")
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")
    if not isinstance(payload, dict):
        raise WeatherParseError("payload root must be an object")
    _validate_source_units(payload)
    properties = payload.get("properties")
    if not isinstance(properties, dict):
        raise WeatherParseError("properties must be an object")
    parameters = properties.get("parameter")
    if not isinstance(parameters, dict):
        raise WeatherParseError("properties.parameter must be an object")

    missing = tuple(parameter for parameter in FIELD_BY_PARAMETER if parameter not in parameters)
    if missing:
        raise WeatherParseError(f"missing required parameter: {', '.join(missing)}")

    required_series: dict[str, dict[str, Any]] = {}
    date_keys: set[str] | None = None
    for parameter in FIELD_BY_PARAMETER:
        series = parameters[parameter]
        if not isinstance(series, dict):
            raise WeatherParseError(f"{parameter} must be an object")
        current_keys = set(series)
        if date_keys is None:
            date_keys = current_keys
        elif current_keys != date_keys:
            raise WeatherParseError("required parameter date sets must match exactly")
        required_series[parameter] = series

    parsed_dates = {date_key: _parse_date_key(date_key) for date_key in date_keys or set()}
    values_by_date: dict[str, dict[str, float | None]] = {
        date_key: {} for date_key in parsed_dates
    }
    for parameter, field in FIELD_BY_PARAMETER.items():
        for date_key, value in required_series[parameter].items():
            values_by_date[date_key][field] = _parse_value(parameter, date_key, value)

    records = []
    for date_key, weather_date in sorted(parsed_dates.items(), key=lambda item: item[1]):
        if start_date <= weather_date <= end_date:
            records.append(
                WeatherRecord(
                    area_id=area_id,
                    weather_date=weather_date,
                    **values_by_date[date_key],
                )
            )
    source_dates = tuple(sorted(parsed_dates.values()))
    diagnostics = WeatherParseDiagnostics(
        source_start=source_dates[0] if source_dates else None,
        source_end=source_dates[-1] if source_dates else None,
        source_date_count=len(source_dates),
        outside_requested_range_count=sum(
            not start_date <= weather_date <= end_date for weather_date in source_dates
        ),
    )
    return WeatherParseResult(tuple(records), diagnostics)


def parse_daily_weather(
    payload: dict[str, Any],
    area_id: str,
    start_date: date,
    end_date: date,
) -> tuple[WeatherRecord, ...]:
    """Return only requested records for backward compatibility."""

    return parse_daily_weather_with_diagnostics(
        payload, area_id, start_date, end_date
    ).records
