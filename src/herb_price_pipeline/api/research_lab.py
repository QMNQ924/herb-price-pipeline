"""Serve the validated monthly publication without loading training dependencies."""
import calendar
import os
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import distinct, func, select

from herb_price_pipeline.database.models import PriceObservation

from .dependencies import get_db_session
from .errors import ApiError
from .quality import catalog

router = APIRouter(prefix="/api/v1/research")
SNAPSHOT = Path("config/research_lab.json")
GROUP = Literal["core", "transfer"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Point(Record):
    month: str
    price: float = Field(gt=0)


class Forecast(Record):
    target: str
    h: int = Field(gt=0)
    model: Literal["both", "daily", "balanced"]
    score: float = Field(ge=0, le=1)
    price: float = Field(gt=0)
    actual: float | None = None


class Series(Record):
    code: str
    herb: str
    market: str
    origin: str
    specification: str
    unit_status: str
    group: GROUP
    history: list[Point] = Field(min_length=1)
    forecasts: list[Forecast] = Field(min_length=1)
    series_id: int | None = None
    herb_id: int | None = None


class IndustryPoint(Record):
    as_of: date
    published: date
    value: float = Field(gt=0)
    url: str = Field(pattern=r"^https://www\.zyctd\.com/jiedu/\d+\.html$")


class Factor(Record):
    group: Literal["own", "industry", "quotes", "weather", "policy"]
    delta_mae_pp: float
    min_delta: float
    max_delta: float
    train: int
    test: int
    base_mae_pp: float


class Context(Record):
    setting: Literal["legacy", "expanded", "minus_policy", "minus_area", "minus_weather"]
    features: int
    mae_pp: float
    rmse_pp: float
    first_test_origin: str
    last_test_origin: str
    test_n: int


class Coverage(Record):
    total: int
    weather: int
    policy: int
    area: int


class Comparison(Record):
    period: Literal["replay", "november", "matched", "fixed", "fixed_matched"]
    group: GROUP
    h: int
    model: str
    n: int = Field(gt=0)
    mape: float
    mae: float
    rmse: float
    da: float = Field(ge=0, le=100)
    r2: float | None
    tp: int | None = None
    tn: int | None = None
    fp: int | None = None
    fn: int | None = None


class Publication(Record):
    issued: datetime
    month: str
    series: list[Series]
    industry: list[IndustryPoint] = Field(min_length=1)
    factors: list[Factor] = Field(min_length=5)
    coverage: Coverage
    context: list[Context] = Field(min_length=5)
    comparison: list[Comparison] = Field(min_length=1)

    @model_validator(mode="after")
    def check_targets(self):
        base = date.fromisoformat(self.month + "-01")
        for item in self.series:
            if item.history[-1].month != self.month:
                raise ValueError("inconsistent forecast origin")
            for f in item.forecasts:
                target = date.fromisoformat(f.target + "-01")
                if target <= self.issued.date() or (target.year-base.year)*12+target.month-base.month != f.h:
                    raise ValueError("invalid forecast horizon")
                if f.score < 0.5 and f.price != item.history[-1].price:
                    raise ValueError("inconsistent hold")
        return self


@lru_cache(maxsize=1)
def _validated_publication(content: bytes) -> Publication:
    return Publication.model_validate_json(content)


def read_snapshot(*, shared=False):
    try:
        path = Path(os.getenv("HERB_RESEARCH_LAB", SNAPSHOT))
        content = path.read_bytes()
        # Keep direct readers independent and avoid retaining very large files.
        if shared and len(content) <= 4 * 1024 * 1024:
            return _validated_publication(content)
        return Publication.model_validate_json(content)
    except (OSError, ValueError) as exc:
        raise ApiError(status_code=503, code="RESEARCH_UNAVAILABLE",
                       message="月度研究批次暂不可用") from exc


def actuals(session, ids, target, today):
    """Only score ended months with exactly one observation per calendar day."""
    start = date.fromisoformat(target + "-01")
    days = calendar.monthrange(start.year, start.month)[1]
    end = start + timedelta(days=days)
    if today < end or not ids:
        return {}
    p = PriceObservation
    query = (
        select(p.series_id, func.avg(p.source_price))
        .where(p.series_id.in_(ids), p.quote_date >= start, p.quote_date < end)
        .group_by(p.series_id)
        .having(func.count(distinct(p.quote_date)) == days, func.count(p.id) == days)
    )
    return {sid: float(price) for sid, price in session.execute(query)}


@router.get("/lab", response_model=Publication)
def research_lab(session=Depends(get_db_session)):
    lab = read_snapshot(shared=True)
    identities = {r["code"]: r for r in catalog(session) if r["source"] == "zyctd"}
    visible = []
    for item in lab.series:
        row = identities.get(item.code)
        if row and all(row[k] == getattr(item, k) for k in
                       ("herb", "market", "origin", "specification", "unit_status")):
            visible.append(item.model_copy(update={
                "series_id": row["series_id"], "herb_id": row["herb_id"],
            }))
    ids = [item.series_id for item in visible]
    today = datetime.now(timezone(timedelta(hours=8))).date()
    prices = {t: actuals(session, ids, t, today) for t in {f.target for s in visible for f in s.forecasts}}
    # IDs, visibility and completed-month prices are request-local. Never write
    # them back to the parsed publication, even for concurrent readers.
    for item in visible:
        item.forecasts = [
            f.model_copy(update={"actual": prices[f.target].get(item.series_id)})
            for f in item.forecasts
        ]
    return lab.model_copy(update={"series": visible})
