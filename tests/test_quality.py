from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from herb_price_pipeline.models import PriceRecord
from herb_price_pipeline.quality import build_quality


def _record(quote_date: date, price: str) -> PriceRecord:
    return PriceRecord(
        source="zyctd",
        series_id="series",
        herb="党参",
        market="荷花池药市",
        origin="甘肃",
        specification="小条",
        quote_date=quote_date,
        price=Decimal(price),
        unit="公斤",
        unit_status="known",
        fetched_at=datetime(2024, 7, 16, tzinfo=timezone.utc),
        raw_path=Path("raw.json"),
        raw_sha256="a" * 64,
    )


def test_build_quality_reports_missing_days_prices_and_counters() -> None:
    records = (
        _record(date(2024, 7, 12), "145"),
        _record(date(2024, 7, 13), "145"),
        _record(date(2024, 7, 15), "140"),
    )

    result = build_quality(records, duplicate_count=2, conflict_count=1, isolated_count=3)

    assert result == {
        "record_count": 3,
        "first_date": "2024-07-12",
        "last_date": "2024-07-15",
        "missing_days": 1,
        "max_gap_days": 1,
        "gaps": [{"from": "2024-07-13", "to": "2024-07-15", "missing_days": 1}],
        "duplicate_count": 2,
        "conflict_count": 1,
        "isolated_count": 3,
        "distinct_prices": 2,
        "price_changes": 1,
    }


def test_build_quality_handles_empty_records() -> None:
    result = build_quality((), duplicate_count=0, conflict_count=0, isolated_count=0)

    assert result == {
        "record_count": 0,
        "first_date": None,
        "last_date": None,
        "missing_days": 0,
        "max_gap_days": 0,
        "gaps": [],
        "duplicate_count": 0,
        "conflict_count": 0,
        "isolated_count": 0,
        "distinct_prices": 0,
        "price_changes": 0,
    }


def test_build_quality_reports_each_noncontiguous_gap() -> None:
    records = (
        _record(date(2024, 7, 1), "10"),
        _record(date(2024, 7, 3), "10"),
        _record(date(2024, 7, 7), "12"),
    )

    result = build_quality(records, duplicate_count=0, conflict_count=0, isolated_count=0)

    assert result["missing_days"] == 4
    assert result["max_gap_days"] == 3
    assert result["gaps"] == [
        {"from": "2024-07-01", "to": "2024-07-03", "missing_days": 1},
        {"from": "2024-07-03", "to": "2024-07-07", "missing_days": 3},
    ]
