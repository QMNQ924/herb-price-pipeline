import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from threading import Barrier, Lock
from typing import Any

import pytest

from herb_price_pipeline import storage as base_storage
from herb_price_pipeline.external import runner
from herb_price_pipeline.external.models import AreaMapping, ProductionArea, WeatherRecord
from herb_price_pipeline.external.runner import run_weather_collection
from herb_price_pipeline.external.weather_client import WeatherFetchError, WeatherFetchResult
from herb_price_pipeline.external.weather_parser import (
    WeatherParseDiagnostics,
    WeatherParseResult,
)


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
    metadata = {
        "T2M": {"units": "C"},
        "T2M_MAX": {"units": "C"},
        "T2M_MIN": {"units": "C"},
        "PRECTOTCORR": {"units": "mm/day"},
        "RH2M": {"units": "%"},
        "WS2M": {"units": "m/s"},
        "ALLSKY_SFC_SW_DWN": {"units": "MJ/m^2/day"},
    }
    return {"parameters": metadata, "properties": {"parameter": parameters}}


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
    def __init__(self, raw_bytes: bytes | None, message: str) -> None:
        self.raw_bytes = raw_bytes
        self.message = message

    def fetch(self, area: ProductionArea, start_date: date, end_date: date) -> WeatherFetchResult:
        raise WeatherFetchError(self.message, self.raw_bytes)


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: object,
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
    assert result.report["requested_start"] == "2026-01-01"
    assert result.report["requested_end"] == "2026-01-04"
    assert result.report["observed_start"] == "2026-01-01"
    assert result.report["observed_end"] == "2026-01-03"
    assert result.report["expected_days"] == 4
    assert result.report["observed_days"] == 3
    assert result.report["duplicate_date_count"] == 0
    assert result.report["longest_gap_days"] == 1
    assert result.report["out_of_range_total"] == 0
    assert result.report["missing_by_field"] == {
        "temperature_mean_c": 0,
        "temperature_max_c": 0,
        "temperature_min_c": 0,
        "precipitation_mm": 0,
        "relative_humidity_pct": 1,
        "wind_speed_m_s": 0,
        "solar_radiation_kwh_m2_day": 0,
    }
    assert result.report["out_of_range_by_field"] == {
        field: 0 for field in result.report["missing_by_field"]
    }
    assert result.report["unresolved"] == [
        {"herb": "白术", "origin": "安徽", "reason": "没有可靠县级证据"}
    ]
    area_report = result.report["areas"][0]
    assert area_report["requested_start"] == "2026-01-01"
    assert area_report["requested_end"] == "2026-01-04"
    assert area_report["observed_start"] == "2026-01-01"
    assert area_report["observed_end"] == "2026-01-03"
    assert area_report["expected_days"] == 4
    assert area_report["observed_days"] == 3
    assert area_report["duplicate_date_count"] == 0
    assert area_report["missing_days"] == 1
    assert area_report["longest_gap_days"] == 1
    assert area_report["out_of_range_total"] == 0
    assert area_report["raw_saved"] is True
    assert area_report["raw_path"].endswith(f"/{RUN_ID}/shared-area.json")
    assert area_report["raw_sha256"] == hashlib.sha256(client.raw_bytes).hexdigest()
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
    area_report = result.report["areas"][0]
    assert area_report["area_id"] == "shared-area"
    assert area_report["status"] == "failed"
    assert area_report["failure_stage"] == "parse"
    assert area_report["error"] == "WeatherParseError: weather payload validation failed"
    assert area_report["raw_saved"] is True
    assert area_report["raw_path"].endswith(f"/{RUN_ID}/shared-area.json")
    assert area_report["raw_sha256"] == hashlib.sha256(raw).hexdigest()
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
    area_report = result.report["areas"][0]
    assert area_report["error"] == "WeatherFetchError: details omitted"
    assert area_report["failure_stage"] == "fetch"
    assert area_report["raw_saved"] is True
    assert area_report["raw_path"].endswith(f"/{RUN_ID}/shared-area.json")
    assert area_report["raw_sha256"] == hashlib.sha256(raw).hexdigest()
    assert secret_url not in result.report_path.read_text(encoding="utf-8")
    raw_path = tmp_path / "raw" / "weather" / "2026-10-16" / RUN_ID / "shared-area.json"
    assert raw_path.read_bytes() == raw


@pytest.mark.parametrize(
    ("parameter", "value", "field"),
    [
        ("RH2M", 1000.0, "relative_humidity_pct"),
        ("PRECTOTCORR", -1.0, "precipitation_mm"),
        ("WS2M", -1.0, "wind_speed_m_s"),
        ("ALLSKY_SFC_SW_DWN", -1.0, "solar_radiation_kwh_m2_day"),
        ("T2M", 200.0, "temperature_mean_c"),
    ],
)
def test_runner_rejects_out_of_range_weather_without_writing_area_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    parameter: str,
    value: float,
    field: str,
) -> None:
    payload = _payload()
    payload["properties"]["parameter"][parameter]["20260102"] = value

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["status"] == "failed"
    assert area_report["failure_stage"] == "quality"
    assert area_report["out_of_range_by_field"][field] == 1
    assert area_report["out_of_range_total"] == 1
    assert result.report["out_of_range_total"] == 1
    assert area_report["raw_saved"] is True
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream)) == []


