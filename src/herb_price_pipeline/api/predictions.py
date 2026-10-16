from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import PublicErrorEnvelope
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
    lower_price: str
    upper_price: str


class PredictionSeriesPreparing(PredictionPreparingStatus):
    points: list[PredictionPoint]


class PredictionSeriesReady(PredictionReadyStatus):
    points: list[PredictionPoint]
    currency: Literal["CNY"] = "CNY"
    display_unit: Literal["元"] = "元"


PredictionStatusResponse = PredictionPreparingStatus | PredictionReadyStatus
PredictionSeriesResponse = PredictionSeriesPreparing | PredictionSeriesReady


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
