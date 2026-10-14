import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from herb_price_pipeline.models import RequestIds, SeriesConfig
from herb_price_pipeline.parser import IdentityMismatch, ResponseError, parse_price_response


FIXTURE = Path(__file__).parent / "fixtures" / "get_spec_price_sample.json"
SERIES = SeriesConfig(
    series_id="zyctd-dangshen-hehuachi-gansu-xiaotiao",
    herb="党参",
    market="荷花池药市",
    origin="甘肃",
    specification="小条",
    unit=None,
    request=RequestIds(
        tcm_id="132",
        product_id=7,
        area_id=510199,
        m_id=15101990001320200,
        mbs_id=13202,
    ),
)
FETCHED_AT = datetime(2026, 10, 14, tzinfo=timezone.utc)
RAW_PATH = Path("raw/response.json")
RAW_SHA256 = "a" * 64


def _payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8-sig"))


def _parse(payload: dict):
    return parse_price_response(
        payload,
        SERIES,
        2020,
        2020,
        FETCHED_AT,
        RAW_PATH,
        RAW_SHA256,
    )


def test_valid_response_parses_sorted_decimal_records() -> None:
    payload = _payload()
    payload["data"]["ChartPriceList"].reverse()
    result = _parse(payload)

    assert [record.quote_date for record in result.records] == [
        date(2020, 1, 1), date(2020, 1, 2), date(2020, 1, 4)
    ]
    assert [record.price for record in result.records] == [
        Decimal("39.0"), Decimal("39.0"), Decimal("40.0")
    ]
    assert all(record.source == "zyctd" for record in result.records)
    assert result.duplicate_count == result.conflict_count == result.isolated_count == 0


def test_wrong_market_identity_raises_labeled_mismatch() -> None:
    payload = _payload()
    payload["data"]["TodayPriceInfo"]["MArea"] = "亳州药市"

    with pytest.raises(IdentityMismatch, match="market"):
        _parse(payload)


def test_duplicate_and_conflicting_dates_are_counted_and_conflicts_removed() -> None:
    payload = _payload()
    rows = payload["data"]["ChartPriceList"]
    rows.extend([
        {"CreateDate": "2020-01-01", "Price": "39.0"},
        {"CreateDate": "2020-01-02", "Price": "41.0"},
        {"CreateDate": "2020-01-02", "Price": "39.0"},
    ])

    result = _parse(payload)

    assert [row.quote_date for row in result.records] == [date(2020, 1, 1), date(2020, 1, 4)]
    assert result.duplicate_count == 2
    assert result.conflict_count == 1


def test_invalid_nonpositive_and_out_of_range_rows_are_isolated() -> None:
    payload = _payload()
    payload["data"]["ChartPriceList"].extend([
        {"CreateDate": "2020-01-05", "Price": 0},
        {"CreateDate": "2020-01-06", "Price": -1},
        {"CreateDate": "not-a-date", "Price": 2},
        {"CreateDate": "2019-12-31", "Price": 2},
        {"CreateDate": "2020-01-07", "Price": "bad"},
        {"CreateDate": "2020-01-08"},
    ])

    result = _parse(payload)

    assert len(result.records) == 3
    assert result.isolated_count == 6


@pytest.mark.parametrize("payload", [[], None, "response"])
def test_non_object_root_is_rejected(payload) -> None:
    with pytest.raises(ResponseError, match="root"):
        _parse(payload)


def test_missing_chart_price_list_is_rejected() -> None:
    payload = _payload()
    del payload["data"]["ChartPriceList"]

    with pytest.raises(ResponseError, match="ChartPriceList"):
        _parse(payload)

def test_identity_comparison_collapses_whitespace_and_metadata_is_preserved() -> None:
    payload = _payload()
    payload["data"]["TodayPriceInfo"].update(
        MName=f" {SERIES.herb} ", MArea=f" {SERIES.market} ", MSpec=f" {SERIES.specification}   {SERIES.origin} "
    )

    result = _parse(payload)
    record = result.records[0]

    assert record.series_id == SERIES.series_id
    assert record.herb == SERIES.herb
    assert record.market == SERIES.market
    assert record.origin == SERIES.origin
    assert record.specification == SERIES.specification
    assert record.unit == ""
    assert record.unit_status == "unknown"
    assert record.fetched_at == FETCHED_AT
    assert record.raw_path == RAW_PATH
    assert record.raw_sha256 == RAW_SHA256


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"code": 1, "data": {}}, "code"),
        ({"code": 0, "data": []}, "data"),
        ({"code": 0, "data": {"TodayPriceInfo": None, "ChartPriceList": None}}, "TodayPriceInfo"),
    ],
)
def test_invalid_response_envelope_is_rejected(payload: dict, message: str) -> None:
    with pytest.raises(ResponseError, match=message):
        _parse(payload)


def test_boolean_response_code_is_not_accepted_as_zero() -> None:
    payload = _payload()
    payload["code"] = False

    with pytest.raises(ResponseError, match="code"):
        _parse(payload)


@pytest.mark.parametrize("prices", [["39.0", "39.0", "41.0"], ["39.0", "41.0", "39.0"]])
def test_duplicate_count_is_order_invariant_for_conflicted_date(prices: list[str]) -> None:
    payload = _payload()
    payload["data"]["ChartPriceList"] = [
        {"CreateDate": "2020-01-02", "Price": price} for price in prices
    ]

    result = _parse(payload)

    assert result.records == ()
    assert result.duplicate_count == 1
    assert result.conflict_count == 1