def _record(weather_date: date) -> WeatherRecord:
    return WeatherRecord(
        area_id="shared-area",
        weather_date=weather_date,
        temperature_mean_c=1.0,
        temperature_max_c=2.0,
        temperature_min_c=0.0,
        precipitation_mm=0.5,
        relative_humidity_pct=60.0,
        wind_speed_m_s=2.0,
        solar_radiation_kwh_m2_day=3.0,
    )


def _parsed_result(
    records: tuple[WeatherRecord, ...],
    *,
    source_start: date | None = None,
    source_end: date | None = None,
    source_date_count: int | None = None,
    outside_requested_range_count: int = 0,
) -> WeatherParseResult:
    dates = {record.weather_date for record in records}
    return WeatherParseResult(
        records,
        WeatherParseDiagnostics(
            source_start=source_start if source_start is not None else (min(dates) if dates else None),
            source_end=source_end if source_end is not None else (max(dates) if dates else None),
            source_date_count=source_date_count if source_date_count is not None else len(dates),
            outside_requested_range_count=outside_requested_range_count,
        ),
    )


def test_runner_rejects_duplicate_dates_instead_of_hiding_them_with_a_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "parse_daily_weather_with_diagnostics",
        lambda *args: _parsed_result(
            (_record(date(2026, 1, 2)), _record(date(2026, 1, 2)))
        ),
    )

    result = _run(tmp_path, monkeypatch, FakeClient(_payload()))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["failure_stage"] == "quality"
    assert area_report["duplicate_date_count"] == 1
    assert area_report["observed_days"] == 1


def test_runner_rejects_records_outside_the_requested_date_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "parse_daily_weather_with_diagnostics",
        lambda *args: _parsed_result(
            (_record(date(2026, 1, 2)),),
            source_start=date(2025, 12, 31),
            source_end=date(2026, 1, 2),
            source_date_count=2,
            outside_requested_range_count=1,
        ),
    )

    result = _run(tmp_path, monkeypatch, FakeClient(_payload()))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["failure_stage"] == "quality"
    assert area_report["out_of_range_date_count"] == 1
    assert area_report["observed_start"] == "2025-12-31"


def test_runner_empty_success_records_report_the_entire_requested_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "parse_daily_weather_with_diagnostics",
        lambda *args: _parsed_result(()),
    )

    result = _run(tmp_path, monkeypatch, FakeClient(_payload()))

    area_report = result.report["areas"][0]
    assert result.exit_code == 0
    assert area_report["observed_start"] is None
    assert area_report["observed_end"] is None
    assert area_report["expected_days"] == 4
    assert area_report["observed_days"] == 0
    assert area_report["missing_days"] == 4
    assert area_report["longest_gap_days"] == 4


def test_real_payload_outside_requested_dates_are_reported_as_quality_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _payload()
    for series in payload["properties"]["parameter"].values():
        series["20251231"] = series["20260101"]
        series["20260105"] = series["20260103"]

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["failure_stage"] == "quality"
    assert area_report["out_of_range_date_count"] == 2
    assert area_report["observed_start"] == "2025-12-31"
    assert area_report["observed_end"] == "2026-01-05"
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream)) == []


def test_temperature_order_violation_from_real_payload_fails_quality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _payload()
    payload["properties"]["parameter"]["T2M_MIN"]["20260102"] = 12.0
    payload["properties"]["parameter"]["T2M"]["20260102"] = 10.0
    payload["properties"]["parameter"]["T2M_MAX"]["20260102"] = 11.0

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["failure_stage"] == "quality"
    assert area_report["temperature_order_violation_count"] == 1
    assert result.report["temperature_order_violation_count"] == 1
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream)) == []


@pytest.mark.parametrize(
    ("missing_parameter", "remaining_values"),
    [
        ("T2M_MAX", {"T2M_MIN": 10.0, "T2M": 5.0}),
        ("T2M_MIN", {"T2M": 10.0, "T2M_MAX": 5.0}),
        ("T2M", {"T2M_MIN": 10.0, "T2M_MAX": 5.0}),
    ],
)
def test_partial_temperature_order_violation_from_real_payload_fails_quality(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing_parameter: str,
    remaining_values: dict[str, float],
) -> None:
    payload = _payload()
    parameters = payload["properties"]["parameter"]
    parameters[missing_parameter]["20260102"] = -999
    for parameter, value in remaining_values.items():
        parameters[parameter]["20260102"] = value

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["failure_stage"] == "quality"
    assert area_report["temperature_order_violation_count"] == 1
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream)) == []


