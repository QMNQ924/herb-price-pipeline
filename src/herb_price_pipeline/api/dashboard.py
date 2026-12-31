from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.catalog import HerbCatalogEntry, list_configured_herbs
from herb_price_pipeline.api.comparison import (
    MarketComparisonQuery,
    MarketComparisonResponse,
    get_market_comparison,
)
from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import ApiError, PublicErrorEnvelope
from herb_price_pipeline.api.pricing import (
    ObservationPoint,
    PriceRangeQuery,
    PriceSummaryResponse,
    PriceTrendPoint,
    PriceTrendQuery,
    _format_percent,
    _format_price,
    get_price_summary,
    get_price_trend,
    percent_change,
)
from herb_price_pipeline.api.predictions import (
    PredictionSeriesResponse,
    get_series_prediction,
)
from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbSpecification,
    Market,
    PriceObservation,
    PriceSeries,
    Region,
)


router = APIRouter(prefix="/api/v1")

RankingPeriod = Literal["7d", "30d"]
TrendRange = Literal["1m", "3m", "1y", "all"]


class RankingQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: RankingPeriod = "30d"


class RankingItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    herb_id: int
    herb_code: str
    herb_name: str
    series_id: int
    latest_price: str
    latest_date: date
    baseline_date: date
    change_percent: str
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class RankingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: RankingPeriod
    items: list[RankingItem]
    missing_count: int
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class DashboardQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    herb_id: int
    trend_range: TrendRange = "1y"


class DashboardTrendResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    range: TrendRange
    points: list[PriceTrendPoint]
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class QuoteSeriesContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market_name: str
    origin_name: str
    specification_name: str


class HerbOverviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    herb_id: int
    herb_code: str
    herb_name: str
    series_id: int
    series_context: QuoteSeriesContext | None
    latest_price: str | None
    latest_date: date | None
    change_30d_percent: str | None
    change_30d_baseline_date: date | None
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class DashboardResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    herb: HerbCatalogEntry
    summary: PriceSummaryResponse
    trend: DashboardTrendResponse
    market_comparison: MarketComparisonResponse
    ranking: RankingResponse
    herb_overview: list[HerbOverviewItem]
    prediction: PredictionSeriesResponse | None
    data_as_of: date | None


@dataclass(frozen=True)
class PrimarySeriesHistory:
    origin_id: int
    specification_id: int
    context: QuoteSeriesContext
    points: tuple[ObservationPoint, ...]


