from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import ApiError, PublicErrorEnvelope
from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    Market,
    PriceObservation,
    PriceSeries,
    Region,
)


router = APIRouter(prefix="/api/v1/prices")

PRICE_QUANTUM = Decimal("0.0001")
PERCENT_QUANTUM = Decimal("0.01")


class PriceRangeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series_id: int
    start_date: date | None = None
    end_date: date | None = None


class PriceTrendQuery(PriceRangeQuery):
    granularity: Literal["day", "month"] = "day"


class PriceDetailsQuery(PriceRangeQuery):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=200)


class PriceSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latest_price: str | None
    latest_date: date | None
    highest_price: str | None
    lowest_price: str | None
    average_price: str | None
    range_change_percent: str | None
    change_7d_percent: str | None
    change_7d_baseline_date: date | None
    change_30d_percent: str | None
    change_30d_baseline_date: date | None
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class PriceTrendPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    price: str
    label: str


class PriceTrendResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[PriceTrendPoint]
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class PriceDetailItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    herb: str
    market: str
    origin: str
    specification: str
    price: str
    display_unit: Literal["元"] = "元"


class PriceDetailsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PriceDetailItem]
    page: int
    page_size: int
    has_previous: bool
    has_next: bool


@dataclass(frozen=True)
class ObservationPoint:
    quote_date: date
    price: Decimal


def percent_change(current: Decimal, baseline: Decimal | None) -> Decimal | None:
    if baseline is None or baseline == 0:
        return None
    return ((current - baseline) / baseline * Decimal("100")).quantize(
        PERCENT_QUANTUM
    )


def monthly_means(points: Sequence[ObservationPoint]) -> list[ObservationPoint]:
    prices_by_month: dict[tuple[int, int], list[Decimal]] = defaultdict(list)
    for point in points:
        prices_by_month[(point.quote_date.year, point.quote_date.month)].append(
            point.price
        )

    return [
        ObservationPoint(
            quote_date=date(year, month, 1),
            price=sum(prices) / Decimal(len(prices)),
        )
        for (year, month), prices in prices_by_month.items()
    ]


def _format_price(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.quantize(PRICE_QUANTUM), ".4f")


def _format_percent(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.quantize(PERCENT_QUANTUM), ".2f")


def _validate_date_range(start_date: date | None, end_date: date | None) -> None:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ApiError(
            status_code=422,
            code="INVALID_DATE_RANGE",
            message="开始日期不能晚于结束日期",
            details={"start_date": start_date, "end_date": end_date},
        )


def _ensure_public_series(session: Session, series_id: int) -> str:
    herb_name = session.scalar(
        select(Herb.name)
        .select_from(PriceSeries)
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .join(Herb, Herb.id == PriceSeries.herb_id)
        .join(
            HerbDisplayConfig,
            HerbDisplayConfig.herb_id == PriceSeries.herb_id,
        )
        .where(
            PriceSeries.id == series_id,
            PriceSeries.enabled.is_(True),
            DataSource.enabled.is_(True),
            Herb.enabled.is_(True),
            HerbDisplayConfig.public_visible.is_(True),
        )
    )
    if herb_name is None:
        raise ApiError(
            status_code=404,
            code="PRICE_SERIES_NOT_FOUND",
            message="未找到指定价格序列",
        )
    return herb_name


def _observation_query(
    series_id: int,
    start_date: date | None,
    end_date: date | None,
) -> Select[tuple[date, Decimal]]:
    statement = select(
        PriceObservation.quote_date,
        PriceObservation.source_price,
    ).where(PriceObservation.series_id == series_id)
    if start_date is not None:
        statement = statement.where(PriceObservation.quote_date >= start_date)
    if end_date is not None:
        statement = statement.where(PriceObservation.quote_date <= end_date)
    return statement.order_by(PriceObservation.quote_date)


def _load_observations(
    session: Session,
    series_id: int,
    start_date: date | None,
    end_date: date | None,
) -> list[ObservationPoint]:
    rows = session.execute(_observation_query(series_id, start_date, end_date))
    return [ObservationPoint(day, price) for day, price in rows]


