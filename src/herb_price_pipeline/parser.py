from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .models import ParseResult, PriceRecord, SeriesConfig


class ResponseError(ValueError):
    """Raised when the upstream response does not have the expected shape."""


class IdentityMismatch(ResponseError):
    """Raised when the response identifies a different herb price series."""


def _normalize_identity(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def parse_price_response(
    payload: Any,
    series: SeriesConfig,
    start_year: int,
    end_year: int,
    fetched_at: datetime,
    raw_path: Path,
    raw_sha256: str,
) -> ParseResult:
    if not isinstance(payload, dict):
        raise ResponseError("response root must be an object")
    if type(payload.get("code")) is not int or payload["code"] != 0:
        raise ResponseError("response code must equal 0")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("response data must be an object")
    identity = data.get("TodayPriceInfo")
    if not isinstance(identity, dict):
        raise ResponseError("TodayPriceInfo must be an object")

    expected = {
        "herb": ("MName", series.herb),
        "market": ("MArea", series.market),
        "specification": ("MSpec", f"{series.specification} {series.origin}"),
    }
    for label, (key, expected_value) in expected.items():
        actual = _normalize_identity(identity.get(key))
        wanted = _normalize_identity(expected_value)
        if actual != wanted:
            raise IdentityMismatch(f"{label} identity mismatch: expected {wanted!r}, got {actual!r}")

    rows = data.get("ChartPriceList")
    if not isinstance(rows, list):
        raise ResponseError("ChartPriceList must be a list")

    observations: dict[date, dict[Decimal, int]] = {}
    isolated_count = 0

    for row in rows:
        if not isinstance(row, dict):
            isolated_count += 1
            continue
        try:
            quote_date = date.fromisoformat(row.get("CreateDate"))
        except (TypeError, ValueError):
            isolated_count += 1
            continue
        if not start_year <= quote_date.year <= end_year:
            isolated_count += 1
            continue
        try:
            price = Decimal(str(row.get("Price")))
            if not price.is_finite() or price <= 0:
                isolated_count += 1
                continue
        except (InvalidOperation, ValueError, TypeError):
            isolated_count += 1
            continue

        date_prices = observations.setdefault(quote_date, {})
        date_prices[price] = date_prices.get(price, 0) + 1

    duplicate_count = sum(
        count - 1
        for date_prices in observations.values()
        for count in date_prices.values()
    )
    conflicted = {
        quote_date
        for quote_date, date_prices in observations.items()
        if len(date_prices) > 1
    }
    normalized_prices = [
        (quote_date, next(iter(date_prices)))
        for quote_date, date_prices in observations.items()
        if quote_date not in conflicted
    ]
    unit = series.unit or ""
    records = tuple(
        PriceRecord(
            source="zyctd",
            series_id=series.series_id,
            herb=series.herb,
            market=series.market,
            origin=series.origin,
            specification=series.specification,
            quote_date=quote_date,
            price=price,
            unit=unit,
            unit_status="known" if series.unit else "unknown",
            fetched_at=fetched_at,
            raw_path=raw_path,
            raw_sha256=raw_sha256,
        )
        for quote_date, price in sorted(normalized_prices)
    )
    return ParseResult(
        records=records,
        duplicate_count=duplicate_count,
        conflict_count=len(conflicted),
        isolated_count=isolated_count,
    )
