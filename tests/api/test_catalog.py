from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    PriceSeries,
)
from tests.api.conftest import CatalogData


def test_herbs_returns_public_entries_in_display_order(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": catalog_data.huangqi_id,
            "code": "huangqi",
            "name": "黄芪",
            "primary_series_id": catalog_data.huangqi_series_id,
        },
        {
            "id": catalog_data.dangshen_id,
            "code": "dangshen",
            "name": "党参",
            "primary_series_id": catalog_data.anguo_series_id,
        },
    ]


def test_herbs_does_not_expose_internal_metadata(client) -> None:
    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert all(
        set(item) == {"id", "code", "name", "primary_series_id"}
        for item in response.json()
    )


def test_herbs_excludes_non_public_entries(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(HerbDisplayConfig)
            .where(HerbDisplayConfig.herb_id == catalog_data.huangqi_id)
            .values(public_visible=False)
        )

    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [catalog_data.dangshen_id]


def test_herbs_excludes_disabled_herbs(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(Herb)
            .where(Herb.id == catalog_data.huangqi_id)
            .values(enabled=False)
        )

    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [catalog_data.dangshen_id]


def test_herbs_excludes_entries_with_disabled_primary_series(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(PriceSeries)
            .where(PriceSeries.id == catalog_data.huangqi_series_id)
            .values(enabled=False)
        )

    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [catalog_data.dangshen_id]


def test_herbs_excludes_entries_with_disabled_primary_data_source(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(DataSource)
            .where(DataSource.id == catalog_data.source_id)
            .values(enabled=False)
        )

    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert response.json() == []


