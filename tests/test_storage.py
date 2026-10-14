import csv
import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from herb_price_pipeline.models import PriceRecord
from herb_price_pipeline import storage
from herb_price_pipeline.storage import CSV_FIELDS, save_raw, validate_data_root, write_prices_csv, write_report


def _record(raw_path: Path) -> PriceRecord:
    return PriceRecord(
        source="zyctd",
        series_id="danggui_01",
        herb="当归",
        market="亳州",
        origin="甘肃",
        specification="统货",
        quote_date=date(2026, 10, 13),
        price=Decimal("145"),
        unit="",
        unit_status="unknown",
        fetched_at=datetime(2026, 10, 14, 2, 30, tzinfo=timezone.utc),
        raw_path=raw_path,
        raw_sha256="a" * 64,
    )


def test_save_raw_preserves_exact_bytes_hash_and_expected_run_path(tmp_path: Path) -> None:
    raw = b'{"name":"\xe5\xbd\x93\xe5\xbd\x92"}\n\x00'
    path, digest = save_raw(tmp_path, "20261014T123456Z", "danggui_01", raw)

    assert path == tmp_path / "raw" / "2026-10-14" / "20261014T123456Z" / "danggui_01.json"
    assert path.read_bytes() == raw
    assert digest == hashlib.sha256(raw).hexdigest()
    assert sorted(p.name for p in path.parent.iterdir()) == ["danggui_01.json"]


def test_write_prices_csv_emits_bom_header_and_serialized_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage, "PROJECT_ROOT", tmp_path)
    raw_path = tmp_path / "raw" / "2026-10-14" / "run" / "danggui_01.json"
    record = _record(raw_path)

    path = write_prices_csv(tmp_path, "20261014T123456Z", [record])

    content = path.read_bytes()
    assert content.startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert list(rows[0]) == CSV_FIELDS
    assert rows == [
        {
            "source": "zyctd",
            "series_id": "danggui_01",
            "herb": "当归",
            "market": "亳州",
            "origin": "甘肃",
            "specification": "统货",
            "quote_date": "2026-10-13",
            "price": "145",
            "unit": "",
            "unit_status": "unknown",
            "fetched_at": "2026-10-14T02:30:00+00:00",
            "raw_path": raw_path.relative_to(tmp_path).as_posix(),
            "raw_sha256": "a" * 64,
        }
    ]


def test_absolute_data_root_csv_raw_path_is_relative_to_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = tmp_path / "project"
    data_root = project_root / "external data"
    project_root.mkdir()
    monkeypatch.setattr(storage, "PROJECT_ROOT", project_root, raising=False)
    raw_bytes = b'{"exact":true}\n'
    raw_path, digest = save_raw(data_root, "20261014T123456Z", "danggui_01", raw_bytes)

    csv_path = write_prices_csv(
        data_root,
        "20261014T123456Z",
        [replace(_record(raw_path), raw_sha256=digest)],
    )

    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        saved_raw_reference = next(csv.DictReader(stream))["raw_path"]
    assert not Path(saved_raw_reference).is_absolute()
    assert (project_root / Path(saved_raw_reference)).resolve() == raw_path.resolve()
    assert raw_path == data_root / "raw" / "2026-10-14" / "20261014T123456Z" / "danggui_01.json"
    assert raw_path.read_bytes() == raw_bytes
    assert digest == hashlib.sha256(raw_bytes).hexdigest()


def test_csv_raw_path_rejects_a_different_windows_drive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage, "PROJECT_ROOT", Path("C:/project"))

    with pytest.raises(ValueError, match="different drives"):
        storage._project_relative_path(Path("D:/data/raw/record.json"))


def test_validate_data_root_accepts_same_drive_and_rejects_different_drive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = Path("C:/project")
    monkeypatch.setattr(storage, "PROJECT_ROOT", project_root)

    validate_data_root(Path("C:/project/data"))
    with pytest.raises(ValueError, match="same drive"):
        validate_data_root(Path("D:/external-data"))


def test_validate_data_root_rejects_relative_paths_without_project_root_anchoring() -> None:
    with pytest.raises(ValueError, match="absolute"):
        validate_data_root(Path("relative-data"))


def test_write_empty_prices_csv_still_has_readable_header(tmp_path: Path) -> None:
    path = write_prices_csv(tmp_path, "20261014T123456Z", [])

    with path.open(encoding="utf-8-sig", newline="") as stream:
        assert next(csv.reader(stream)) == CSV_FIELDS
        assert list(csv.reader(stream)) == []


def test_write_report_preserves_unicode_and_round_trips(tmp_path: Path) -> None:
    report = {"状态": "通过", "herb": "当归", "count": 1}

    path = write_report(tmp_path, "20261014T123456Z", report)

    text = path.read_text(encoding="utf-8")
    assert "当归" in text
    assert json.loads(text) == report


def test_atomic_replacement_leaves_no_temp_files(tmp_path: Path) -> None:
    from herb_price_pipeline.storage import _atomic_write

    target = tmp_path / "nested" / "artifact.bin"
    target.parent.mkdir()
    target.write_bytes(b"old")

    assert _atomic_write(target, b"new") == target
    assert target.read_bytes() == b"new"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("series_id", ["../escaped", "/absolute", "C:\\escape", "SeriesA", "con"])
def test_save_raw_rejects_unsafe_series_id_without_escape(tmp_path: Path, series_id: str) -> None:
    with pytest.raises(ValueError, match="series_id"):
        save_raw(tmp_path, "20261014T123456Z", series_id, b"data")

    assert not (tmp_path.parent / "escaped.json").exists()
    assert not (tmp_path / "raw").exists()


@pytest.mark.parametrize("run_id", ["../outside", "20261014", "20261014T12345Z", "20261014T123456z", "20261314T123456Z", "20260230T123456Z"])
@pytest.mark.parametrize("writer", ["raw", "csv", "report"])
def test_writers_reject_invalid_run_id_without_escape(tmp_path: Path, run_id: str, writer: str) -> None:
    with pytest.raises(ValueError, match="run_id"):
        if writer == "raw":
            save_raw(tmp_path, run_id, "danggui_01", b"data")
        elif writer == "csv":
            write_prices_csv(tmp_path, run_id, [])
        else:
            write_report(tmp_path, run_id, {})

    assert not (tmp_path.parent / "outside").exists()
    assert list(tmp_path.iterdir()) == []


def test_atomic_write_failure_preserves_destination_and_cleans_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "artifact.bin"
    target.write_bytes(b"old")

    def fail_replace(source: Path, destination: Path) -> None:
        raise PermissionError("destination is busy")

    monkeypatch.setattr(storage.os, "replace", fail_replace)
    with pytest.raises(PermissionError, match="destination is busy"):
        storage._atomic_write(target, b"new")

    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]
