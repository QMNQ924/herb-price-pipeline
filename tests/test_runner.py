import csv
import hashlib
import json
import re
import shutil
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier, Event, Lock

import pytest
import httpx

from herb_price_pipeline.client import FetchError, ZyctdClient
from herb_price_pipeline.models import FetchResult
from herb_price_pipeline import runner
from herb_price_pipeline.runner import run_collection
from herb_price_pipeline import storage


RUN_ID = "20261014T123456123456Z"


@pytest.fixture(autouse=True)
def _project_root_on_test_data_drive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Runner tests use temp data roots; make the simulated project root share that volume.
    monkeypatch.setattr(storage, "PROJECT_ROOT", tmp_path)


def _config(tmp_path: Path, series_ids: tuple[str, ...] = ("first", "second")) -> Path:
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
                    for series_id in series_ids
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
    assert list(result.report) == ["run_id", "requested_series", "successful_series", "failed_series", "skipped_series", "series"]
    assert result.report["requested_series"] == 2
    assert result.report["successful_series"] == 1
    assert result.report["failed_series"] == 1
    assert result.report["skipped_series"] == 0
    assert result.report["series"][0]["series_id"] == "first"
    assert result.report["series"][0]["status"] == "success"
    assert result.report["series"][0]["record_count"] == 1
    assert result.report["series"][1] == {"series_id": "second", "status": "failed", "error": "RuntimeError: details omitted"}
    assert json.loads(result.report_path.read_text(encoding="utf-8")) == result.report
    assert [(row["series_id"], row["quote_date"]) for row in _rows(result.csv_path)] == [("first", "2020-01-01")]
    assert (tmp_path / "data" / "raw" / "2026-10-14" / RUN_ID / "first.json").read_bytes() == good.raw_bytes


def test_cross_drive_data_root_is_rejected_before_reservation_or_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep the test cross-drive even when pytest's base temp is on D:.
    other_drive = "C:" if tmp_path.drive.upper() == "D:" else "D:"
    monkeypatch.setattr(storage, "PROJECT_ROOT", Path(f"{other_drive}/project"))
    data_root = tmp_path / "cross-drive-data"
    client = FakeClient({"first": _response()})

    with pytest.raises(ValueError, match="same drive"):
        run_collection(_config(tmp_path, ("first",)), data_root, 2020, 2020, None, client, run_id=RUN_ID)

    assert client.calls == []
    assert not data_root.exists()
    assert not (data_root / ".runs").exists()
    assert not (data_root / "raw").exists()
    assert not (data_root / "processed").exists()
    assert not (data_root / "reports").exists()


def test_relative_data_root_is_resolved_from_cwd_before_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_drive = "C:" if tmp_path.drive.upper() == "D:" else "D:"
    project_root = Path(f"{other_drive}/project")
    monkeypatch.setattr(storage, "PROJECT_ROOT", project_root)
    monkeypatch.chdir(tmp_path)
    relative_name = f".test-relative-data-{tmp_path.name}"
    project_relative_root = project_root / relative_name
    assert not project_relative_root.exists()
    client = FakeClient({"first": _response()})

    try:
        with pytest.raises(ValueError, match="same drive"):
            run_collection(
                _config(tmp_path, ("first",)),
                Path(relative_name),
                2020,
                2020,
                None,
                client,
                run_id=RUN_ID,
            )

        assert client.calls == []
        assert not project_relative_root.exists()
        assert not (tmp_path / relative_name).exists()
    finally:
        if project_relative_root.exists():
            shutil.rmtree(project_relative_root)


def test_same_drive_relative_data_root_writes_and_references_consistently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage, "PROJECT_ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    data_root = Path("relative-data")
    client = FakeClient({"first": _response()})

    result = run_collection(
        _config(tmp_path, ("first",)), data_root, 2020, 2020, None, client, run_id=RUN_ID
    )

    raw_path = tmp_path / data_root / "raw" / "2026-10-14" / RUN_ID / "first.json"
    row = _rows(result.csv_path)[0]
    assert raw_path.read_bytes() == _response().raw_bytes
    assert row["raw_path"] == raw_path.relative_to(tmp_path).as_posix()
    assert (tmp_path / row["raw_path"]).resolve() == raw_path.resolve()


