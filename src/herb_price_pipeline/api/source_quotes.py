"""Read-only catalogue and quotes for verified public KM and YT series."""
from contextlib import contextmanager, closing
from datetime import date as Date
from html.parser import HTMLParser
import os
from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Path as Param, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, model_validator

router = APIRouter(prefix="/api/v1/sources")
Source = Literal["kmzyw", "yt1998"]
Provider = Literal["zyctd", "kmzyw", "yt1998"]
Price = PositiveInt | PositiveFloat


class ReportFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, str_min_length=1)


class QuoteGroup(ReportFields):
    herb: str
    market: str
    origin: str
    spec: str
    units: dict[Provider, str | None] = Field(min_length=2)
    quotes: dict[Date, dict[Provider, Price]] = Field(min_length=1)

    @model_validator(mode="after")
    def check_sources(self):
        if any(not row or not row.keys() <= self.units.keys() for row in self.quotes.values()):
            raise ValueError("unknown or empty source quote")
        return self


class OriginQuote(ReportFields):
    date: Date
    product: str
    place: str
    price: str = Field(pattern=r"^\d+(\.\d+)?$")
    unit: str
    url: str = Field(pattern=r"^https://www\.cnhnb\.com/hangqing/[a-z0-9]+/$")


class WeeklyPeriod(ReportFields):
    start: Date
    end: Date
    url: str = Field(pattern=r"^https://(www|indices)\.cnfin\.com/[\w./-]+$")


class WeeklyItem(ReportFields):
    herb: str
    spec: str
    prices: list[Price]


class WeeklySample(ReportFields):
    periods: list[WeeklyPeriod] = Field(min_length=1)
    items: list[WeeklyItem] = Field(min_length=1)

    @model_validator(mode="after")
    def check_periods(self):
        if any(len(item.prices) != len(self.periods) for item in self.items):
            raise ValueError("weekly periods and prices differ")
        return self


class ReferenceOffer(ReportFields):
    source: Provider
    unit: str | None
    spec: str
    quotes: dict[Date, Price] = Field(min_length=1)


class ReferenceBasket(ReportFields):
    herb: str
    market: str
    origin: str
    offers: list[ReferenceOffer] = Field(min_length=3)

    @model_validator(mode="after")
    def unique_offers_with_overlap(self):
        days = {}
        seen = set()
        for offer in self.offers:
            key = offer.source, offer.spec
            if key in seen:
                raise ValueError("duplicate source specification")
            seen.add(key)
            days.setdefault(offer.source, set()).update(offer.quotes)
        if len(days) != 3 or not set.intersection(*days.values()):
            raise ValueError("no common reference day")
        return self


class ComparisonData(ReportFields):
    generated: str
    groups: list[QuoteGroup] = Field(min_length=1)
    baskets: list[ReferenceBasket] = Field(default_factory=list)
    unitVerifiedOn: Date | None = None
    origins: list[OriginQuote]
    originCollected: Date | None
    weekly: WeeklySample | None = None


class ReportParser(HTMLParser):
    """Read only the JSON script embedded by the daily report generator."""

    def __init__(self):
        super().__init__()
        self.reading = False
        self.payload = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("id") == "source-data":
            if self.payload is not None or attributes.get("type") != "application/json":
                raise ValueError("ambiguous report data")
            self.reading = True

    def handle_data(self, data):
        if self.reading:
            self.payload = data

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading = False


@router.get("/comparison", response_model_exclude_unset=True)
def source_comparison(request: Request, response: Response) -> ComparisonData:
    response.headers["Cache-Control"] = "no-store"
    data_root = getattr(request.app.state, "data_root", Path(__file__).resolve().parents[3] / "data")
    path = Path(os.environ.get("HERB_SOURCE_COMPARISON", data_root / "daily_sources/comparison.html"))
    try:
        parser = ReportParser()
        parser.feed(path.read_text(encoding="utf-8"))
        parser.close()
        if not parser.payload or parser.reading:
            raise ValueError("incomplete report")
        return ComparisonData.model_validate_json(parser.payload)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "跨站报价对照暂不可用，请稍后重试", headers={"Cache-Control": "no-store"}) from exc


def comparison_report(request: Request):
    data = getattr(request.app.state, "data_root", Path(__file__).resolve().parents[3] / "data")
    report = data / "daily_sources/comparison.html"
    if not report.is_file():
        raise HTTPException(404, "跨站对照数据尚未生成")
    return FileResponse(report, headers={"Cache-Control": "no-cache"})


@contextmanager
def snapshot():
    default = Path(__file__).resolve().parents[3] / "data/daily_sources/public.sqlite3"
    path = Path(os.environ.get("HERB_SOURCE_QUOTES", default)).resolve()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            yield db
    except sqlite3.Error as exc:
        raise HTTPException(503, "来源行情暂不可用") from exc


@router.get("/{source}/catalog")
def list_series(source: Source):
    with snapshot() as db:
        return [dict(r) for r in db.execute("""
            SELECT code,herb,market,origin,specification,frequency,unit FROM catalog
            WHERE source=? ORDER BY herb,frequency,market,origin,specification,code
        """, (source,))]


@router.get("/{source}/quotes/{code}")
def series_quotes(source: Source, code: str = Param(pattern=r"^(kmzyw|yt1998)-[a-f0-9]{20}$")):
    with snapshot() as db:
        row = db.execute("SELECT * FROM catalog WHERE source=? AND code=?", (source,code)).fetchone()
        if not row:
            raise HTTPException(404, "未找到该来源的品规")
        return dict(source=source, code=code, unit=row["unit"], frequency=row["frequency"],
                    points=[dict(date=r[0], price=str(r[1]), partial=bool(r[2])) for r in db.execute(
                        "SELECT period,price,partial FROM quotes WHERE id=? ORDER BY period",(row["id"],))])
