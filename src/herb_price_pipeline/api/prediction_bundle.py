from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.errors import ApiError
from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    Market,
    PriceSeries,
    Region,
)


class BundleModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, frozen=True,
    )


def _positive_price(value: str) -> str:
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Price must be a decimal string") from error
    if not number.is_finite() or number <= 0:
        raise ValueError("Price must be finite and positive")
    return value


PositivePrice = Annotated[str, AfterValidator(_positive_price)]
NonEmptyString = Annotated[str, Field(min_length=1, pattern=r"\S")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{64}$")]
NonnegativeMetric = Annotated[float, Field(ge=0)]


class BundleProvenance(BundleModel):
    model_sha256: Sha256
    feature_sha256: Sha256


class BundleValidation(BundleModel):
    sample_count: Annotated[int, Field(gt=0)]
    mae: NonnegativeMetric
    baseline_mae: NonnegativeMetric
    changed_mae: NonnegativeMetric | None
    baseline_changed_mae: NonnegativeMetric | None


class BundleHistoryPoint(BundleModel):
    date: date
    price: PositivePrice


class BundlePredictionPoint(BundleModel):
    target_date: date
    predicted_price: PositivePrice
    lower_price: None
    upper_price: None


class BundleSeries(BundleModel):
    series_code: NonEmptyString
    source: NonEmptyString
    herb: NonEmptyString
    market: NonEmptyString
    origin: NonEmptyString
    specification: NonEmptyString
    unit_status: NonEmptyString
    data_as_of: date
    baseline_price: PositivePrice
    weather_complete: bool
    history: Annotated[tuple[BundleHistoryPoint, ...], Field(min_length=12, max_length=12)]
    points: Annotated[tuple[BundlePredictionPoint, ...], Field(min_length=1, max_length=1)]

    @model_validator(mode="after")
    def validate_weekly_series(self) -> Self:
        if self.history[-1].date != self.data_as_of:
            raise ValueError("History must end at data_as_of")
        if any(
            current.date - previous.date != timedelta(weeks=1)
            for previous, current in zip(self.history, self.history[1:])
        ):
            raise ValueError("History must contain consecutive weekly points")
        if Decimal(self.history[-1].price) != Decimal(self.baseline_price):
            raise ValueError("Baseline must equal the latest historical price")
        if self.points[0].target_date - self.data_as_of != timedelta(weeks=1):
            raise ValueError("Prediction must target the next week")
        return self


class PredictionBundle(BundleModel):
    schema_version: Annotated[int, Field(ge=1, le=1)]
    model_name: NonEmptyString
    model_label: NonEmptyString
    model_version: NonEmptyString
    trained_at: datetime | None
    generated_at: datetime
    provenance: BundleProvenance
    validation: BundleValidation
    series: tuple[BundleSeries, ...]

    @model_validator(mode="after")
    def validate_unique_series(self) -> Self:
        codes = [entry.series_code for entry in self.series]
        if len(codes) != len(set(codes)):
            raise ValueError("Duplicate series_code")
        return self


@lru_cache(maxsize=4)
def _read_bundle(path: str, inode: int, mtime_ns: int, size: int) -> PredictionBundle:
    bundle_path = Path(path)
    content = bundle_path.read_bytes()
    current = bundle_path.stat()
    if (current.st_ino, current.st_mtime_ns, current.st_size) != (inode, mtime_ns, size):
        raise ValueError("Bundle changed while being read")
    return PredictionBundle.model_validate_json(content)


def load_configured_bundle() -> PredictionBundle | None:
    configured_path = os.environ.get("HERB_PREDICTION_BUNDLE")
    if not configured_path:
        return None
    try:
        path = Path(configured_path).resolve()
        metadata = path.stat()
        return _read_bundle(str(path), metadata.st_ino, metadata.st_mtime_ns, metadata.st_size)
    except (OSError, ValueError) as error:
        raise ApiError(
            status_code=503,
            code="PREDICTION_UNAVAILABLE",
            message="预测结果暂时不可用，请稍后重试",
        ) from error


def matching_bundle_series(
    session: Session,
    bundle: PredictionBundle,
    series_id: int | None = None,
) -> dict[int, BundleSeries]:
    entries = {entry.series_code: entry for entry in bundle.series}
    statement = (
        select(
            PriceSeries.id,
            PriceSeries.series_code,
            DataSource.code.label("source"),
            Herb.name.label("herb"),
            Market.name.label("market"),
            Region.name.label("origin"),
            HerbSpecification.name.label("specification"),
            PriceSeries.unit_status,
        )
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .join(Herb, Herb.id == PriceSeries.herb_id)
        .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == PriceSeries.herb_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(HerbSpecification, HerbSpecification.id == PriceSeries.specification_id)
        .where(PriceSeries.enabled.is_(True), DataSource.enabled.is_(True),
               Herb.enabled.is_(True), HerbDisplayConfig.public_visible.is_(True))
    )
    if series_id is None:
        statement = statement.where(PriceSeries.series_code.in_(entries))
    else:
        statement = statement.where(PriceSeries.id == series_id)
    result = {}
    for row in session.execute(statement):
        entry = entries.get(row.series_code)
        # Compare in Python too: database collations may ignore case or spaces.
        if entry is None or any(
            getattr(entry, dimension) != getattr(row, dimension)
            for dimension in (
                "source", "herb", "market", "origin", "specification", "unit_status",
            )
        ):
            continue
        result[row.id] = entry
    return result
