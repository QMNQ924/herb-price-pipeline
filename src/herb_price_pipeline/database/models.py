from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


BIGINT_PK = BigInteger().with_variant(Integer, "sqlite")


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class DataSource(TimestampMixin, Base):
    __tablename__ = "data_source"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Herb(TimestampMixin, Base):
    __tablename__ = "herb"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    pinyin: Mapped[str | None] = mapped_column(String(128))
    aliases: Mapped[list[str] | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    specifications: Mapped[list[HerbSpecification]] = relationship(back_populates="herb")


class Market(TimestampMixin, Base):
    __tablename__ = "market"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(64))
    province: Mapped[str | None] = mapped_column(String(64))
    city: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Region(TimestampMixin, Base):
    __tablename__ = "region"

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("region.id"))
    level: Mapped[str] = mapped_column(String(32), nullable=False)

    parent: Mapped[Region | None] = relationship(remote_side="Region.id")


class HerbSpecification(TimestampMixin, Base):
    __tablename__ = "herb_specification"
    __table_args__ = (
        UniqueConstraint("herb_id", "name", name="uq_herb_specification_herb_name"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    herb_id: Mapped[int] = mapped_column(ForeignKey("herb.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    herb: Mapped[Herb] = relationship(back_populates="specifications")


class PriceSeries(TimestampMixin, Base):
    __tablename__ = "price_series"
    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "herb_id",
            "market_id",
            "origin_region_id",
            "specification_id",
            name="uq_price_series_dimensions",
        ),
        CheckConstraint(
            "unit_status IN ('unknown','verified','converted')",
            name="ck_price_series_unit_status",
        ),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    series_code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_source.id"), nullable=False)
    herb_id: Mapped[int] = mapped_column(ForeignKey("herb.id"), nullable=False)
    market_id: Mapped[int] = mapped_column(ForeignKey("market.id"), nullable=False)
    origin_region_id: Mapped[int] = mapped_column(ForeignKey("region.id"), nullable=False)
    specification_id: Mapped[int] = mapped_column(
        ForeignKey("herb_specification.id"), nullable=False
    )
    source_params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_unit: Mapped[str | None] = mapped_column(String(32))
    unit_status: Mapped[str] = mapped_column(String(16), default="unknown", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    source: Mapped[DataSource] = relationship()
    herb: Mapped[Herb] = relationship()
    market: Mapped[Market] = relationship()
    origin_region: Mapped[Region] = relationship()
    specification: Mapped[HerbSpecification] = relationship()


class HerbDisplayConfig(TimestampMixin, Base):
    __tablename__ = "herb_display_config"

    herb_id: Mapped[int] = mapped_column(
        ForeignKey("herb.id", ondelete="CASCADE"), primary_key=True
    )
    primary_series_id: Mapped[int] = mapped_column(
        ForeignKey("price_series.id"), unique=True, nullable=False
    )
    public_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False)


class PredictionRun(TimestampMixin, Base):
    __tablename__ = "prediction_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','published','failed')",
            name="ck_prediction_run_status",
        ),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class PricePrediction(TimestampMixin, Base):
    __tablename__ = "price_prediction"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "series_id",
            "target_date",
            name="uq_prediction_run_series_date",
        ),
        CheckConstraint(
            "predicted_price > 0", name="ck_prediction_positive"
        ),
        CheckConstraint("lower_price > 0", name="ck_prediction_lower_positive"),
        CheckConstraint("upper_price > 0", name="ck_prediction_upper_positive"),
        CheckConstraint(
            "lower_price <= predicted_price", name="ck_prediction_lower_bound"
        ),
        CheckConstraint(
            "predicted_price <= upper_price", name="ck_prediction_upper_bound"
        ),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("prediction_run.id"), nullable=False
    )
    series_id: Mapped[int] = mapped_column(
        ForeignKey("price_series.id"), nullable=False
    )
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    predicted_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    lower_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    upper_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)


class IngestRun(Base):
    __tablename__ = "ingest_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running','success','partial','failed')",
            name="ck_ingest_run_status",
        ),
        CheckConstraint(
            "task_type IN ('collection','import')", name="ck_ingest_run_task_type"
        ),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    run_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    task_type: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    requested_series_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    inserted_observation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    revised_observation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text)


class RawArtifact(Base):
    __tablename__ = "raw_artifact"
    __table_args__ = (
        UniqueConstraint("run_id", "series_id", name="uq_raw_artifact_run_series"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("ingest_run.id", ondelete="CASCADE"), nullable=False
    )
    series_id: Mapped[int] = mapped_column(ForeignKey("price_series.id"), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)


class PriceObservation(TimestampMixin, Base):
    __tablename__ = "price_observation"
    __table_args__ = (
        UniqueConstraint(
            "series_id", "quote_date", name="uq_price_observation_series_date"
        ),
        CheckConstraint(
            "source_price > 0", name="ck_price_observation_positive_source_price"
        ),
        CheckConstraint(
            "unit_status IN ('unknown','verified','converted')",
            name="ck_price_observation_unit_status",
        ),
        Index("ix_price_observation_date_series", "quote_date", "series_id"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("price_series.id"), nullable=False)
    quote_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    source_unit: Mapped[str | None] = mapped_column(String(32))
    normalized_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    normalized_unit: Mapped[str | None] = mapped_column(String(32))
    unit_status: Mapped[str] = mapped_column(String(16), nullable=False)
    raw_artifact_id: Mapped[int | None] = mapped_column(ForeignKey("raw_artifact.id"))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class PriceRevision(Base):
    __tablename__ = "price_revision"
    __table_args__ = (
        CheckConstraint("old_source_price > 0", name="ck_price_revision_positive_old_price"),
        CheckConstraint("new_source_price > 0", name="ck_price_revision_positive_new_price"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("price_observation.id"), nullable=False
    )
    discovered_run_id: Mapped[int] = mapped_column(
        ForeignKey("ingest_run.id"), nullable=False
    )
    old_source_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    new_source_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    old_source_unit: Mapped[str | None] = mapped_column(String(32))
    new_source_unit: Mapped[str | None] = mapped_column(String(32))
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class SeriesQuality(Base):
    __tablename__ = "series_quality"
    __table_args__ = (
        UniqueConstraint("run_id", "series_id", name="uq_series_quality_run_series"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("ingest_run.id", ondelete="CASCADE"), nullable=False
    )
    series_id: Mapped[int] = mapped_column(ForeignKey("price_series.id"), nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    first_date: Mapped[date | None] = mapped_column(Date)
    last_date: Mapped[date | None] = mapped_column(Date)
    missing_day_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    longest_gap_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conflict_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    isolated_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    distinct_price_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    price_change_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
