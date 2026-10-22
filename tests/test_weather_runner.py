import csv
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from herb_price_pipeline import storage as base_storage
from herb_price_pipeline.external import runner
from herb_price_pipeline.external.models import AreaMapping, ProductionArea
from herb_price_pipeline.external.runner import run_weather_collection
from herb_price_pipeline.external.weather_client import WeatherFetchError, WeatherFetchResult


RUN_ID = "20261016T123456000003Z"


def _area(area_id: str = "shared-area") -> ProductionArea:
    return ProductionArea(
        area_id=area_id,
        province="甘肃省",
        city="定西市",
        county="岷县",
        region_code="CN-GS-DX-MX",
        latitude=34.43811,
        longitude=104.03688,
        coordinate_system="WGS84",
        coordinate_source_url="https://www.openstreetmap.org/node/1",
        coordinate_retrieved_at=date(2026, 10, 16),
        weight=1.0,
        mapping_precision="county_proxy",
        mapping_basis="政府来源",
        source_url="https://example.gov.cn/evidence",
    )


def _mappings() -> dict[tuple[str, str], AreaMapping]:
    shared = _area()
    return {
        ("当归", "甘肃"): AreaMapping("当归", "甘肃", "resolved", None, (shared,)),
        ("黄芪", "甘肃"): AreaMapping("黄芪", "甘肃", "resolved", None, (shared,)),
        ("白术", "安徽"): AreaMapping(
            "白术", "安徽", "unresolved", "没有可靠县级证据", ()
        ),
    }


def _payload(*, missing_temperature: bool = False) -> dict[str, Any]:
    dates = ("20260101", "20260102", "20260103")
    parameters: dict[str, dict[str, float]] = {}
    for name, value in {
        "T2M": 1.0,
        "T2M_MAX": 2.0,
        "T2M_MIN": 0.0,
        "PRECTOTCORR": 0.5,
        "RH2M": 60.0,
        "WS2M": 2.0,
        "ALLSKY_SFC_SW_DWN": 3.0,
    }.items():
        parameters[name] = {weather_date: value for weather_date in dates}
    if missing_temperature:
        parameters.pop("T2M")
    return {"properties": {"parameter": parameters}}


class FakeClient:
    def __init__(self, payload: dict[str, Any], raw_bytes: bytes = b'{"raw":true}') -> None:
        self.payload = payload
        self.raw_bytes = raw_bytes
        self.calls: list[str] = []

    def fetch(self, area: ProductionArea, start_date: date, end_date: date) -> WeatherFetchResult:
        self.calls.append(area.area_id)
        return WeatherFetchResult(
            raw_bytes=self.raw_bytes,
            payload=self.payload,
            fetched_at=datetime(2026, 10, 16, 5, 0, tzinfo=timezone.utc),
            request_url="https://power.larc.nasa.gov/private-query",
        )


class FailingClient:
    def __init__(self, raw_bytes: bytes, message: str) -> None:
        self.raw_bytes = raw_bytes
        self.message = message

    def fetch(self, area: ProductionArea, start_date: date, end_date: date) -> WeatherFetchResult:
        raise WeatherFetchError(self.message, self.raw_bytes)


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
):
    monkeypatch.setattr(runner, "load_production_areas", lambda _: _mappings())
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    return run_weather_collection(
        areas_path=tmp_path / "areas.json",
        data_root=tmp_path,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 4),
        client=client,
        run_id=RUN_ID,
    )


def test_runner_deduplicates_resolved_areas_skips_unresolved_and_reports_quality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _payload()
    payload["properties"]["parameter"]["RH2M"]["20260102"] = -999
    client = FakeClient(payload)

    result = _run(tmp_path, monkeypatch, client)

    assert result.exit_code == 0
    assert client.calls == ["shared-area"]
    assert result.report["requested_mappings"] == 3
    assert result.report["resolved_mappings"] == 2
    assert result.report["unresolved_mappings"] == 1
    assert result.report["requested_areas"] == 1
    assert result.report["successful_areas"] == 1
    assert result.report["failed_areas"] == 0
    assert result.report["missing_days"] == 1
    assert result.report["missing_by_field"] == {
        "temperature_mean_c": 0,
        "temperature_max_c": 0,
        "temperature_min_c": 0,
        "precipitation_mm": 0,
        "relative_humidity_pct": 1,
        "wind_speed_m_s": 0,
        "solar_radiation_kwh_m2_day": 0,
    }
    assert result.report["unresolved"] == [
        {"herb": "白术", "origin": "安徽", "reason": "没有可靠县级证据"}
    ]
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(row["area_id"], row["weather_date"]) for row in rows] == [
        ("shared-area", "2026-01-01"),
        ("shared-area", "2026-01-02"),
        ("shared-area", "2026-01-03"),
    ]
    assert json.loads(result.report_path.read_text(encoding="utf-8")) == result.report


def test_runner_persists_raw_before_parser_failure_and_sanitizes_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "https://power.larc.nasa.gov/?token=secret"
    raw = f'{{"secret":"{secret}"}}'.encode()
    client = FakeClient(_payload(missing_temperature=True), raw)

    result = _run(tmp_path, monkeypatch, client)

    assert result.exit_code != 0
    assert result.report["successful_areas"] == 0
    assert result.report["failed_areas"] == 1
    raw_path = tmp_path / "raw" / "weather" / "2026-10-16" / RUN_ID / "shared-area.json"
    assert raw_path.read_bytes() == raw
    report_text = result.report_path.read_text(encoding="utf-8")
    assert secret not in report_text
    assert '"secret"' not in report_text
    assert result.report["areas"] == [
        {
            "area_id": "shared-area",
            "status": "failed",
            "error": "WeatherParseError: weather payload validation failed",
        }
    ]
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream)) == []


def test_runner_rejects_duplicate_run_id_without_overwriting_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _run(tmp_path, monkeypatch, FakeClient(_payload()))
    original = first.report_path.read_bytes()

    with pytest.raises(FileExistsError, match="already reserved"):
        _run(tmp_path, monkeypatch, FakeClient(_payload()))

    assert first.report_path.read_bytes() == original


def test_runner_does_not_leak_url_from_fetch_error_and_keeps_error_raw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_url = "https://power.larc.nasa.gov/?token=secret"
    raw = b'{"service":"unavailable"}'
    client = FailingClient(raw, f"unexpected HTTP 503 {secret_url}")

    result = _run(tmp_path, monkeypatch, client)

    assert result.exit_code == 1
    assert result.report["areas"][0]["error"] == "WeatherFetchError: details omitted"
    assert secret_url not in result.report_path.read_text(encoding="utf-8")
    raw_path = tmp_path / "raw" / "weather" / "2026-10-16" / RUN_ID / "shared-area.json"
    assert raw_path.read_bytes() == raw
