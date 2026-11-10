from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import PublicErrorEnvelope
from herb_price_pipeline.api.prediction_bundle import (
    BundleValidation,
    load_configured_bundle,
    matching_bundle_series,
)
from herb_price_pipeline.api.pricing import _ensure_public_series, _format_price
from herb_price_pipeline.database.models import PredictionRun, PricePrediction


router = APIRouter(prefix="/api/v1/predictions")


class PredictionPreparingStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Literal[False] = False
    status: Literal["preparing"] = "preparing"
    message: Literal["预测模型正在准备中"] = "预测模型正在准备中"


class PredictionReadyStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Literal[True] = True
    status: Literal["ready"] = "ready"
    model_name: str
    model_version: str
    trained_at: datetime | None
    generated_at: datetime


class PredictionPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_date: date
    predicted_price: str
    lower_price: str | None
    upper_price: str | None


class PredictionSeriesPreparing(PredictionPreparingStatus):
    points: list[PredictionPoint]


class PredictionSeriesReady(PredictionReadyStatus):
    points: list[PredictionPoint]
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


class ForecastHistoryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    price: str


class ForecastContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    herb: str
    market: str
    origin: str
    specification: str


class PredictionForecast(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_label: str
    data_as_of: date
    horizon_weeks: Literal[1] = 1
    is_stale: bool
    baseline_price: str
    weather_complete: bool
    history: list[ForecastHistoryPoint]
    context: ForecastContext
    validation: BundleValidation


class PredictionBundleSeriesReady(PredictionSeriesReady):
    forecast: PredictionForecast


PredictionStatusResponse = PredictionPreparingStatus | PredictionReadyStatus
PredictionSeriesResponse = (
    PredictionSeriesPreparing | PredictionSeriesReady | PredictionBundleSeriesReady
)


def _latest_successful_run(session: Session) -> PredictionRun | None:
    return session.scalar(
        select(PredictionRun)
        .where(
            PredictionRun.status == "published",
            exists().where(PricePrediction.run_id == PredictionRun.id),
        )
        .order_by(PredictionRun.generated_at.desc(), PredictionRun.id.desc())
        .limit(1)
    )


def _preparing_series() -> PredictionSeriesPreparing:
    return PredictionSeriesPreparing(points=[])


def get_prediction_status(session: Session) -> PredictionStatusResponse:
    bundle = load_configured_bundle()
    if bundle is not None:
        if not matching_bundle_series(session, bundle):
            return PredictionPreparingStatus()
        return PredictionReadyStatus(
            model_name=bundle.model_name,
            model_version=bundle.model_version,
            trained_at=bundle.trained_at,
            generated_at=bundle.generated_at,
        )
    run = _latest_successful_run(session)
    if run is None:
        return PredictionPreparingStatus()
    return PredictionReadyStatus(
        model_name=run.model_name,
        model_version=run.model_version,
        trained_at=run.trained_at,
        generated_at=run.generated_at,
    )


def get_series_prediction(
    session: Session,
    series_id: int,
) -> PredictionSeriesResponse:
    _ensure_public_series(session, series_id)
    bundle = load_configured_bundle()
    if bundle is not None:
        entry = matching_bundle_series(session, bundle, series_id).get(series_id)
        if entry is None:
            return _preparing_series()
        # Shanghai uses UTC+08:00; a fixed zone avoids an OS tzdata dependency.
        today = datetime.now(timezone(timedelta(hours=8))).date()
        return PredictionBundleSeriesReady(
            model_name=bundle.model_name,
            model_version=bundle.model_version,
            trained_at=bundle.trained_at,
            generated_at=bundle.generated_at,
            points=[
                PredictionPoint(
                    target_date=point.target_date,
                    predicted_price=format(Decimal(point.predicted_price), ".4f"),
                    lower_price=None,
                    upper_price=None,
                )
                for point in entry.points
            ],
            forecast=PredictionForecast(
                model_label=bundle.model_label,
                data_as_of=entry.data_as_of,
                is_stale=entry.points[0].target_date < today,
                baseline_price=format(Decimal(entry.baseline_price), ".4f"),
                weather_complete=entry.weather_complete,
                history=[
                    ForecastHistoryPoint(
                        date=point.date, price=format(Decimal(point.price), ".4f"),
                    )
                    for point in entry.history
                ],
                context=ForecastContext(
                    source=entry.source,
                    herb=entry.herb,
                    market=entry.market,
                    origin=entry.origin,
                    specification=entry.specification,
                ),
                validation=bundle.validation,
            ),
        )
    run = _latest_successful_run(session)
    if run is None:
        return _preparing_series()

    rows = session.execute(
        select(
            PricePrediction.target_date,
            PricePrediction.predicted_price,
            PricePrediction.lower_price,
            PricePrediction.upper_price,
        )
        .where(
            PricePrediction.run_id == run.id,
            PricePrediction.series_id == series_id,
        )
        .order_by(PricePrediction.target_date)
    ).all()
    if not rows:
        return _preparing_series()

    return PredictionSeriesReady(
        points=[
            PredictionPoint(
                target_date=row.target_date,
                predicted_price=_format_price(row.predicted_price),
                lower_price=_format_price(row.lower_price),
                upper_price=_format_price(row.upper_price),
            )
            for row in rows
        ],
        model_name=run.model_name,
        model_version=run.model_version,
        trained_at=run.trained_at,
        generated_at=run.generated_at,
    )


@router.get(
    "/status",
    response_model=PredictionStatusResponse,
    responses={
        500: {"model": PublicErrorEnvelope},
        503: {"model": PublicErrorEnvelope},
    },
)
def prediction_status(
    session: Session = Depends(get_db_session),
) -> PredictionStatusResponse:
    return get_prediction_status(session)


@router.get(
    "/{series_id}",
    response_model=PredictionSeriesResponse,
    responses={
        404: {"model": PublicErrorEnvelope},
        422: {"model": PublicErrorEnvelope},
        500: {"model": PublicErrorEnvelope},
        503: {"model": PublicErrorEnvelope},
    },
)
def series_prediction(
    series_id: int = Path(ge=1),
    session: Session = Depends(get_db_session),
) -> PredictionSeriesResponse:
    return get_series_prediction(session, series_id)
