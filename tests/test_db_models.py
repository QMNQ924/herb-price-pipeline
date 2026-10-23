from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from herb_price_pipeline.database.models import (
    Base,
    DataSource,
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    IngestRun,
    Market,
    PriceObservation,
    PricePrediction,
    PriceSeries,
    PredictionRun,
    RawArtifact,
    Region,
    SeriesQuality,
)
from herb_price_pipeline.database.session import create_session_factory


EXPECTED_TABLES = {
    "data_source",
    "herb",
    "market",
    "region",
    "herb_specification",
    "price_series",
    "ingest_run",
    "raw_artifact",
    "price_observation",
    "price_revision",
    "series_quality",
    "herb_display_config",
    "prediction_run",
    "price_prediction",
}


@pytest.fixture
def engine():
    value = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(value)
    return value


@pytest.fixture
def session(engine):
    with Session(engine) as value:
        yield value


@pytest.fixture
def seeded_series(session: Session) -> PriceSeries:
    source = DataSource(code="zyctd", name="中药材天地网")
    herb = Herb(code="dangshen", name="党参")
    market = Market(code="anguo", name="安国药市")
    region = Region(code="gansu", name="甘肃", level="province")
    specification = HerbSpecification(herb=herb, name="中条")
    series = PriceSeries(
        series_code="zyctd-dangshen-anguo-gansu-zhongtiao",
        source=source,
        herb=herb,
        market=market,
        origin_region=region,
        specification=specification,
        source_params={"tcmId": "132"},
        unit_status="unknown",
    )
    session.add(series)
    session.commit()
    return series


def test_metadata_contains_core_tables(engine) -> None:
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())


