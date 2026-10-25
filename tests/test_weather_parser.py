import copy
import json
from datetime import date
from pathlib import Path

import pytest

from herb_price_pipeline.external.weather_parser import (
    FIELD_BY_PARAMETER,
    WeatherParseError,
    parse_daily_weather,
    parse_daily_weather_with_diagnostics,
)


FIXTURE = Path(__file__).parent / "fixtures" / "nasa_power_daily_sample.json"


def _payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _parameters(payload: dict) -> dict:
    return payload["properties"]["parameter"]


def test_parse_daily_weather_maps_fields_sentinel_area_and_order() -> None:
    records = parse_daily_weather(
        _payload(),
        area_id="gansu-dingxi-minxian",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 3),
    )

    assert len(records) == 3
    assert tuple(record.weather_date for record in records) == (
        date(2026, 1, 1),
        date(2026, 1, 2),
        date(2026, 1, 3),
    )
    assert all(record.area_id == "gansu-dingxi-minxian" for record in records)
    assert records[0].temperature_mean_c == -2.5
    assert records[0].temperature_max_c == 4.0
    assert records[0].temperature_min_c == -8.0
    assert records[0].precipitation_mm == 0.0
    assert records[1].precipitation_mm == pytest.approx(1.2 / 24.0)
    assert records[0].relative_humidity_pct == 45.0
    assert records[0].wind_speed_m_s == 2.1
    assert records[0].solar_radiation_kwh_m2_day == pytest.approx(3.5 / 3.6)
    assert records[1].temperature_mean_c is None
    assert sum(
        value is None
        for record in records
        for field in FIELD_BY_PARAMETER.values()
        if (value := getattr(record, field)) is None
    ) == 1


def test_parse_daily_weather_clips_requested_range() -> None:
    records = parse_daily_weather(
        _payload(), "area-1", date(2026, 1, 2), date(2026, 1, 2)
    )
    assert tuple(record.weather_date for record in records) == (date(2026, 1, 2),)


def test_parse_daily_weather_returns_empty_tuple_when_clip_has_no_dates() -> None:
    assert parse_daily_weather(
        _payload(), "area-1", date(2026, 2, 1), date(2026, 2, 2)
    ) == ()


def test_parse_daily_weather_rejects_reversed_range() -> None:
    with pytest.raises(ValueError, match="start_date.*end_date"):
        parse_daily_weather(_payload(), "area-1", date(2026, 1, 2), date(2026, 1, 1))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.pop("properties"),
        lambda payload: payload.__setitem__("properties", []),
        lambda payload: payload["properties"].pop("parameter"),
        lambda payload: payload["properties"].__setitem__("parameter", []),
    ],
)
def test_parse_daily_weather_rejects_invalid_root_structure(mutate) -> None:
    payload = _payload()
    mutate(payload)
    with pytest.raises(WeatherParseError, match="properties|parameter"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


def test_parse_daily_weather_rejects_missing_required_parameter() -> None:
    payload = _payload()
    _parameters(payload).pop("RH2M")
    with pytest.raises(WeatherParseError, match="RH2M"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


def test_parse_daily_weather_rejects_missing_parameter_metadata() -> None:
    payload = _payload()
    payload.pop("parameters")

    with pytest.raises(WeatherParseError, match="parameters.*metadata"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


def test_parse_daily_weather_rejects_unexpected_source_units() -> None:
    payload = _payload()
    payload["parameters"]["ALLSKY_SFC_SW_DWN"]["units"] = "kWh/m^2/day"

    with pytest.raises(WeatherParseError, match="ALLSKY_SFC_SW_DWN.*units"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


def test_parse_daily_weather_rejects_non_object_parameter_series() -> None:
    payload = _payload()
    _parameters(payload)["RH2M"] = []
    with pytest.raises(WeatherParseError, match="RH2M.*object"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


def test_parse_daily_weather_rejects_mismatched_date_sets() -> None:
    payload = _payload()
    _parameters(payload)["RH2M"].pop("20260103")
    with pytest.raises(WeatherParseError, match="date.*set"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


@pytest.mark.parametrize("bad_date", ["2026-01-01", "20260230", "2026011", "abcdefgh"])
def test_parse_daily_weather_rejects_invalid_date_key(bad_date: str) -> None:
    payload = _payload()
    for series in _parameters(payload).values():
        series[bad_date] = series.pop("20260101")
    with pytest.raises(WeatherParseError, match="date"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


@pytest.mark.parametrize("bad_value", ["1.0", True, None, float("nan"), float("inf"), float("-inf")])
def test_parse_daily_weather_rejects_non_numeric_boolean_or_nonfinite_values(bad_value) -> None:
    payload = _payload()
    _parameters(payload)["WS2M"]["20260101"] = bad_value
    with pytest.raises(WeatherParseError, match="WS2M.*finite number"):
        parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))


def test_only_exact_negative_999_is_missing() -> None:
    payload = _payload()
    _parameters(payload)["T2M"]["20260101"] = -999.1
    records = parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 1))
    assert records[0].temperature_mean_c == -999.1


def test_parser_does_not_mutate_payload() -> None:
    payload = _payload()
    original = copy.deepcopy(payload)
    parse_daily_weather(payload, "area-1", date(2026, 1, 1), date(2026, 1, 3))
    assert payload == original


def test_diagnostics_preserve_source_range_before_compatibility_filtering() -> None:
    payload = _payload()
    for series in _parameters(payload).values():
        series["20251231"] = series["20260101"]
        series["20260104"] = series["20260103"]

    parsed = parse_daily_weather_with_diagnostics(
        payload,
        "area-1",
        date(2026, 1, 1),
        date(2026, 1, 3),
    )

    assert tuple(record.weather_date for record in parsed.records) == (
        date(2026, 1, 1),
        date(2026, 1, 2),
        date(2026, 1, 3),
    )
    assert parsed.diagnostics.source_start == date(2025, 12, 31)
    assert parsed.diagnostics.source_end == date(2026, 1, 4)
    assert parsed.diagnostics.source_date_count == 5
    assert parsed.diagnostics.outside_requested_range_count == 2
    assert parse_daily_weather(
        payload, "area-1", date(2026, 1, 1), date(2026, 1, 3)
    ) == parsed.records


def test_empty_payload_date_set_has_empty_structured_diagnostics() -> None:
    payload = _payload()
    for series in _parameters(payload).values():
        series.clear()

    parsed = parse_daily_weather_with_diagnostics(
        payload, "area-1", date(2026, 1, 1), date(2026, 1, 3)
    )

    assert parsed.records == ()
    assert parsed.diagnostics.source_start is None
    assert parsed.diagnostics.source_end is None
    assert parsed.diagnostics.source_date_count == 0
    assert parsed.diagnostics.outside_requested_range_count == 0
