import csv
import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from herb_price_pipeline import storage as base_storage
from herb_price_pipeline.external import storage
from herb_price_pipeline.external.models import WeatherRecord
from herb_price_pipeline.external.storage import (
    WEATHER_FIELDS,
    reserve_weather_run,
    save_weather_raw,
    write_weather_csv,
    write_weather_report,
)


RUN_ID = "20261016T123456000001Z"


def _weather_row(raw_path: Path) -> dict[str, object]:
    return {
        "record": WeatherRecord(
            area_id="gansu-minxian",
            weather_date=date(2026, 1, 2),
            temperature_mean_c=1.5,
            temperature_max_c=4.0,
            temperature_min_c=None,
            precipitation_mm=0.0,
            relative_humidity_pct=62.0,
            wind_speed_m_s=2.25,
            solar_radiation_kwh_m2_day=3.75,
        ),
        "fetched_at": datetime(2026, 10, 16, 4, 5, tzinfo=timezone.utc),
        "raw_path": raw_path,
        "raw_sha256": "a" * 64,
    }


def test_save_weather_raw_preserves_exact_bytes_hash_and_path(tmp_path: Path) -> None:
    raw = b'{"name":"\xe5\xb2\xb7\xe5\x8e\xbf"}\n\x00'

    path, digest = save_weather_raw(tmp_path, RUN_ID, "gansu-minxian", raw)

    assert path == (
        tmp_path
        / "raw"
        / "weather"
        / "2026-10-16"
        / RUN_ID
        / "gansu-minxian.json"
    )
    assert path.read_bytes() == raw
    assert digest == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize(
    "area_id",
    ["../escape", "Uppercase", "has space", "con", "com1.txt", "", "a/b"],
)
def test_save_weather_raw_rejects_unsafe_area_id(tmp_path: Path, area_id: str) -> None:
    with pytest.raises(ValueError, match="area_id"):
        save_weather_raw(tmp_path, RUN_ID, area_id, b"{}")


def test_write_weather_csv_has_bom_exact_header_and_canonical_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    raw_path = tmp_path / "raw" / "weather" / "2026-10-16" / RUN_ID / "gansu-minxian.json"

    csv_path = write_weather_csv(tmp_path, RUN_ID, [_weather_row(raw_path)])

    assert csv_path == tmp_path / "processed" / "weather" / RUN_ID / "daily_weather.csv"
    assert csv_path.read_bytes().startswith(b"\xef\xbb\xbf")
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert list(rows[0]) == WEATHER_FIELDS
    assert rows == [
        {
            "area_id": "gansu-minxian",
            "weather_date": "2026-01-02",
            "temperature_mean_c": "1.5",
            "temperature_max_c": "4.0",
            "temperature_min_c": "",
            "precipitation_mm": "0.0",
            "relative_humidity_pct": "62.0",
            "wind_speed_m_s": "2.25",
            "solar_radiation_kwh_m2_day": "3.75",
            "fetched_at": "2026-10-16T04:05:00+00:00",
            "raw_path": raw_path.relative_to(tmp_path).as_posix(),
            "raw_sha256": "a" * 64,
        }
    ]


def test_write_empty_weather_csv_still_contains_exact_header(tmp_path: Path) -> None:
    csv_path = write_weather_csv(tmp_path, RUN_ID, [])

    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        assert next(csv.reader(stream)) == WEATHER_FIELDS
        assert list(csv.reader(stream)) == []


def test_weather_csv_atomic_replacement_leaves_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    raw_path = tmp_path / "raw.json"
    target = tmp_path / "processed" / "weather" / RUN_ID / "daily_weather.csv"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old")

    result = write_weather_csv(tmp_path, RUN_ID, [_weather_row(raw_path)])

    assert result == target
    assert target.read_bytes() != b"old"
    assert not list(target.parent.glob(f".{target.name}.*.tmp"))


def test_write_weather_report_uses_expected_path_and_round_trips_unicode(tmp_path: Path) -> None:
    report = {"run_id": RUN_ID, "status": "完成", "failed_areas": 0}

    path = write_weather_report(tmp_path, RUN_ID, report)

    assert path == tmp_path / "reports" / RUN_ID / "quality.json"
    assert json.loads(path.read_text(encoding="utf-8")) == report


def test_weather_run_reservation_is_unique_and_detects_existing_artifacts(tmp_path: Path) -> None:
    reserve_weather_run(tmp_path, RUN_ID)
    assert (tmp_path / ".runs" / RUN_ID).is_dir()

    with pytest.raises(FileExistsError, match="already reserved"):
        reserve_weather_run(tmp_path, RUN_ID)

    other_run = "20261016T123456000002Z"
    (tmp_path / "reports" / other_run).mkdir(parents=True)
    with pytest.raises(FileExistsError, match="artifacts"):
        reserve_weather_run(tmp_path, other_run)


def test_write_weather_csv_normalizes_aware_fetched_at_to_utc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    item = _weather_row(tmp_path / "raw.json")
    item["fetched_at"] = datetime(
        2026, 10, 16, 12, 5, tzinfo=timezone(timedelta(hours=8))
    )

    path = write_weather_csv(tmp_path, RUN_ID, [item])

    with path.open(encoding="utf-8-sig", newline="") as stream:
        assert next(csv.DictReader(stream))["fetched_at"] == "2026-10-16T04:05:00+00:00"


def test_write_weather_csv_rejects_naive_fetched_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    item = _weather_row(tmp_path / "raw.json")
    item["fetched_at"] = datetime(2026, 10, 16, 4, 5)

    with pytest.raises(ValueError, match="timezone-aware"):
        write_weather_csv(tmp_path, RUN_ID, [item])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("temperature_mean_c", True),
        ("temperature_max_c", "4.0"),
        ("temperature_min_c", float("nan")),
        ("precipitation_mm", float("inf")),
    ],
)
def test_write_weather_csv_rejects_nonfinite_non_numeric_or_boolean_weather_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
) -> None:
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    item = _weather_row(tmp_path / "raw.json")
    item["record"] = replace(item["record"], **{field: value})

    with pytest.raises(ValueError, match=f"{field}.*finite number"):
        write_weather_csv(tmp_path, RUN_ID, [item])


@pytest.mark.parametrize("digest", ["a" * 63, "A" * 64, "g" * 64, ""])
def test_write_weather_csv_rejects_invalid_raw_sha256(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    digest: str,
) -> None:
    monkeypatch.setattr(base_storage, "PROJECT_ROOT", tmp_path)
    item = _weather_row(tmp_path / "raw.json")
    item["raw_sha256"] = digest

    with pytest.raises(ValueError, match="raw_sha256"):
        write_weather_csv(tmp_path, RUN_ID, [item])
