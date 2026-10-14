from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RequestIds:
    tcm_id: str
    product_id: int
    area_id: int
    m_id: int
    mbs_id: int


@dataclass(frozen=True)
class SeriesConfig:
    series_id: str
    herb: str
    market: str
    origin: str
    specification: str
    unit: str | None
    request: RequestIds


@dataclass(frozen=True)
class PriceRecord:
    source: str
    series_id: str
    herb: str
    market: str
    origin: str
    specification: str
    quote_date: date
    price: Decimal
    unit: str
    unit_status: str
    fetched_at: datetime
    raw_path: Path
    raw_sha256: str


@dataclass(frozen=True)
class ParseResult:
    records: tuple[PriceRecord, ...]
    duplicate_count: int
    conflict_count: int
    isolated_count: int


@dataclass(frozen=True)
class FetchResult:
    raw_bytes: bytes
    payload: dict[str, Any]