def test_parser_failure_preserves_raw_and_writes_header_only_csv(tmp_path: Path) -> None:
    invalid = FetchResult(raw_bytes=b'{"code":1}', payload={"code": 1})
    client = FakeClient({"first": invalid, "second": _response()})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, "first", client, run_id=RUN_ID)

    assert result.exit_code == 1
    assert result.report["series"][0]["error"] == "ResponseError: response code must equal 0"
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


@pytest.mark.parametrize("start,end", [(True, 2020), (2020, False), (2021, 2020), ("2020", 2020), (1800, 2020), (2020, 2101)])
def test_invalid_years_are_rejected_before_fetch(tmp_path: Path, start, end) -> None:
    client = FakeClient({"first": _response(), "second": _response()})
    data_root = tmp_path / "data"

    with pytest.raises(ValueError, match="year"):
        run_collection(_config(tmp_path), data_root, start, end, None, client, run_id=RUN_ID)

    assert client.calls == []
    assert not (data_root / ".runs").exists()
    assert not (data_root / "raw").exists()
    assert not (data_root / "processed").exists()
    assert not (data_root / "reports").exists()


@pytest.mark.parametrize("bad_run_id", ["20261314T123456Z", "20260230T123456Z"])
def test_invalid_calendar_run_id_has_no_reservation_side_effect(tmp_path: Path, bad_run_id: str) -> None:
    data_root = tmp_path / "data"
    client = FakeClient({"first": _response(), "second": _response()})

    with pytest.raises(ValueError, match="run_id"):
        run_collection(_config(tmp_path), data_root, 2020, 2020, "first", client, run_id=bad_run_id)

    assert not (data_root / ".runs").exists()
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
    assert (data_root / ".runs" / RUN_ID).is_dir()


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


def test_interrupted_run_marker_blocks_reuse_before_fetch(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    marker = data_root / ".runs" / RUN_ID
    marker.mkdir(parents=True)
    client = FakeClient({"first": _response(), "second": _response()})

    with pytest.raises(FileExistsError, match="run_id"):
        run_collection(_config(tmp_path), data_root, 2020, 2020, "first", client, run_id=RUN_ID)

    assert marker.is_dir()
    assert client.calls == []


def test_legacy_artifact_is_reserved_and_rejected(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    leftover = data_root / "raw" / "2026-10-14" / RUN_ID / "first.json"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"earlier run")
    client = FakeClient({"first": _response(), "second": _response()})

    with pytest.raises(FileExistsError, match="run_id"):
        run_collection(_config(tmp_path), data_root, 2020, 2020, "first", client, run_id=RUN_ID)

    assert (data_root / ".runs" / RUN_ID).is_dir()
    assert leftover.read_bytes() == b"earlier run"
    assert client.calls == []


@pytest.mark.parametrize(
    "message,sentinels",
    [
        ("failed at https://example.test/price?session=SESSION_SENTINEL", ("SESSION_SENTINEL",)),
        ("Authorization: Bearer BEARER_SENTINEL; token=TOKEN_SENTINEL", ("BEARER_SENTINEL", "TOKEN_SENTINEL")),
    ],
)
def test_failure_report_never_copies_exception_text(tmp_path: Path, message: str, sentinels: tuple[str, ...]) -> None:
    client = FakeClient({"first": RuntimeError(message), "second": _response()})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, "first", client, run_id=RUN_ID)

    assert result.report["series"][0]["error"] == "RuntimeError: details omitted"
    for sentinel in sentinels:
        assert sentinel not in json.dumps(result.report)
        assert sentinel not in result.report_path.read_text(encoding="utf-8")


