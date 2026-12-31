from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import ApiError, PublicErrorEnvelope
from herb_price_pipeline.api.pricing import PRICE_QUANTUM, _validate_date_range
from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    Market,
    PriceObservation,
    PriceSeries,
)


router = APIRouter(prefix="/api/v1/prices")

NO_COMPARABLE_DATA = "暂无同规格跨市场数据"


class MarketComparisonQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    herb_id: int
    origin_id: int
    specification_id: int
    start_date: date | None = None
    end_date: date | None = None


class MarketComparisonItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market_id: int
    market_code: str
    market_name: str
    series_id: int
    price: str


class MarketComparisonResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comparison_date: date | None
    markets: list[MarketComparisonItem]
    highest_price: str | None
    lowest_price: str | None
    spread: str | None
    reason: str | None
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


def _format_price(value: Decimal) -> str:
    return format(value.quantize(PRICE_QUANTUM), ".4f")


def _empty_comparison() -> MarketComparisonResponse:
    return MarketComparisonResponse(
        comparison_date=None,
        markets=[],
        highest_price=None,
        lowest_price=None,
        spread=None,
        reason=NO_COMPARABLE_DATA,
    )


def _ensure_public_herb(session: Session, herb_id: int) -> None:
    public_herb_id = session.scalar(
        select(Herb.id)
        .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == Herb.id)
        .where(
            Herb.id == herb_id,
            Herb.enabled.is_(True),
            HerbDisplayConfig.public_visible.is_(True),
        )
    )
    if public_herb_id is None:
        raise ApiError(
            status_code=404,
            code="HERB_NOT_FOUND",
            message="未找到指定药材",
        )


def get_market_comparison(
    session: Session,
    query: MarketComparisonQuery,
) -> MarketComparisonResponse:
    _validate_date_range(query.start_date, query.end_date)
    _ensure_public_herb(session, query.herb_id)

    candidate_rows = session.execute(
        select(
            PriceSeries.id.label("series_id"),
            Market.id.label("market_id"),
            Market.code.label("market_code"),
            Market.name.label("market_name"),
        )
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .where(
            PriceSeries.herb_id == query.herb_id,
            PriceSeries.origin_region_id == query.origin_id,
            PriceSeries.specification_id == query.specification_id,
            PriceSeries.enabled.is_(True),
            DataSource.enabled.is_(True),
        )
        .order_by(Market.id, PriceSeries.id)
    ).all()

    selected_by_market = {}
    for row in candidate_rows:
        selected_by_market.setdefault(row.market_id, row)
    if len(selected_by_market) < 2:
        return _empty_comparison()

    selected_series_ids = tuple(
        row.series_id for row in selected_by_market.values()
    )
    common_date_query = (
        select(PriceObservation.quote_date)
        .where(PriceObservation.series_id.in_(selected_series_ids))
    )
    if query.start_date is not None:
        common_date_query = common_date_query.where(
            PriceObservation.quote_date >= query.start_date
        )
    if query.end_date is not None:
        common_date_query = common_date_query.where(
            PriceObservation.quote_date <= query.end_date
        )
    # Try the latest indexed date before grouping years of history. We selected
    # one series per market and (series_id, quote_date) is unique.
    newest = common_date_query.order_by(PriceObservation.quote_date.desc()).limit(1).correlate(None)
    prices_query = (
        select(
            Market.id.label("market_id"),
            Market.code.label("market_code"),
            Market.name.label("market_name"),
            PriceSeries.id.label("series_id"),
            PriceObservation.quote_date,
            PriceObservation.source_price.label("price"),
        )
        .join(PriceSeries, PriceSeries.id == PriceObservation.series_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .where(PriceObservation.series_id.in_(selected_series_ids))
        .order_by(Market.id, PriceSeries.id)
    )
    price_rows = session.execute(prices_query.where(
        PriceObservation.quote_date == newest.scalar_subquery()
    )).all()
    if len(price_rows) == 1:
        shared = newest.group_by(PriceObservation.quote_date).having(func.count() >= 2)
        price_rows = session.execute(prices_query.where(
            PriceObservation.quote_date == shared.scalar_subquery()
        )).all()
    if len(price_rows) < 2:
        return _empty_comparison()
    comparison_date = price_rows[0].quote_date
    prices = [row.price for row in price_rows]
    highest = max(prices)
    lowest = min(prices)
    return MarketComparisonResponse(
        comparison_date=comparison_date,
        markets=[
            MarketComparisonItem(
                market_id=row.market_id,
                market_code=row.market_code,
                market_name=row.market_name,
                series_id=row.series_id,
                price=_format_price(row.price),
            )
            for row in price_rows
        ],
        highest_price=_format_price(highest),
        lowest_price=_format_price(lowest),
        spread=_format_price(highest - lowest),
        reason=None,
    )


@router.get(
    "/market-comparison",
    response_model=MarketComparisonResponse,
    responses={
        404: {"model": PublicErrorEnvelope},
        422: {"model": PublicErrorEnvelope},
    },
)
def market_comparison(
    query: Annotated[MarketComparisonQuery, Query()],
    session: Session = Depends(get_db_session),
) -> MarketComparisonResponse:
    return get_market_comparison(session, query)
