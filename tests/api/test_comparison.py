from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete, event, update
from sqlalchemy.orm import Session, sessionmaker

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
from tests.api.conftest import CatalogData


EMPTY_COMPARISON = {
    "comparison_date": None,
    "markets": [],
    "highest_price": None,
    "lowest_price": None,
    "spread": None,
    "reason": "暂无同规格跨市场数据",
    "currency": "CNY",
    "display_unit": "元",
}


@pytest.fixture
def comparable_params(catalog_data: CatalogData) -> dict[str, int]:
    return {
        "herb_id": catalog_data.dangshen_id,
        "origin_id": catalog_data.gansu_region_id,
        "specification_id": catalog_data.dangshen_specification_id,
    }


def add_observation(
    session: Session,
    series_id: int,
    quote_date: date,
    price: str,
) -> None:
    session.add(
        PriceObservation(
            series_id=series_id,
            quote_date=quote_date,
            source_price=Decimal(price),
            unit_status="unknown",
        )
    )


def add_comparable_pair(
    session: Session,
    *,
    source_id: int,
    herb_id: int,
    origin_id: int,
    specification_id: int,
    prefix: str,
) -> None:
    first_market = Market(code=f"{prefix}-first", name=f"{prefix}一号市场")
    second_market = Market(code=f"{prefix}-second", name=f"{prefix}二号市场")
    session.add_all([first_market, second_market])
    session.flush()
    first_series = PriceSeries(
        series_code=f"{prefix}-first-series",
        source_id=source_id,
        herb_id=herb_id,
        market_id=first_market.id,
        origin_region_id=origin_id,
        specification_id=specification_id,
        source_params={},
        unit_status="unknown",
    )
    second_series = PriceSeries(
        series_code=f"{prefix}-second-series",
        source_id=source_id,
        herb_id=herb_id,
        market_id=second_market.id,
        origin_region_id=origin_id,
        specification_id=specification_id,
        source_params={},
        unit_status="unknown",
    )
    session.add_all([first_series, second_series])
    session.flush()
    add_observation(session, first_series.id, date(2026, 1, 10), "901")
    add_observation(session, second_series.id, date(2026, 1, 10), "902")


