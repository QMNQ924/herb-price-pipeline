"""Retrospective daily-price events using an uncalibrated initial rule.

Only adjacent calendar-day quotes produce returns. Thresholds use preceding
returns, never the date being evaluated. Prices retain the public yuan display
convention without asserting an unverified weight unit.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from statistics import mean, pstdev
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import ApiError, PublicErrorEnvelope
from herb_price_pipeline.api.pricing import (
    ObservationPoint, PriceRangeQuery, _ensure_public_series, _format_percent,
    _format_price, _load_observations, _validate_date_range,
)
from herb_price_pipeline.database.models import (
    HerbSpecification, Market, PriceObservation, PriceSeries, Region,
)


router = APIRouter(prefix="/api/v1/anomalies")
REFERENCE_DAYS = 60
MIN_REFERENCE_COUNT = 30
MIN_CHANGE_PERCENT = Decimal("5")


class AnomalyContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    herb: str
    market: str
    origin: str
    specification: str


class AnomalyPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    price: str


class AnomalyItem(AnomalyPoint):
    previous_price: str
    change_percent: str
    reference_count: int
    rules: list[Literal["3sigma", "iqr"]]
    sigma_lower: float
    sigma_upper: float
    iqr_lower: float
    iqr_upper: float


class AnomalyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series_id: int
    context: AnomalyContext
    start_date: date
    end_date: date
    data_as_of: date | None
    rule_version: Literal["daily-returns-v1"] = "daily-returns-v1"
    reference_days: Literal[60] = REFERENCE_DAYS
    min_reference_count: Literal[30] = MIN_REFERENCE_COUNT
    min_change_percent: Literal[5] = 5
    evaluated_days: int
    skipped_gap_days: int
    skipped_reference_days: int
    points: list[AnomalyPoint]
    items: list[AnomalyItem]


def _days_before(value: date, days: int) -> date:
    return date.fromordinal(max(1, value.toordinal() - days))


def _quantile(ordered: list[float], fraction: float) -> float:
    """Linear interpolation at (n - 1) * fraction, including constant samples."""
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def detect_anomalies(
    observations: Sequence[ObservationPoint], start_date: date, end_date: date,
) -> tuple[list[AnomalyItem], int, int, int]:
    """Return events and disjoint coverage counts for actual in-range quotes."""
    prices = {point.quote_date: point.price for point in observations}
    history: deque[tuple[date, Decimal]] = deque()
    items = []
    evaluated = skipped_gap = skipped_reference = 0
    for day in sorted(prices):
        if day > end_date:
            break
        price = prices[day]
        previous = prices.get(day - timedelta(days=1)) if day > date.min else None
        if (previous is None or not previous.is_finite() or previous <= 0
                or not price.is_finite() or price <= 0):
            if day >= start_date:
                skipped_gap += 1
            continue
        change = (price - previous) / previous * 100
        reference_start = _days_before(day, REFERENCE_DAYS)
        while history and history[0][0] < reference_start:
            history.popleft()
        # Include today's change only in later days' reference samples.
        count = len(history)
        history.append((day, change))
        if day < start_date:
            continue
        if count < MIN_REFERENCE_COUNT:
            skipped_reference += 1
            continue
        evaluated += 1
        # Keep full decimal precision for the floor; rounding is display-only.
        if abs(change) < MIN_CHANGE_PERCENT:
            continue
        reference = [float(value) for observed, value in history if observed < day]
        center, spread = mean(reference), pstdev(reference)
        sigma_lower, sigma_upper = center - 3 * spread, center + 3 * spread
        ordered = sorted(reference)
        q1, q3 = _quantile(ordered, 0.25), _quantile(ordered, 0.75)
        iqr_lower, iqr_upper = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        rules = []
        if float(change) < sigma_lower or float(change) > sigma_upper:
            rules.append("3sigma")
        if float(change) < iqr_lower or float(change) > iqr_upper:
            rules.append("iqr")
        if rules:
            items.append(AnomalyItem(date=day, price=_format_price(prices[day]),
                previous_price=_format_price(prices[day - timedelta(days=1)]),
                change_percent=_format_percent(change), reference_count=len(reference), rules=rules,
                sigma_lower=sigma_lower, sigma_upper=sigma_upper,
                iqr_lower=iqr_lower, iqr_upper=iqr_upper))
    return list(reversed(items)), evaluated, skipped_gap, skipped_reference


def get_anomalies(session: Session, query: PriceRangeQuery) -> AnomalyResponse:
    return anomaly_window(session, query)[0]


def anomaly_window(
    session: Session, query: PriceRangeQuery, history_days: int = REFERENCE_DAYS + 1,
) -> tuple[AnomalyResponse, list[ObservationPoint]]:
    _validate_date_range(query.start_date, query.end_date)
    herb_name = _ensure_public_series(session, query.series_id)
    latest = session.scalar(select(func.max(PriceObservation.quote_date)).where(
        PriceObservation.series_id == query.series_id))
    end_date = query.end_date or latest or datetime.now(timezone(timedelta(hours=8))).date()
    start_date = query.start_date or _days_before(end_date, 89)
    _validate_date_range(start_date, end_date)
    if (end_date - start_date).days >= 366:
        raise ApiError(status_code=422, code="ANOMALY_RANGE_TOO_LARGE", message="查询范围不能超过366天",
                       details={"start_date": start_date, "end_date": end_date})
    identity = session.execute(select(Market.name.label("market"), Region.name.label("origin"),
        HerbSpecification.name.label("specification")).select_from(PriceSeries)
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(HerbSpecification, HerbSpecification.id == PriceSeries.specification_id)
        .where(PriceSeries.id == query.series_id)).one()
    # The return at start - 60 requires the price from start - 61.
    observations = _load_observations(session, query.series_id,
                                     _days_before(start_date, history_days), end_date)
    items, evaluated, skipped_gap, skipped_reference = detect_anomalies(observations, start_date, end_date)
    return AnomalyResponse(series_id=query.series_id,
        context=AnomalyContext(herb=herb_name, market=identity.market, origin=identity.origin,
                               specification=identity.specification),
        start_date=start_date, end_date=end_date, data_as_of=latest,
        evaluated_days=evaluated, skipped_gap_days=skipped_gap, skipped_reference_days=skipped_reference,
        points=[AnomalyPoint(date=point.quote_date, price=_format_price(point.price))
                for point in observations if start_date <= point.quote_date <= end_date], items=items), observations


@router.get("", response_model=AnomalyResponse,
    responses={404: {"model": PublicErrorEnvelope}, 422: {"model": PublicErrorEnvelope}})
def anomalies(
    query: Annotated[PriceRangeQuery, Query()],
    session: Session = Depends(get_db_session),
) -> AnomalyResponse:
    return get_anomalies(session, query)
