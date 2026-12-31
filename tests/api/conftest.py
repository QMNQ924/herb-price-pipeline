from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.database.models import (
    Base,
    DataSource,
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    Market,
    PriceObservation,
    PriceSeries,
    Region,
)


@dataclass(frozen=True)
class CatalogData:
    source_id: int
    dangshen_id: int
    huangqi_id: int
    anguo_market_id: int
    bozhou_market_id: int
    gansu_region_id: int
    dangshen_specification_id: int
    huangqi_specification_id: int
    anguo_series_id: int
    bozhou_series_id: int
    huangqi_series_id: int


@pytest.fixture
def session_factory() -> Iterator[sessionmaker]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    def enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    event.listen(engine, "connect", enable_foreign_keys)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def catalog_data(session_factory: sessionmaker) -> CatalogData:
    with session_factory.begin() as session:
        source = DataSource(code="zyctd", name="中药材天地网")
        dangshen = Herb(code="dangshen", name="党参")
        huangqi = Herb(code="huangqi", name="黄芪")
        anguo = Market(code="anguo", name="安国药市")
        bozhou = Market(code="bozhou", name="亳州药市")
        gansu = Region(code="gansu", name="甘肃", level="province")
        dangshen_spec = HerbSpecification(herb=dangshen, name="中条")
        huangqi_spec = HerbSpecification(herb=huangqi, name="统货")
        anguo_series = PriceSeries(
            series_code="zyctd-dangshen-anguo-gansu-zhongtiao",
            source=source,
            herb=dangshen,
            market=anguo,
            origin_region=gansu,
            specification=dangshen_spec,
            source_params={"market": "anguo"},
            unit_status="unknown",
        )
        bozhou_series = PriceSeries(
            series_code="zyctd-dangshen-bozhou-gansu-zhongtiao",
            source=source,
            herb=dangshen,
            market=bozhou,
            origin_region=gansu,
            specification=dangshen_spec,
            source_params={"market": "bozhou"},
            unit_status="unknown",
        )
        huangqi_series = PriceSeries(
            series_code="zyctd-huangqi-anguo-gansu-tonghuo",
            source=source,
            herb=huangqi,
            market=anguo,
            origin_region=gansu,
            specification=huangqi_spec,
            source_params={"market": "anguo"},
            unit_status="unknown",
        )
        session.add_all([anguo_series, bozhou_series, huangqi_series])
        session.flush()
        session.add_all(
            [
                HerbDisplayConfig(
                    herb_id=dangshen.id,
                    primary_series_id=anguo_series.id,
                    public_visible=True,
                    display_order=20,
                ),
                HerbDisplayConfig(
                    herb_id=huangqi.id,
                    primary_series_id=huangqi_series.id,
                    public_visible=True,
                    display_order=10,
                ),
            ]
        )
        for series, prices in (
            (anguo_series, ("50", "51", "52")),
            (bozhou_series, ("49", "50", "53")),
        ):
            session.add_all(
                PriceObservation(
                    series_id=series.id,
                    quote_date=date(2026, 1, day),
                    source_price=Decimal(price),
                    unit_status="unknown",
                )
                for day, price in enumerate(prices, start=1)
            )

    return CatalogData(
        source_id=source.id,
        dangshen_id=dangshen.id,
        huangqi_id=huangqi.id,
        anguo_market_id=anguo.id,
        bozhou_market_id=bozhou.id,
        gansu_region_id=gansu.id,
        dangshen_specification_id=dangshen_spec.id,
        huangqi_specification_id=huangqi_spec.id,
        anguo_series_id=anguo_series.id,
        bozhou_series_id=bozhou_series.id,
        huangqi_series_id=huangqi_series.id,
    )


@pytest.fixture
def client(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> Iterator[TestClient]:
    del catalog_data
    with TestClient(create_app(session_factory)) as test_client:
        yield test_client


@pytest.fixture
def research_client(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> Iterator[TestClient]:
    del catalog_data
    with TestClient(create_app(session_factory, local_research=True)) as test_client:
        yield test_client