def test_observation_is_unique_per_series_and_date(
    session: Session, seeded_series: PriceSeries
) -> None:
    session.add(
        PriceObservation(
            series_id=seeded_series.id,
            quote_date=date(2026, 1, 1),
            source_price=Decimal("50"),
            unit_status="unknown",
        )
    )
    session.commit()
    session.add(
        PriceObservation(
            series_id=seeded_series.id,
            quote_date=date(2026, 1, 1),
            source_price=Decimal("51"),
            unit_status="unknown",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_series_code_is_unique(session: Session, seeded_series: PriceSeries) -> None:
    session.add(
        PriceSeries(
            series_code=seeded_series.series_code,
            source_id=seeded_series.source_id,
            herb_id=seeded_series.herb_id,
            market_id=seeded_series.market_id,
            origin_region_id=seeded_series.origin_region_id,
            specification_id=seeded_series.specification_id,
            source_params={},
            unit_status="unknown",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_specification_name_is_unique_within_herb(
    session: Session, seeded_series: PriceSeries
) -> None:
    session.add(HerbSpecification(herb_id=seeded_series.herb_id, name="中条"))

    with pytest.raises(IntegrityError):
        session.commit()


def test_artifact_and_quality_are_unique_per_run_and_series(
    session: Session, seeded_series: PriceSeries
) -> None:
    run = IngestRun(run_code="run-1", task_type="import", status="running")
    session.add(run)
    session.flush()
    fetched_at = datetime.now(timezone.utc)
    session.add_all(
        [
            RawArtifact(
                run_id=run.id,
                series_id=seeded_series.id,
                relative_path="data/raw/a.json",
                sha256="a" * 64,
                file_size=10,
                fetched_at=fetched_at,
                content_type="application/json",
            ),
            SeriesQuality(run_id=run.id, series_id=seeded_series.id, record_count=1),
        ]
    )
    session.commit()
    session.add_all(
        [
            RawArtifact(
                run_id=run.id,
                series_id=seeded_series.id,
                relative_path="data/raw/b.json",
                sha256="b" * 64,
                file_size=11,
                fetched_at=fetched_at,
                content_type="application/json",
            ),
            SeriesQuality(run_id=run.id, series_id=seeded_series.id, record_count=2),
        ]
    )

    with pytest.raises(IntegrityError):
        session.commit()


@pytest.mark.parametrize("price", [Decimal("0"), Decimal("-1")])
def test_observation_price_must_be_positive(
    session: Session, seeded_series: PriceSeries, price: Decimal
) -> None:
    session.add(
        PriceObservation(
            series_id=seeded_series.id,
            quote_date=date(2026, 1, 2),
            source_price=price,
            unit_status="unknown",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_observation_rejects_invalid_unit_status(
    session: Session, seeded_series: PriceSeries
) -> None:
    session.add(
        PriceObservation(
            series_id=seeded_series.id,
            quote_date=date(2026, 1, 3),
            source_price=Decimal("50"),
            unit_status="guessed",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_ingest_run_rejects_invalid_status(session: Session) -> None:
    session.add(IngestRun(run_code="run-invalid", task_type="import", status="done"))

    with pytest.raises(IntegrityError):
        session.commit()


def test_prediction_interval_rejects_lower_price_above_prediction(
    session: Session, seeded_series: PriceSeries
) -> None:
    run = PredictionRun(
        model_name="baseline",
        model_version="1",
        status="published",
        generated_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()
    session.add(
        PricePrediction(
            run_id=run.id,
            series_id=seeded_series.id,
            target_date=date(2026, 1, 4),
            predicted_price=Decimal("50"),
            lower_price=Decimal("51"),
            upper_price=Decimal("52"),
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_prediction_interval_rejects_prediction_above_upper_price(
    session: Session, seeded_series: PriceSeries
) -> None:
    run = PredictionRun(
        model_name="baseline",
        model_version="1",
        status="published",
        generated_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()
    session.add(
        PricePrediction(
            run_id=run.id,
            series_id=seeded_series.id,
            target_date=date(2026, 1, 4),
            predicted_price=Decimal("50"),
            lower_price=Decimal("48"),
            upper_price=Decimal("49"),
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


@pytest.mark.parametrize("field", ["predicted_price", "lower_price", "upper_price"])
@pytest.mark.parametrize("invalid_price", [Decimal("0"), Decimal("-1")])
def test_prediction_prices_must_be_positive(
    session: Session,
    seeded_series: PriceSeries,
    field: str,
    invalid_price: Decimal,
) -> None:
    run = PredictionRun(
        model_name="baseline",
        model_version="1",
        status="published",
        generated_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()
    prices = {
        "predicted_price": Decimal("50"),
        "lower_price": Decimal("49"),
        "upper_price": Decimal("51"),
    }
    prices[field] = invalid_price
    session.add(
        PricePrediction(
            run_id=run.id,
            series_id=seeded_series.id,
            target_date=date(2026, 1, 4),
            **prices,
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_prediction_is_unique_per_run_series_and_date(
    session: Session, seeded_series: PriceSeries
) -> None:
    run = PredictionRun(
        model_name="baseline",
        model_version="1",
        status="published",
        generated_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()
    values = {
        "run_id": run.id,
        "series_id": seeded_series.id,
        "target_date": date(2026, 1, 4),
        "predicted_price": Decimal("50"),
        "lower_price": Decimal("49"),
        "upper_price": Decimal("51"),
    }
    session.add(PricePrediction(**values))
    session.commit()
    session.add(PricePrediction(**values))

    with pytest.raises(IntegrityError):
        session.commit()


def test_prediction_run_rejects_invalid_status(session: Session) -> None:
    session.add(
        PredictionRun(
            model_name="baseline",
            model_version="1",
            status="complete",
            generated_at=datetime.now(timezone.utc),
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_display_config_primary_series_is_unique(
    session: Session, seeded_series: PriceSeries
) -> None:
    other_herb = Herb(code="huangqi", name="黄芪")
    session.add(other_herb)
    session.flush()
    session.add_all(
        [
            HerbDisplayConfig(
                herb_id=seeded_series.herb_id,
                primary_series_id=seeded_series.id,
                display_order=1,
            ),
            HerbDisplayConfig(
                herb_id=other_herb.id,
                primary_series_id=seeded_series.id,
                display_order=2,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_display_config_allows_only_one_row_per_herb(
    session: Session, seeded_series: PriceSeries
) -> None:
    other_market = Market(code="bozhou", name="亳州药市")
    other_series = PriceSeries(
        series_code="zyctd-dangshen-bozhou-gansu-zhongtiao",
        source_id=seeded_series.source_id,
        herb_id=seeded_series.herb_id,
        market=other_market,
        origin_region_id=seeded_series.origin_region_id,
        specification_id=seeded_series.specification_id,
        source_params={},
        unit_status="unknown",
    )
    session.add(other_series)
    session.flush()
    session.add_all(
        [
            HerbDisplayConfig(
                herb_id=seeded_series.herb_id,
                primary_series_id=seeded_series.id,
                display_order=1,
            ),
            HerbDisplayConfig(
                herb_id=seeded_series.herb_id,
                primary_series_id=other_series.id,
                display_order=2,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_display_config_defaults_to_public_and_accepts_valid_row(
    session: Session, seeded_series: PriceSeries
) -> None:
    config = HerbDisplayConfig(
        herb_id=seeded_series.herb_id,
        primary_series_id=seeded_series.id,
        display_order=1,
    )
    session.add(config)
    session.commit()

    stored = session.get(HerbDisplayConfig, seeded_series.herb_id)
    assert stored is not None
    assert stored.public_visible is True


def test_session_factory_keeps_loaded_values_after_commit(engine) -> None:
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        herb = Herb(code="huangqi", name="黄芪")
        session.add(herb)
        session.commit()

    assert herb.name == "黄芪"