def test_concurrent_same_run_id_allows_one_writer_and_preserves_raw_hash(tmp_path: Path) -> None:
    config = _config(tmp_path)
    data_root = tmp_path / "data"
    start = Barrier(3)
    release_first_fetch = Event()
    first_fetch_started = Event()
    lock = Lock()
    response = _response()

    class RacingClient:
        calls = 0

        def fetch(self, series, years):
            with lock:
                self.calls += 1
                call_number = self.calls
            if call_number == 1:
                first_fetch_started.set()
                assert release_first_fetch.wait(5)
            return response

    client = RacingClient()

    def collect():
        start.wait(5)
        return run_collection(config, data_root, 2020, 2020, "first", client, run_id=RUN_ID)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(collect) for _ in range(2)]
        start.wait(5)
        try:
            assert first_fetch_started.wait(5)
            done, _ = wait(futures, timeout=5, return_when=FIRST_COMPLETED)
            assert len(done) == 1
        finally:
            release_first_fetch.set()
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result(timeout=5))
            except FileExistsError as exc:
                outcomes.append(exc)

    assert len([item for item in outcomes if isinstance(item, FileExistsError)]) == 1
    winner = next(item for item in outcomes if not isinstance(item, FileExistsError))
    assert client.calls == 1
    raw_path = data_root / "raw" / "2026-10-14" / RUN_ID / "first.json"
    assert raw_path.read_bytes() == response.raw_bytes
    assert _rows(winner.csv_path)[0]["raw_sha256"] == hashlib.sha256(response.raw_bytes).hexdigest()


@pytest.mark.parametrize("raw", [b"broken JSON SESSION_SENTINEL", b"[]"])
def test_http_200_decode_failure_preserves_exact_raw_bytes(tmp_path: Path, raw: bytes) -> None:
    data_root = tmp_path / "data"
    with ZyctdClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=raw))) as client:
        result = run_collection(_config(tmp_path), data_root, 2020, 2020, "first", client, run_id=RUN_ID)

    raw_path = data_root / "raw" / "2026-10-14" / RUN_ID / "first.json"
    assert result.exit_code == 1
    assert result.report["series"][0]["error"] == (
        "FetchError: JSON root must be an object" if raw == b"[]" else "FetchError: invalid JSON response"
    )
    assert "SESSION_SENTINEL" not in result.report_path.read_text(encoding="utf-8")
    assert raw_path.read_bytes() == raw
    assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == hashlib.sha256(raw).hexdigest()
    assert _rows(result.csv_path) == []


@pytest.mark.parametrize("raw", ["请登录后查看 SESSION_SENTINEL".encode(), "请输入验证码 SESSION_SENTINEL".encode()])
def test_http_200_challenge_response_preserves_exact_raw_bytes(tmp_path: Path, raw: bytes) -> None:
    data_root = tmp_path / "data"
    with ZyctdClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=raw))) as client:
        result = run_collection(_config(tmp_path), data_root, 2020, 2020, "first", client, run_id=RUN_ID)

    raw_path = data_root / "raw" / "2026-10-14" / RUN_ID / "first.json"
    assert result.exit_code == 1
    assert result.report["series"][0]["error"] == "AccessBlocked: access challenge in response"
    assert "SESSION_SENTINEL" not in json.dumps(result.report)
    assert "SESSION_SENTINEL" not in result.report_path.read_text(encoding="utf-8")
    assert raw_path.read_bytes() == raw
    assert _rows(result.csv_path) == []