def test_market_comparison_uses_latest_date_shared_by_two_markets(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        session.execute(
            delete(PriceObservation).where(
                PriceObservation.series_id == catalog_data.bozhou_series_id,
                PriceObservation.quote_date == date(2026, 1, 3),
            )
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json() == {
        "comparison_date": "2026-01-02",
        "markets": [
            {
                "market_id": catalog_data.anguo_market_id,
                "market_code": "anguo",
                "market_name": "安国药市",
                "series_id": catalog_data.anguo_series_id,
                "price": "51.0000",
            },
            {
                "market_id": catalog_data.bozhou_market_id,
                "market_code": "bozhou",
                "market_name": "亳州药市",
                "series_id": catalog_data.bozhou_series_id,
                "price": "50.0000",
            },
        ],
        "highest_price": "51.0000",
        "lowest_price": "50.0000",
        "spread": "1.0000",
        "reason": None,
        "currency": "CNY",
        "display_unit": "元",
    }


def test_market_comparison_ignores_later_date_available_in_only_one_market(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        add_observation(
            session,
            catalog_data.anguo_series_id,
            date(2026, 1, 4),
            "80",
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json()["comparison_date"] == "2026-01-03"
    assert {item["price"] for item in response.json()["markets"]} == {
        "52.0000",
        "53.0000",
    }


def test_market_comparison_excludes_wrong_herb_with_comparable_markets(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        add_comparable_pair(
            session,
            source_id=catalog_data.source_id,
            herb_id=catalog_data.huangqi_id,
            origin_id=catalog_data.gansu_region_id,
            specification_id=catalog_data.dangshen_specification_id,
            prefix="wrong-herb",
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json()["comparison_date"] == "2026-01-03"
    assert {item["series_id"] for item in response.json()["markets"]} == {
        catalog_data.anguo_series_id,
        catalog_data.bozhou_series_id,
    }


def test_market_comparison_excludes_wrong_origin_with_comparable_markets(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        other_origin = Region(code="shanxi", name="山西", level="province")
        session.add(other_origin)
        session.flush()
        add_comparable_pair(
            session,
            source_id=catalog_data.source_id,
            herb_id=catalog_data.dangshen_id,
            origin_id=other_origin.id,
            specification_id=catalog_data.dangshen_specification_id,
            prefix="wrong-origin",
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json()["comparison_date"] == "2026-01-03"
    assert {item["series_id"] for item in response.json()["markets"]} == {
        catalog_data.anguo_series_id,
        catalog_data.bozhou_series_id,
    }


def test_market_comparison_excludes_wrong_specification_with_comparable_markets(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        other_specification = HerbSpecification(
            herb_id=catalog_data.dangshen_id,
            name="大条",
        )
        session.add(other_specification)
        session.flush()
        add_comparable_pair(
            session,
            source_id=catalog_data.source_id,
            herb_id=catalog_data.dangshen_id,
            origin_id=catalog_data.gansu_region_id,
            specification_id=other_specification.id,
            prefix="wrong-specification",
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json()["comparison_date"] == "2026-01-03"
    assert {item["series_id"] for item in response.json()["markets"]} == {
        catalog_data.anguo_series_id,
        catalog_data.bozhou_series_id,
    }


def test_market_comparison_excludes_member_with_disabled_data_source(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        disabled_source = DataSource(
            code="disabled-source",
            name="停用来源",
            enabled=False,
        )
        session.add(disabled_source)
        session.flush()
        session.execute(
            update(PriceSeries)
            .where(PriceSeries.id == catalog_data.bozhou_series_id)
            .values(source_id=disabled_source.id)
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json() == EMPTY_COMPARISON


def test_market_comparison_deduplicates_sources_using_lowest_series_id(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        secondary_source = DataSource(code="secondary", name="备用启用来源")
        session.add(secondary_source)
        session.flush()
        duplicate = PriceSeries(
            series_code="secondary-dangshen-anguo-gansu-zhongtiao",
            source_id=secondary_source.id,
            herb_id=catalog_data.dangshen_id,
            market_id=catalog_data.anguo_market_id,
            origin_region_id=catalog_data.gansu_region_id,
            specification_id=catalog_data.dangshen_specification_id,
            source_params={},
            unit_status="unknown",
        )
        session.add(duplicate)
        session.flush()
        add_observation(session, duplicate.id, date(2026, 1, 3), "999")
        add_observation(session, duplicate.id, date(2026, 1, 4), "999")
        add_observation(
            session,
            catalog_data.bozhou_series_id,
            date(2026, 1, 4),
            "54",
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["comparison_date"] == "2026-01-03"
    assert payload["markets"][0] == {
        "market_id": catalog_data.anguo_market_id,
        "market_code": "anguo",
        "market_name": "安国药市",
        "series_id": min(catalog_data.anguo_series_id, duplicate.id),
        "price": "52.0000",
    }
    assert all(
        "source" not in key
        for market in payload["markets"]
        for key in market
    )


def test_market_comparison_applies_inclusive_date_range(
    client,
    comparable_params: dict[str, int],
) -> None:
    response = client.get(
        "/api/v1/prices/market-comparison",
        params={
            **comparable_params,
            "start_date": "2026-01-02",
            "end_date": "2026-01-02",
        },
    )

    assert response.status_code == 200
    assert response.json()["comparison_date"] == "2026-01-02"


def test_market_comparison_excludes_member_with_disabled_price_series(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(PriceSeries)
            .where(PriceSeries.id == catalog_data.bozhou_series_id)
            .values(enabled=False)
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json() == EMPTY_COMPARISON


def test_market_comparison_returns_empty_when_markets_have_no_common_date(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        session.execute(
            delete(PriceObservation).where(
                PriceObservation.series_id.in_(
                    [
                        catalog_data.anguo_series_id,
                        catalog_data.bozhou_series_id,
                    ]
                )
            )
        )
        add_observation(
            session,
            catalog_data.anguo_series_id,
            date(2026, 1, 1),
            "50",
        )
        add_observation(
            session,
            catalog_data.bozhou_series_id,
            date(2026, 1, 2),
            "51",
        )

    response = client.get(
        "/api/v1/prices/market-comparison", params=comparable_params
    )

    assert response.status_code == 200
    assert response.json() == EMPTY_COMPARISON


def test_market_comparison_returns_empty_for_invalid_public_combination(
    client,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    response = client.get(
        "/api/v1/prices/market-comparison",
        params={
            **comparable_params,
            "specification_id": catalog_data.huangqi_specification_id,
        },
    )

    assert response.status_code == 200
    assert response.json() == EMPTY_COMPARISON


@pytest.mark.parametrize("herb_id", [999999, None])
def test_market_comparison_returns_stable_404_for_non_public_herb(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
    herb_id: int | None,
) -> None:
    if herb_id is None:
        herb_id = catalog_data.dangshen_id
        with session_factory.begin() as session:
            session.execute(
                update(HerbDisplayConfig)
                .where(HerbDisplayConfig.herb_id == herb_id)
                .values(public_visible=False)
            )

    response = client.get(
        "/api/v1/prices/market-comparison",
        params={**comparable_params, "herb_id": herb_id},
    )

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "HERB_NOT_FOUND",
            "message": "未找到指定药材",
            "details": {},
        }
    }


def test_market_comparison_returns_stable_404_for_disabled_herb(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    comparable_params: dict[str, int],
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(Herb)
            .where(Herb.id == catalog_data.dangshen_id)
            .values(enabled=False)
        )

    response = client.get(
        "/api/v1/prices/market-comparison",
        params=comparable_params,
    )

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "HERB_NOT_FOUND",
            "message": "未找到指定药材",
            "details": {},
        }
    }


def test_market_comparison_rejects_reversed_date_range_with_public_error(
    client,
    comparable_params: dict[str, int],
) -> None:
    response = client.get(
        "/api/v1/prices/market-comparison",
        params={
            **comparable_params,
            "start_date": "2026-03-02",
            "end_date": "2026-03-01",
        },
    )

    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "INVALID_DATE_RANGE",
            "message": "开始日期不能晚于结束日期",
            "details": {
                "start_date": "2026-03-02",
                "end_date": "2026-03-01",
            },
        }
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("herb_id", "not-an-int"),
        ("origin_id", "not-an-int"),
        ("specification_id", "not-an-int"),
        ("start_date", "2026-99-99"),
    ],
)
def test_market_comparison_wraps_malformed_params_in_public_error(
    client,
    comparable_params: dict[str, int],
    field: str,
    value: str,
) -> None:
    response = client.get(
        "/api/v1/prices/market-comparison",
        params={**comparable_params, field: value},
    )

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "VALIDATION_ERROR"
    assert payload["error"]["message"] == "请求参数格式不正确"
    assert payload["error"]["details"]["errors"][0]["field"] == field


def test_market_comparison_openapi_has_concrete_models(client) -> None:
    from herb_price_pipeline.api.comparison import MarketComparisonQuery

    document = client.get("/openapi.json").json()
    operation = document["paths"]["/api/v1/prices/market-comparison"]["get"]

    assert operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/MarketComparisonResponse"}
    assert operation["responses"]["422"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    assert operation["responses"]["404"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    assert {parameter["name"] for parameter in operation["parameters"]} == {
        "herb_id",
        "origin_id",
        "specification_id",
        "start_date",
        "end_date",
    }
    assert set(MarketComparisonQuery.model_fields) == {
        "herb_id",
        "origin_id",
        "specification_id",
        "start_date",
        "end_date",
    }
    schemas = document["components"]["schemas"]
    assert set(schemas["MarketComparisonItem"]["properties"]) == {
        "market_id",
        "market_code",
        "market_name",
        "series_id",
        "price",
    }
    assert set(schemas["MarketComparisonResponse"]["properties"]) == {
        "comparison_date",
        "markets",
        "highest_price",
        "lowest_price",
        "spread",
        "reason",
        "currency",
        "display_unit",
    }


def test_market_comparison_uses_at_most_four_select_queries(
    client,
    session_factory: sessionmaker,
    comparable_params: dict[str, int],
) -> None:
    engine = session_factory.kw["bind"]
    select_count = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _many):
        nonlocal select_count
        if statement.lstrip().upper().startswith("SELECT"):
            select_count += 1

    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        response = client.get(
            "/api/v1/prices/market-comparison", params=comparable_params
        )
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)

    assert response.status_code == 200
    assert select_count <= 4
