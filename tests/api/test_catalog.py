from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from herb_price_pipeline.database.models import HerbDisplayConfig, PriceSeries
from tests.api.conftest import CatalogData


def test_herbs_returns_public_entries_in_display_order(client) -> None:
    response = client.get("/api/v1/herbs")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()] == ["黄芪", "党参"]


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


def test_filters_return_only_exact_existing_combinations(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get(f"/api/v1/herbs/{catalog_data.dangshen_id}/filters")

    assert response.status_code == 200
    assert response.json() == {
        "markets": [
            {"id": 1, "code": "anguo", "name": "安国药市"},
            {"id": 2, "code": "bozhou", "name": "亳州药市"},
        ],
        "origins": [{"id": 1, "code": "gansu", "name": "甘肃"}],
        "specifications": [{"id": 1, "name": "中条"}],
        "combinations": [
            {
                "series_id": catalog_data.anguo_series_id,
                "market_id": 1,
                "market_code": "anguo",
                "market_name": "安国药市",
                "origin_id": 1,
                "origin_code": "gansu",
                "origin_name": "甘肃",
                "specification_id": 1,
                "specification_name": "中条",
            },
            {
                "series_id": catalog_data.bozhou_series_id,
                "market_id": 2,
                "market_code": "bozhou",
                "market_name": "亳州药市",
                "origin_id": 1,
                "origin_code": "gansu",
                "origin_name": "甘肃",
                "specification_id": 1,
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
    assert [item["id"] for item in payload["markets"]] == [1]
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