def test_filters_return_only_exact_existing_combinations(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    assert response.status_code == 200
    assert response.json() == {
        "markets": [
            {
                "id": catalog_data.anguo_market_id,
                "code": "anguo",
                "name": "安国药市",
            },
            {
                "id": catalog_data.bozhou_market_id,
                "code": "bozhou",
                "name": "亳州药市",
            },
        ],
        "origins": [
            {
                "id": catalog_data.gansu_region_id,
                "code": "gansu",
                "name": "甘肃",
            }
        ],
        "specifications": [
            {"id": catalog_data.dangshen_specification_id, "name": "中条"}
        ],
        "combinations": [
            {
                "series_id": catalog_data.anguo_series_id,
                "market_id": catalog_data.anguo_market_id,
                "market_code": "anguo",
                "market_name": "安国药市",
                "origin_id": catalog_data.gansu_region_id,
                "origin_code": "gansu",
                "origin_name": "甘肃",
                "specification_id": catalog_data.dangshen_specification_id,
                "specification_name": "中条",
            },
            {
                "series_id": catalog_data.bozhou_series_id,
                "market_id": catalog_data.bozhou_market_id,
                "market_code": "bozhou",
                "market_name": "亳州药市",
                "origin_id": catalog_data.gansu_region_id,
                "origin_code": "gansu",
                "origin_name": "甘肃",
                "specification_id": catalog_data.dangshen_specification_id,
                "specification_name": "中条",
            },
        ],
    }


def test_filters_exclude_disabled_series(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(PriceSeries)
            .where(PriceSeries.id == catalog_data.bozhou_series_id)
            .values(enabled=False)
        )

    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    assert response.status_code == 200
    payload = response.json()
    assert [item["id"] for item in payload["markets"]] == [
        catalog_data.anguo_market_id
    ]
    assert [item["series_id"] for item in payload["combinations"]] == [
        catalog_data.anguo_series_id
    ]


def test_filters_do_not_leak_series_from_another_herb(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    returned_ids = {item["series_id"] for item in response.json()["combinations"]}
    assert catalog_data.huangqi_series_id not in returned_ids
    assert returned_ids == {
        catalog_data.anguo_series_id,
        catalog_data.bozhou_series_id,
    }


def test_filters_choose_lowest_series_id_for_duplicate_public_dimensions(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        secondary_source = DataSource(code="secondary", name="备用启用来源")
        session.add(secondary_source)
        session.flush()
        duplicate_series = PriceSeries(
            series_code="secondary-dangshen-anguo-gansu-zhongtiao",
            source_id=secondary_source.id,
            herb_id=catalog_data.dangshen_id,
            market_id=catalog_data.anguo_market_id,
            origin_region_id=catalog_data.gansu_region_id,
            specification_id=catalog_data.dangshen_specification_id,
            source_params={},
            unit_status="unknown",
        )
        session.add(duplicate_series)
        session.flush()
        duplicate_series_id = duplicate_series.id
        session.execute(
            update(HerbDisplayConfig)
            .where(HerbDisplayConfig.herb_id == catalog_data.dangshen_id)
            .values(primary_series_id=duplicate_series_id)
        )

    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    assert response.status_code == 200
    matching = [
        item
        for item in response.json()["combinations"]
        if item["market_id"] == catalog_data.anguo_market_id
        and item["origin_id"] == catalog_data.gansu_region_id
        and item["specification_id"] == catalog_data.dangshen_specification_id
    ]
    assert [item["series_id"] for item in matching] == [
        min(catalog_data.anguo_series_id, duplicate_series_id)
    ]
    assert all("source_id" not in item and "source" not in item for item in matching)
    assert response.json()["primary_combination"]["series_id"] == duplicate_series_id


def test_filters_exclude_series_from_disabled_data_sources(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(DataSource)
            .where(DataSource.id == catalog_data.source_id)
            .values(enabled=False)
        )

    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    assert response.status_code == 200
    assert response.json() == {
        "markets": [],
        "origins": [],
        "specifications": [],
        "combinations": [],
    }


def test_catalog_openapi_uses_explicit_response_models(client) -> None:
    document = client.get("/openapi.json").json()
    schemas = document["components"]["schemas"]
    herbs_schema = document["paths"]["/api/v1/herbs"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    filters_schema = document["paths"]["/api/v1/herbs/{herb_id}/filters"]["get"][
        "responses"
    ]["200"]["content"]["application/json"]["schema"]

    assert herbs_schema["items"] == {
        "$ref": "#/components/schemas/HerbCatalogEntry"
    }
    assert filters_schema == {"$ref": "#/components/schemas/HerbFilterPayload"}
    assert set(schemas["HerbCatalogEntry"]["properties"]) == {
        "id",
        "code",
        "name",
        "primary_series_id",
    }
    assert set(schemas["DimensionOption"]["properties"]) == {
        "id",
        "code",
        "name",
    }
    assert set(schemas["SpecificationOption"]["properties"]) == {"id", "name"}
    assert set(schemas["SeriesCombination"]["properties"]) == {
        "series_id",
        "market_id",
        "market_code",
        "market_name",
        "origin_id",
        "origin_code",
        "origin_name",
        "specification_id",
        "specification_name",
    }
    assert set(schemas["HerbFilterPayload"]["properties"]) == {
        "markets",
        "origins",
        "specifications",
        "combinations",
        "primary_combination",
    }


def test_unknown_herb_filters_return_public_404(client) -> None:
    response = client.get("/api/v1/herbs/999999/filters")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "HERB_NOT_FOUND",
            "message": "未找到指定药材",
            "details": {},
        }
    }


def test_non_public_herb_filters_return_public_404(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(HerbDisplayConfig)
            .where(HerbDisplayConfig.herb_id == catalog_data.huangqi_id)
            .values(public_visible=False)
        )

    response = client.get(f"/api/v1/herbs/{catalog_data.huangqi_id}/filters")

    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "HERB_NOT_FOUND",
        "message": "未找到指定药材",
        "details": {},
    }


def test_disabled_herb_filters_return_public_404(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(Herb)
            .where(Herb.id == catalog_data.dangshen_id)
            .values(enabled=False)
        )

    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "HERB_NOT_FOUND",
        "message": "未找到指定药材",
        "details": {},
    }