def _load_primary_histories(
    session: Session,
    herbs: list[HerbCatalogEntry],
    period_days: int = 30,
) -> dict[int, PrimarySeriesHistory]:
    series_ids = [herb.primary_series_id for herb in herbs]
    if not series_ids:
        return {}

    # Two indexed seeks per series, even for sparse or differently dated histories.
    latest_id = (
        select(PriceObservation.id)
        .where(PriceObservation.series_id == PriceSeries.id)
        .order_by(PriceObservation.quote_date.desc())
        .limit(1)
        .correlate(PriceSeries)
    )
    series_rows = session.execute(
        select(
            PriceSeries.id,
            PriceSeries.origin_region_id,
            PriceSeries.specification_id,
            Market.name.label("market_name"),
            Region.name.label("origin_name"),
            HerbSpecification.name.label("specification_name"),
            PriceObservation.quote_date,
            PriceObservation.source_price,
        )
        .select_from(PriceSeries)
        .outerjoin(PriceObservation, PriceObservation.id == latest_id.scalar_subquery())
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .join(Herb, Herb.id == PriceSeries.herb_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(HerbSpecification, HerbSpecification.id == PriceSeries.specification_id)
        .where(
            PriceSeries.id.in_(series_ids),
            PriceSeries.enabled.is_(True),
            DataSource.enabled.is_(True),
            Herb.enabled.is_(True),
        )
    ).all()
    if not series_rows:
        return {}

    cutoffs = {
        row.id: row.quote_date - timedelta(days=period_days)
        for row in series_rows if row.quote_date is not None
    }
    points_by_series: dict[int, list[ObservationPoint]] = {row.id: [] for row in series_rows}
    if cutoffs:
        baseline = latest_id.where(
            PriceObservation.quote_date <= case(cutoffs, value=PriceSeries.id)
        )
        rows = session.execute(
            select(PriceSeries.id, PriceObservation.quote_date, PriceObservation.source_price)
            .select_from(PriceSeries)
            .join(PriceObservation, PriceObservation.id == baseline.scalar_subquery())
            .where(PriceSeries.id.in_(cutoffs.keys()))
        )
        for row in rows:
            points_by_series[row.id].append(ObservationPoint(row.quote_date, row.source_price))
    for row in series_rows:
        if row.quote_date is not None:
            points_by_series[row.id].append(ObservationPoint(row.quote_date, row.source_price))

    return {
        row.id: PrimarySeriesHistory(
            origin_id=row.origin_region_id,
            specification_id=row.specification_id,
            context=QuoteSeriesContext(
                market_name=row.market_name,
                origin_name=row.origin_name,
                specification_name=row.specification_name,
            ),
            points=tuple(points_by_series[row.id]),
        )
        for row in series_rows
    }


def _baseline_on_or_before(
    points: tuple[ObservationPoint, ...],
    cutoff: date,
) -> ObservationPoint | None:
    return next(
        (point for point in reversed(points) if point.quote_date <= cutoff),
        None,
    )


def get_rankings(
    session: Session,
    period: RankingPeriod,
    *,
    herbs: list[HerbCatalogEntry] | None = None,
    histories: dict[int, PrimarySeriesHistory] | None = None,
) -> RankingResponse:
    public_herbs = herbs if herbs is not None else list_configured_herbs(session)
    period_days = 7 if period == "7d" else 30
    primary_histories = (
        histories
        if histories is not None
        else _load_primary_histories(session, public_herbs, period_days)
    )
    display_position = {
        herb.id: position for position, herb in enumerate(public_herbs)
    }
    ranked: list[tuple[Decimal, RankingItem]] = []
    missing_count = 0

    for herb in public_herbs:
        history = primary_histories.get(herb.primary_series_id)
        if history is None or not history.points:
            missing_count += 1
            continue
        latest = history.points[-1]
        baseline = _baseline_on_or_before(
            history.points,
            latest.quote_date - timedelta(days=period_days),
        )
        change = percent_change(
            latest.price,
            baseline.price if baseline is not None else None,
        )
        if baseline is None or change is None:
            missing_count += 1
            continue
        ranked.append(
            (
                change,
                RankingItem(
                    herb_id=herb.id,
                    herb_code=herb.code,
                    herb_name=herb.name,
                    series_id=herb.primary_series_id,
                    latest_price=_format_price(latest.price),
                    latest_date=latest.quote_date,
                    baseline_date=baseline.quote_date,
                    change_percent=_format_percent(change),
                ),
            )
        )

    ranked.sort(
        key=lambda entry: (
            -entry[0],
            display_position[entry[1].herb_id],
            entry[1].herb_id,
        )
    )
    return RankingResponse(
        period=period,
        items=[item for _, item in ranked],
        missing_count=missing_count,
    )


def _build_overview(
    herbs: list[HerbCatalogEntry],
    histories: dict[int, PrimarySeriesHistory],
) -> list[HerbOverviewItem]:
    overview: list[HerbOverviewItem] = []
    for herb in herbs:
        history = histories.get(herb.primary_series_id)
        latest = history.points[-1] if history is not None and history.points else None
        baseline = (
            _baseline_on_or_before(
                history.points,
                latest.quote_date - timedelta(days=30),
            )
            if history is not None and latest is not None
            else None
        )
        change = (
            percent_change(latest.price, baseline.price)
            if latest is not None and baseline is not None
            else None
        )
        overview.append(
            HerbOverviewItem(
                herb_id=herb.id,
                herb_code=herb.code,
                herb_name=herb.name,
                series_id=herb.primary_series_id,
                latest_price=_format_price(latest.price if latest else None),
                series_context=history.context if history is not None else None,
                latest_date=latest.quote_date if latest else None,
                change_30d_percent=_format_percent(change),
                change_30d_baseline_date=(
                    baseline.quote_date if baseline is not None else None
                ),
            )
        )
    return overview


def _trend_start(data_as_of: date, trend_range: TrendRange) -> date | None:
    days = {"1m": 30, "3m": 90, "1y": 365}.get(trend_range)
    return data_as_of - timedelta(days=days) if days is not None else None


def get_dashboard(
    session: Session,
    query: DashboardQuery,
) -> DashboardResponse:
    herbs = list_configured_herbs(session)
    selected = next((herb for herb in herbs if herb.id == query.herb_id), None)
    if selected is None:
        raise ApiError(
            status_code=404,
            code="HERB_NOT_FOUND",
            message="未找到指定药材",
        )

    summary = get_price_summary(
        session,
        PriceRangeQuery(series_id=selected.primary_series_id),
    )
    data_as_of = summary.latest_date
    trend_response = get_price_trend(
        session,
        PriceTrendQuery(
            series_id=selected.primary_series_id,
            start_date=(
                _trend_start(data_as_of, query.trend_range)
                if data_as_of is not None
                else None
            ),
            end_date=data_as_of,
            granularity="day",
        ),
    )

    histories = _load_primary_histories(session, herbs)
    selected_history = histories.get(selected.primary_series_id)
    if selected_history is None:
        raise ApiError(
            status_code=404,
            code="PRICE_SERIES_NOT_FOUND",
            message="未找到指定价格序列",
        )
    comparison = get_market_comparison(
        session,
        MarketComparisonQuery(
            herb_id=selected.id,
            origin_id=selected_history.origin_id,
            specification_id=selected_history.specification_id,
            end_date=data_as_of,
        ),
    )
    ranking = get_rankings(
        session,
        "30d",
        herbs=herbs,
        histories=histories,
    )
    try:
        prediction = get_series_prediction(session, selected.primary_series_id)
    except ApiError as error:
        if error.code != "PREDICTION_UNAVAILABLE":
            raise
        # A missing model artifact must not hide otherwise available history.
        prediction = None
    return DashboardResponse(
        herb=selected,
        summary=summary,
        trend=DashboardTrendResponse(
            range=query.trend_range,
            points=trend_response.points,
        ),
        market_comparison=comparison,
        ranking=ranking,
        herb_overview=_build_overview(herbs, histories),
        prediction=prediction,
        data_as_of=data_as_of,
    )


@router.get(
    "/rankings",
    response_model=RankingResponse,
    responses={422: {"model": PublicErrorEnvelope}},
)
def rankings(
    query: Annotated[RankingQuery, Query()],
    session: Session = Depends(get_db_session),
) -> RankingResponse:
    return get_rankings(session, query.period)


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    responses={
        404: {"model": PublicErrorEnvelope},
        422: {"model": PublicErrorEnvelope},
    },
)
def dashboard(
    query: Annotated[DashboardQuery, Query()],
    session: Session = Depends(get_db_session),
) -> DashboardResponse:
    return get_dashboard(session, query)