def _public_price_rows_query(
    series_id: int,
    start_date: date | None,
    end_date: date | None,
) -> Select:
    statement = (
        select(
            PriceObservation.quote_date,
            Herb.name.label("herb"),
            Market.name.label("market"),
            Region.name.label("origin"),
            HerbSpecification.name.label("specification"),
            PriceObservation.source_price,
        )
        .join(PriceSeries, PriceSeries.id == PriceObservation.series_id)
        .join(Herb, Herb.id == PriceSeries.herb_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(
            HerbSpecification,
            HerbSpecification.id == PriceSeries.specification_id,
        )
        .where(PriceObservation.series_id == series_id)
    )
    if start_date is not None:
        statement = statement.where(PriceObservation.quote_date >= start_date)
    if end_date is not None:
        statement = statement.where(PriceObservation.quote_date <= end_date)
    return statement.order_by(PriceObservation.quote_date.desc())


def load_public_price_rows(
    session: Session,
    query: PriceRangeQuery,
    *,
    offset: int = 0,
    limit: int | None = None,
) -> list[PriceDetailItem]:
    _validate_date_range(query.start_date, query.end_date)
    _ensure_public_series(session, query.series_id)
    statement = _public_price_rows_query(
        query.series_id,
        query.start_date,
        query.end_date,
    ).offset(offset)
    if limit is not None:
        statement = statement.limit(limit)
    return [
        PriceDetailItem(
            date=row.quote_date,
            herb=row.herb,
            market=row.market,
            origin=row.origin,
            specification=row.specification,
            price=_format_price(row.source_price),
        )
        for row in session.execute(statement).all()
    ]


def get_price_details(
    session: Session,
    query: PriceDetailsQuery,
) -> PriceDetailsResponse:
    offset = (query.page - 1) * query.page_size
    rows = load_public_price_rows(
        session,
        query,
        offset=offset,
        limit=query.page_size + 1,
    )
    return PriceDetailsResponse(
        items=rows[: query.page_size],
        page=query.page,
        page_size=query.page_size,
        has_previous=query.page > 1,
        has_next=len(rows) > query.page_size,
    )


def _baseline_on_or_before(
    session: Session,
    series_id: int,
    cutoff: date,
) -> ObservationPoint | None:
    row = session.execute(
        select(
            PriceObservation.quote_date,
            PriceObservation.source_price,
        )
        .where(
            PriceObservation.series_id == series_id,
            PriceObservation.quote_date <= cutoff,
        )
        .order_by(PriceObservation.quote_date.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        return None
    return ObservationPoint(quote_date=row.quote_date, price=row.source_price)


def get_price_summary(
    session: Session,
    query: PriceRangeQuery,
) -> PriceSummaryResponse:
    _validate_date_range(query.start_date, query.end_date)
    _ensure_public_series(session, query.series_id)
    # Quotes often stay unchanged for weeks. Transfer one row per price, while
    # retaining Decimal arithmetic (SQLite's AVG would round via binary floats).
    observations = _observation_query(
        query.series_id, query.start_date, query.end_date
    ).order_by(None)
    grouped = observations.with_only_columns(
        PriceObservation.source_price, func.count(),
        func.min(PriceObservation.quote_date), func.max(PriceObservation.quote_date),
    ).group_by(PriceObservation.source_price)
    rows = session.execute(grouped).all()
    if not rows:
        return PriceSummaryResponse(
            latest_price=None,
            latest_date=None,
            highest_price=None,
            lowest_price=None,
            average_price=None,
            range_change_percent=None,
            change_7d_percent=None,
            change_7d_baseline_date=None,
            change_30d_percent=None,
            change_30d_baseline_date=None,
        )

    first_price, _, first_day, _ = min(rows, key=lambda row: row[2])
    last_price, _, _, last_day = max(rows, key=lambda row: row[3])
    latest = ObservationPoint(last_day, last_price)
    prices = [price for price, _, _, _ in rows]
    total = sum(price * count for price, count, _, _ in rows)
    observations_count = sum(count for _, count, _, _ in rows)
    range_change = percent_change(last_price, first_price) if last_day != first_day else None
    baseline_7d = _baseline_on_or_before(
        session,
        query.series_id,
        latest.quote_date - timedelta(days=7),
    )
    baseline_30d = _baseline_on_or_before(
        session,
        query.series_id,
        latest.quote_date - timedelta(days=30),
    )
    return PriceSummaryResponse(
        latest_price=_format_price(latest.price),
        latest_date=latest.quote_date,
        highest_price=_format_price(max(prices)),
        lowest_price=_format_price(min(prices)),
        average_price=_format_price(total / Decimal(observations_count)),
        range_change_percent=_format_percent(range_change),
        change_7d_percent=_format_percent(
            percent_change(latest.price, baseline_7d.price if baseline_7d else None)
        ),
        change_7d_baseline_date=(
            baseline_7d.quote_date if baseline_7d is not None else None
        ),
        change_30d_percent=_format_percent(
            percent_change(latest.price, baseline_30d.price if baseline_30d else None)
        ),
        change_30d_baseline_date=(
            baseline_30d.quote_date if baseline_30d is not None else None
        ),
    )


def get_price_trend(
    session: Session,
    query: PriceTrendQuery,
) -> PriceTrendResponse:
    _validate_date_range(query.start_date, query.end_date)
    _ensure_public_series(session, query.series_id)
    points = _load_observations(
        session,
        query.series_id,
        query.start_date,
        query.end_date,
    )
    if query.granularity == "month":
        points = monthly_means(points)
        label = "月均价格"
    else:
        label = "价格"

    return PriceTrendResponse(
        points=[
            PriceTrendPoint(
                date=point.quote_date,
                price=_format_price(point.price),
                label=label,
            )
            for point in points
        ]
    )


@router.get(
    "/summary",
    response_model=PriceSummaryResponse,
    responses={422: {"model": PublicErrorEnvelope}},
)
def price_summary(
    query: Annotated[PriceRangeQuery, Query()],
    session: Session = Depends(get_db_session),
) -> PriceSummaryResponse:
    return get_price_summary(session, query)


@router.get(
    "/trend",
    response_model=PriceTrendResponse,
    responses={422: {"model": PublicErrorEnvelope}},
)
def price_trend(
    query: Annotated[PriceTrendQuery, Query()],
    session: Session = Depends(get_db_session),
) -> PriceTrendResponse:
    return get_price_trend(session, query)


@router.get(
    "",
    response_model=PriceDetailsResponse,
    responses={
        404: {"model": PublicErrorEnvelope},
        422: {"model": PublicErrorEnvelope},
        500: {"model": PublicErrorEnvelope},
        503: {"model": PublicErrorEnvelope},
    },
)
def price_details(
    query: Annotated[PriceDetailsQuery, Query()],
    session: Session = Depends(get_db_session),
) -> PriceDetailsResponse:
    return get_price_details(session, query)