@pytest.mark.parametrize(
    ("missing_parameter", "remaining_values", "missing_field"),
    [
        ("T2M_MAX", {"T2M_MIN": 5.0, "T2M": 10.0}, "temperature_max_c"),
        ("T2M_MIN", {"T2M": 5.0, "T2M_MAX": 10.0}, "temperature_min_c"),
        ("T2M", {"T2M_MIN": 5.0, "T2M_MAX": 10.0}, "temperature_mean_c"),
    ],
)
def test_legal_partial_temperature_order_succeeds_and_reports_missing_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing_parameter: str,
    remaining_values: dict[str, float],
    missing_field: str,
) -> None:
    payload = _payload()
    parameters = payload["properties"]["parameter"]
    parameters[missing_parameter]["20260102"] = -999
    for parameter, value in remaining_values.items():
        parameters[parameter]["20260102"] = value

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    area_report = result.report["areas"][0]
    assert result.exit_code == 0
    assert area_report["temperature_order_violation_count"] == 0
    assert area_report["missing_by_field"][missing_field] == 1
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3
    assert rows[1][missing_field] == ""


def test_nasa_daily_precipitation_rate_is_normalized_to_daily_accumulation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _payload()
    payload["properties"]["parameter"]["PRECTOTCORR"]["20260102"] = 12000.0

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    assert result.exit_code == 0
    assert result.report["out_of_range_total"] == 0
    with result.csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert float(rows[1]["precipitation_mm"]) == pytest.approx(500.0)


def test_precipitation_above_safety_margin_fails_quality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _payload()
    payload["properties"]["parameter"]["PRECTOTCORR"]["20260102"] = 2000.01 * 24.0

    result = _run(tmp_path, monkeypatch, FakeClient(payload))

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["out_of_range_by_field"]["precipitation_mm"] == 1


class BuggyClient:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def fetch(self, area: ProductionArea, start_date: date, end_date: date) -> WeatherFetchResult:
        raise self.error


@pytest.mark.parametrize(
    "error",
    [
        AttributeError("programming defect"),
        TypeError("programming defect"),
        AssertionError("programming defect"),
    ],
)
def test_runner_does_not_downgrade_programming_errors_to_area_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    with pytest.raises(type(error), match="programming defect"):
        _run(tmp_path, monkeypatch, BuggyClient(error))


def test_fetch_failure_keeps_source_error_when_raw_evidence_persistence_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_error = "network request failed after four attempts"
    client = FailingClient(b'{"partial":true}', source_error)

    def fail_save(*args, **kwargs):
        raise OSError("D:/secret/path unavailable")

    monkeypatch.setattr(runner, "save_weather_raw", fail_save)
    result = _run(tmp_path, monkeypatch, client)

    area_report = result.report["areas"][0]
    assert result.exit_code == 1
    assert area_report["failure_stage"] == "fetch"
    assert area_report["source_error"] == f"WeatherFetchError: {source_error}"
    assert area_report["evidence_error"] == "raw persistence failed"
    assert area_report["raw_saved"] is False
    assert area_report["raw_path"] is None
    assert area_report["raw_sha256"] is None
    assert "secret" not in result.report_path.read_text(encoding="utf-8")


def test_fetch_failure_without_raw_records_null_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FailingClient(None, "network request failed after four attempts")

    result = _run(tmp_path, monkeypatch, client)

    area_report = result.report["areas"][0]
    assert area_report["failure_stage"] == "fetch"
    assert area_report["raw_saved"] is False
    assert area_report["raw_path"] is None
    assert area_report["raw_sha256"] is None


def test_initial_raw_persistence_oserror_has_stable_save_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "save_weather_raw",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("D:/secret/path")),
    )

    result = _run(tmp_path, monkeypatch, FakeClient(_payload()))

    area_report = result.report["areas"][0]
    assert area_report["failure_stage"] == "save_raw"
    assert area_report["error"] == "OSError: raw persistence failed"
    assert area_report["evidence_error"] == "raw persistence failed"
    assert "secret" not in result.report_path.read_text(encoding="utf-8")


def test_concurrent_same_run_id_allows_one_fetch_and_never_overwrites_raw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class CountingClient(FakeClient):
        def __init__(self) -> None:
            super().__init__(_payload(), b'{"stable":true}')
            self.lock = Lock()

        def fetch(self, area, start_date, end_date):
            with self.lock:
                return super().fetch(area, start_date, end_date)

    monkeypatch.setattr(runner, "load_production_areas", lambda _: _mappings())
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    barrier = Barrier(2)
    client = CountingClient()

    def worker():
        barrier.wait()
        return run_weather_collection(
            tmp_path / "areas.json",
            tmp_path,
            date(2026, 1, 1),
            date(2026, 1, 4),
            client,
            RUN_ID,
        )

    results: list[object] = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(worker) for _ in range(2)]
        for future in futures:
            try:
                results.append(future.result())
            except FileExistsError as exc:
                results.append(exc)

    assert sum(not isinstance(result, Exception) for result in results) == 1
    assert sum(isinstance(result, FileExistsError) for result in results) == 1
    assert client.calls == ["shared-area"]
    raw_path = tmp_path / "raw" / "weather" / "2026-10-16" / RUN_ID / "shared-area.json"
    assert raw_path.read_bytes() == client.raw_bytes
    assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == hashlib.sha256(
        client.raw_bytes
    ).hexdigest()
