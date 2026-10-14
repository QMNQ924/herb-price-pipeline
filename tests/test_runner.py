import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from herb_price_pipeline.models import FetchResult
from herb_price_pipeline import runner
from herb_price_pipeline.runner import run_collection


RUN_ID = "20261014T123456123456Z"


def _config(tmp_path: Path) -> Path:
    path = tmp_path / "series.json"
    path.write_text(
        json.dumps(
            {
                "series": [
                    {
                        "series_id": series_id,
                        "herb": "党参",
                        "market": "荷花池药市",
                        "origin": "甘肃",
                        "specification": "小条",
                        "unit": None,
                        "request": {
                            "tcmId": "132",
                            "productId": 7,
                            "areaId": 510199,
                            "mId": 15101990001320200,
                            "mbsId": 13202,
                        },
                    }
                    for series_id in ("first", "second")
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def _response() -> FetchResult:
    payload = {
        "code": 0,
        "data": {
            "TodayPriceInfo": {"MName": "党参", "MArea": "荷花池药市", "MSpec": "小条 甘肃"},
            "ChartPriceList": [{"CreateDate": "2020-01-01", "Price": "39.0"}],
        },
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return FetchResult(raw_bytes=raw, payload=payload)


class FakeClient:
    def __init__(self, outcomes: dict):
        self.outcomes = outcomes
        self.calls = []

    def fetch(self, series, years):
        self.calls.append((series.series_id, years))
        outcome = self.outcomes[series.series_id]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_partial_failure_keeps_successful_csv_report_and_raw(tmp_path: Path) -> None:
    good = _response()
    client = FakeClient({"first": good, "second": RuntimeError("network unavailable")})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2021, None, client, sleeper=lambda _: None, run_id=RUN_ID)

    assert result.exit_code == 1
    assert client.calls == [("first", [2020, 2021]), ("second", [2020, 2021])]
    assert list(result.report) == ["run_id", "requested_series", "successful_series", "failed_series", "series"]
    assert result.report["requested_series"] == 2
    assert result.report["successful_series"] == 1
    assert result.report["failed_series"] == 1
    assert result.report["series"][0]["series_id"] == "first"
    assert result.report["series"][0]["status"] == "success"
    assert result.report["series"][0]["record_count"] == 1
    assert result.report["series"][1] == {"series_id": "second", "status": "failed", "error": "RuntimeError: network unavailable"}
    assert json.loads(result.report_path.read_text(encoding="utf-8")) == result.report
    assert [(row["series_id"], row["quote_date"]) for row in _rows(result.csv_path)] == [("first", "2020-01-01")]
    assert (tmp_path / "data" / "raw" / "2026-10-14" / RUN_ID / "first.json").read_bytes() == good.raw_bytes


def test_parser_failure_preserves_raw_and_writes_header_only_csv(tmp_path: Path) -> None:
    invalid = FetchResult(raw_bytes=b'{"code":1}', payload={"code": 1})
    client = FakeClient({"first": invalid, "second": _response()})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, "first", client, run_id=RUN_ID)

    assert result.exit_code == 1
    assert result.report["series"][0]["error"].startswith("ResponseError:")
    assert (tmp_path / "data" / "raw" / "2026-10-14" / RUN_ID / "first.json").read_bytes() == invalid.raw_bytes
    assert _rows(result.csv_path) == []
    assert result.csv_path.read_text(encoding="utf-8-sig").startswith("source,series_id,")


def test_three_second_pause_occurs_between_series_even_after_failure(tmp_path: Path) -> None:
    events = []

    class RecordingClient(FakeClient):
        def fetch(self, series, years):
            events.append(series.series_id)
            return super().fetch(series, years)

    client = RecordingClient({"first": RuntimeError("offline"), "second": _response()})
    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, None, client, sleeper=lambda seconds: events.append(seconds), run_id=RUN_ID)

    assert events == ["first", 3, "second"]
    assert result.report["successful_series"] == 1


def test_exact_series_filter_and_unknown_id(tmp_path: Path) -> None:
    config = _config(tmp_path)
    client = FakeClient({"first": _response(), "second": _response()})

    result = run_collection(config, tmp_path / "data", 2020, 2020, "second", client, run_id=RUN_ID)

    assert client.calls == [("second", [2020])]
    assert result.report["requested_series"] == 1
    assert result.exit_code == 0
    with pytest.raises(ValueError, match="unknown series_id.*third"):
        run_collection(config, tmp_path / "other", 2020, 2020, "third", client, run_id=RUN_ID)


@pytest.mark.parametrize("start,end", [(True, 2020), (2020, False), (2021, 2020), ("2020", 2020)])
def test_invalid_years_are_rejected_before_fetch(tmp_path: Path, start, end) -> None:
    client = FakeClient({"first": _response(), "second": _response()})

    with pytest.raises(ValueError, match="year"):
        run_collection(_config(tmp_path), tmp_path / "data", start, end, None, client, run_id=RUN_ID)

    assert client.calls == []


def test_default_run_ids_have_microseconds_and_are_distinct(tmp_path: Path) -> None:
    client = FakeClient({"first": _response(), "second": _response()})
    config = _config(tmp_path)
    first = run_collection(config, tmp_path / "data", 2020, 2020, "first", client)
    second = run_collection(config, tmp_path / "data", 2020, 2020, "first", client)

    assert re.fullmatch(r"\d{8}T\d{12}Z", first.run_id)
    assert first.run_id != second.run_id
    assert first.csv_path.exists() and second.csv_path.exists()


def test_default_run_id_avoids_leftover_raw_from_interrupted_run(tmp_path: Path, monkeypatch) -> None:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 14, 12, 34, 56, 123456, tzinfo=timezone.utc)

    monkeypatch.setattr(runner, "datetime", FrozenDatetime)
    data_root = tmp_path / "data"
    leftover = data_root / "raw" / "2026-10-14" / RUN_ID / "first.json"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"earlier run")
    client = FakeClient({"first": _response(), "second": _response()})

    result = run_collection(_config(tmp_path), data_root, 2020, 2020, "first", client)

    assert result.run_id == "20261014T123456123457Z"
    assert leftover.read_bytes() == b"earlier run"


def test_explicit_run_id_cannot_overwrite_previous_artifacts(tmp_path: Path) -> None:
    client = FakeClient({"first": _response(), "second": _response()})
    config = _config(tmp_path)
    data_root = tmp_path / "data"
    first = run_collection(config, data_root, 2020, 2020, "first", client, run_id=RUN_ID)
    original_csv = first.csv_path.read_bytes()

    with pytest.raises(FileExistsError, match="run_id"):
        run_collection(config, data_root, 2020, 2020, "first", client, run_id=RUN_ID)

    assert client.calls == [("first", [2020])]
    assert first.csv_path.read_bytes() == original_csv
