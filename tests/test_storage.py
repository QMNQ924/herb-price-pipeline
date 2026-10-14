import csv
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from herb_price_pipeline.models import PriceRecord
from herb_price_pipeline.storage import CSV_FIELDS, save_raw, write_prices_csv, write_report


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


def test_write_prices_csv_emits_bom_header_and_serialized_fields(tmp_path: Path) -> None:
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
            "raw_path": raw_path.as_posix(),
            "raw_sha256": "a" * 64,
        }
    ]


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