@pytest.mark.parametrize("retry_after,expected_requests", [(None, 1), ("invalid", 1), ("0", 4)])
def test_rate_limit_aborts_batch_and_marks_later_series_skipped(
    tmp_path: Path, retry_after: str | None, expected_requests: int
) -> None:
    requests = []
    pauses = []
    raw = b"rate limited SESSION_SENTINEL"

    def handler(request):
        requests.append(request)
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        return httpx.Response(429, headers=headers, content=raw)

    data_root = tmp_path / "data"
    with ZyctdClient(transport=httpx.MockTransport(handler), sleeper=lambda _: None) as client:
        result = run_collection(
            _config(tmp_path, ("first", "second", "third")),
            data_root,
            2020,
            2020,
            None,
            client,
            sleeper=pauses.append,
            run_id=RUN_ID,
        )

    assert len(requests) == expected_requests
    assert pauses == []
    assert result.exit_code == 1
    assert (
        result.report["requested_series"],
        result.report["successful_series"],
        result.report["failed_series"],
        result.report["skipped_series"],
    ) == (3, 0, 1, 2)
    assert result.report["series"] == [
        {"series_id": "first", "status": "failed", "error": "RateLimitExceeded: HTTP 429 rate limit"},
        {"series_id": "second", "status": "skipped"},
        {"series_id": "third", "status": "skipped"},
    ]
    assert result.report["requested_series"] == sum(
        result.report[key] for key in ("successful_series", "failed_series", "skipped_series")
    )
    assert json.loads(result.report_path.read_text(encoding="utf-8")) == result.report
    assert "SESSION_SENTINEL" not in json.dumps(result.report)
    assert (data_root / "raw" / "2026-10-14" / RUN_ID / "first.json").read_bytes() == raw
    assert _rows(result.csv_path) == []


def test_access_block_aborts_batch_and_keeps_response_evidence(tmp_path: Path) -> None:
    requests = []
    pauses = []
    raw = b"access denied TOKEN_SENTINEL"

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(403, content=raw)
        return httpx.Response(200, content=_response().raw_bytes)

    data_root = tmp_path / "data"
    with ZyctdClient(transport=httpx.MockTransport(handler)) as client:
        result = run_collection(
            _config(tmp_path, ("first", "second")),
            data_root,
            2020,
            2020,
            None,
            client,
            sleeper=pauses.append,
            run_id=RUN_ID,
        )

    assert len(requests) == 1
    assert pauses == []
    assert result.exit_code == 1
    assert result.report["series"][0] == {
        "series_id": "first", "status": "failed", "error": "AccessBlocked: access blocked (HTTP 403)"
    }
    assert result.report["series"][1] == {"series_id": "second", "status": "skipped"}
    assert (
        result.report["requested_series"],
        result.report["successful_series"],
        result.report["failed_series"],
        result.report["skipped_series"],
    ) == (2, 0, 1, 1)
    assert (data_root / "raw" / "2026-10-14" / RUN_ID / "first.json").read_bytes() == raw
    assert "TOKEN_SENTINEL" not in json.dumps(result.report)
    assert "TOKEN_SENTINEL" not in result.report_path.read_text(encoding="utf-8")
    assert _rows(result.csv_path) == []


def test_response_error_reports_missing_chart_list_without_body(tmp_path: Path) -> None:
    payload = _response().payload
    del payload["data"]["ChartPriceList"]
    raw = b"response body SESSION_SENTINEL"
    client = FakeClient({"first": FetchResult(raw_bytes=raw, payload=payload)})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, "first", client, run_id=RUN_ID)

    assert result.report["series"][0]["error"] == "ResponseError: ChartPriceList must be a list"
    assert "SESSION_SENTINEL" not in json.dumps(result.report)


def test_identity_mismatch_reports_field_without_response_values(tmp_path: Path) -> None:
    payload = _response().payload
    payload["data"]["TodayPriceInfo"]["MName"] = "SESSION_SENTINEL"
    client = FakeClient({"first": FetchResult(raw_bytes=b"SESSION_SENTINEL", payload=payload)})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, "first", client, run_id=RUN_ID)

    assert result.report["series"][0]["error"] == "IdentityMismatch: herb identity mismatch"
    assert "SESSION_SENTINEL" not in json.dumps(result.report)


def test_unrecognized_fetch_error_message_is_omitted(tmp_path: Path) -> None:
    client = FakeClient({"first": FetchError("Authorization: Bearer TOKEN_SENTINEL")})

    result = run_collection(_config(tmp_path), tmp_path / "data", 2020, 2020, "first", client, run_id=RUN_ID)

    assert result.report["series"][0]["error"] == "FetchError: details omitted"
    assert "TOKEN_SENTINEL" not in result.report_path.read_text(encoding="utf-8")
