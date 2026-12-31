from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete, update
from sqlalchemy.orm import sessionmaker

from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    PriceObservation,
    PriceSeries,
)
from tests.api.conftest import CatalogData


PRICE_SERIES_NOT_FOUND = {
    "error": {
        "code": "PRICE_SERIES_NOT_FOUND",
        "message": "未找到指定价格序列",
        "details": {},
    }
}


def replace_observations(
    session_factory: sessionmaker,
    series_id: int,
    observations: list[tuple[date, str]],
) -> None:
    with session_factory.begin() as session:
        session.execute(
            delete(PriceObservation).where(PriceObservation.series_id == series_id)
        )
        session.add_all(
            PriceObservation(
                series_id=series_id,
                quote_date=quote_date,
                source_price=Decimal(price),
                unit_status="unknown",
            )
            for quote_date, price in observations
        )


@pytest.fixture
def priced_series_id(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> int:
    replace_observations(
        session_factory,
        catalog_data.huangqi_series_id,
        [
            (date(2026, 1, 10), "40"),
            (date(2026, 1, 25), "50"),
            (date(2026, 2, 15), "55"),
            (date(2026, 3, 1), "60"),
        ],
    )
    return catalog_data.huangqi_series_id


def test_percent_change_calculates_and_rounds_to_two_places() -> None:
    from herb_price_pipeline.api.pricing import percent_change

    assert percent_change(Decimal("60"), Decimal("55")) == Decimal("9.09")


@pytest.mark.parametrize("baseline", [None, Decimal("0")])
def test_percent_change_returns_none_without_usable_baseline(baseline) -> None:
    from herb_price_pipeline.api.pricing import percent_change

    assert percent_change(Decimal("60"), baseline) is None


def test_summary_counts_repeated_prices_and_preserves_decimal_ties(
    client, session_factory: sessionmaker, priced_series_id: int, monkeypatch,
) -> None:
    from herb_price_pipeline.api import pricing

    replace_observations(session_factory, priced_series_id, [
        (date(2026, 3, day), price)
        for day, price in enumerate(["10.0003", "10.0001", "10.0001", "10.0001"], 1)
    ])

    def unexpected_full_history(*args):
        pytest.fail("Summary should not materialize every daily observation")

    monkeypatch.setattr(pricing, "_load_observations", unexpected_full_history)
    result = client.get("/api/v1/prices/summary", params={"series_id": priced_series_id})
    assert result.status_code == 200
    summary = result.json()
    assert summary["latest_date"] == "2026-03-04"
    assert summary["latest_price"] == summary["lowest_price"] == "10.0001"
    assert summary["highest_price"] == "10.0003"
    assert summary["average_price"] == "10.0002"
    assert summary["range_change_percent"] == "-0.00"


def test_summary_returns_latest_interval_statistics_and_cutoff_changes(
    client,
    priced_series_id: int,
) -> None:
    response = client.get(
        "/api/v1/prices/summary",
        params={"series_id": priced_series_id},
    )

    assert response.status_code == 200
    assert response.json() == {
        "latest_price": "60.0000",
        "latest_date": "2026-03-01",
        "highest_price": "60.0000",
        "lowest_price": "40.0000",
        "average_price": "51.2500",
        "range_change_percent": "50.00",
        "change_7d_percent": "9.09",
        "change_7d_baseline_date": "2026-02-15",
        "change_30d_percent": "20.00",
        "change_30d_baseline_date": "2026-01-25",
        "currency": "CNY",
        "display_unit": "元",
    }


def test_summary_filters_interval_but_finds_cutoff_baselines_in_series_history(
    client,
    priced_series_id: int,
) -> None:
    response = client.get(
        "/api/v1/prices/summary",
        params={
            "series_id": priced_series_id,
            "start_date": "2026-02-01",
            "end_date": "2026-03-01",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "latest_price": "60.0000",
        "latest_date": "2026-03-01",
        "highest_price": "60.0000",
        "lowest_price": "55.0000",
        "average_price": "57.5000",
        "range_change_percent": "9.09",
        "change_7d_percent": "9.09",
        "change_7d_baseline_date": "2026-02-15",
        "change_30d_percent": "20.00",
        "change_30d_baseline_date": "2026-01-25",
        "currency": "CNY",
        "display_unit": "元",
    }


def test_summary_exposes_exact_cutoff_and_fallback_baseline_dates(
    client,
    session_factory: sessionmaker,
    priced_series_id: int,
) -> None:
    replace_observations(
        session_factory,
        priced_series_id,
        [
            (date(2026, 1, 25), "50"),
            (date(2026, 2, 15), "55"),
            (date(2026, 2, 22), "54"),
            (date(2026, 3, 1), "60"),
        ],
    )

    response = client.get(
        "/api/v1/prices/summary",
        params={"series_id": priced_series_id},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["change_7d_percent"] == "11.11"
    assert payload["change_7d_baseline_date"] == "2026-02-22"
    assert payload["change_30d_percent"] == "20.00"
    assert payload["change_30d_baseline_date"] == "2026-01-25"


def test_summary_returns_null_changes_when_baselines_and_second_point_are_missing(
    client,
    session_factory: sessionmaker,
    priced_series_id: int,
) -> None:
    replace_observations(
        session_factory,
        priced_series_id,
        [(date(2026, 3, 1), "60")],
    )

    response = client.get(
        "/api/v1/prices/summary",
        params={"series_id": priced_series_id},
    )

    assert response.status_code == 200
    assert response.json()["range_change_percent"] is None
    assert response.json()["change_7d_percent"] is None
    assert response.json()["change_7d_baseline_date"] is None
    assert response.json()["change_30d_percent"] is None
    assert response.json()["change_30d_baseline_date"] is None


def test_summary_empty_range_returns_null_public_values_and_unit_metadata(
    client,
    priced_series_id: int,
) -> None:
    response = client.get(
        "/api/v1/prices/summary",
        params={
            "series_id": priced_series_id,
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "latest_price": None,
        "latest_date": None,
        "highest_price": None,
        "lowest_price": None,
        "average_price": None,
        "range_change_percent": None,
        "change_7d_percent": None,
        "change_7d_baseline_date": None,
        "change_30d_percent": None,
        "change_30d_baseline_date": None,
        "currency": "CNY",
        "display_unit": "元",
    }


def test_day_trend_returns_exact_ordered_points_with_chinese_labels(
    client,
    priced_series_id: int,
) -> None:
    response = client.get(
        "/api/v1/prices/trend",
        params={"series_id": priced_series_id, "granularity": "day"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "points": [
            {"date": "2026-01-10", "price": "40.0000", "label": "价格"},
            {"date": "2026-01-25", "price": "50.0000", "label": "价格"},
            {"date": "2026-02-15", "price": "55.0000", "label": "价格"},
            {"date": "2026-03-01", "price": "60.0000", "label": "价格"},
        ],
        "currency": "CNY",
        "display_unit": "元",
    }


def test_monthly_trend_uses_mean_and_keeps_missing_month_absent(
    client,
    session_factory: sessionmaker,
    priced_series_id: int,
) -> None:
    replace_observations(
        session_factory,
        priced_series_id,
        [
            (date(2026, 1, 1), "50"),
            (date(2026, 1, 3), "52"),
            (date(2026, 3, 1), "60"),
        ],
    )

    response = client.get(
        "/api/v1/prices/trend",
        params={"series_id": priced_series_id, "granularity": "month"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "points": [
            {"date": "2026-01-01", "price": "51.0000", "label": "月均价格"},
            {"date": "2026-03-01", "price": "60.0000", "label": "月均价格"},
        ],
        "currency": "CNY",
        "display_unit": "元",
    }


def test_trend_applies_inclusive_date_filter(
    client,
    priced_series_id: int,
) -> None:
    response = client.get(
        "/api/v1/prices/trend",
        params={
            "series_id": priced_series_id,
            "start_date": "2026-01-25",
            "end_date": "2026-02-15",
            "granularity": "day",
        },
    )

    assert response.status_code == 200
    assert [point["date"] for point in response.json()["points"]] == [
        "2026-01-25",
        "2026-02-15",
    ]


def test_trend_empty_range_returns_empty_points_and_unit_metadata(
    client,
    priced_series_id: int,
) -> None:
    response = client.get(
        "/api/v1/prices/trend",
        params={
            "series_id": priced_series_id,
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "points": [],
        "currency": "CNY",
        "display_unit": "元",
    }


@pytest.mark.parametrize("path", ["summary", "trend"])
def test_price_routes_reject_reversed_date_range_with_stable_chinese_error(
    client,
    priced_series_id: int,
    path: str,
) -> None:
    response = client.get(
        f"/api/v1/prices/{path}",
        params={
            "series_id": priced_series_id,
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


def test_trend_rejects_invalid_granularity(client, priced_series_id: int) -> None:
    response = client.get(
        "/api/v1/prices/trend",
        params={"series_id": priced_series_id, "granularity": "week"},
    )

    assert response.status_code == 422


@pytest.mark.parametrize("path", ["summary", "trend"])
def test_price_routes_return_public_404_for_missing_series(client, path: str) -> None:
    response = client.get(
        f"/api/v1/prices/{path}", params={"series_id": 999999}
    )

    assert response.status_code == 404
    assert response.json() == PRICE_SERIES_NOT_FOUND


@pytest.mark.parametrize("path", ["summary", "trend"])
def test_price_routes_hide_disabled_series(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    path: str,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(PriceSeries)
            .where(PriceSeries.id == catalog_data.anguo_series_id)
            .values(enabled=False)
        )

    response = client.get(
        f"/api/v1/prices/{path}",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 404
    assert response.json() == PRICE_SERIES_NOT_FOUND


def test_summary_hides_series_from_disabled_source(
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

    response = client.get(
        "/api/v1/prices/summary",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 404
    assert response.json() == PRICE_SERIES_NOT_FOUND


@pytest.mark.parametrize("path", ["summary", "trend"])
def test_price_routes_hide_series_from_disabled_herb(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    path: str,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(Herb)
            .where(Herb.id == catalog_data.dangshen_id)
            .values(enabled=False)
        )

    response = client.get(
        f"/api/v1/prices/{path}",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 404
    assert response.json() == PRICE_SERIES_NOT_FOUND


def test_trend_hides_series_from_non_public_herb(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(HerbDisplayConfig)
            .where(HerbDisplayConfig.herb_id == catalog_data.dangshen_id)
            .values(public_visible=False)
        )

    response = client.get(
        "/api/v1/prices/trend",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 404
    assert response.json() == PRICE_SERIES_NOT_FOUND


def test_summary_does_not_aggregate_another_series(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    replace_observations(
        session_factory,
        catalog_data.anguo_series_id,
        [(date(2026, 1, 1), "10"), (date(2026, 1, 2), "20")],
    )
    replace_observations(
        session_factory,
        catalog_data.bozhou_series_id,
        [(date(2026, 1, 1), "999"), (date(2026, 1, 2), "999")],
    )

    response = client.get(
        "/api/v1/prices/summary",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["highest_price"] == "20.0000"
    assert payload["average_price"] == "15.0000"


def test_pricing_openapi_has_explicit_query_and_response_models(client) -> None:
    document = client.get("/openapi.json").json()
    schemas = document["components"]["schemas"]
    summary_operation = document["paths"]["/api/v1/prices/summary"]["get"]
    trend_operation = document["paths"]["/api/v1/prices/trend"]["get"]

    assert summary_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/PriceSummaryResponse"}
    assert trend_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/PriceTrendResponse"}
    public_error_schema = {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    assert summary_operation["responses"]["422"]["content"]["application/json"][
        "schema"
    ] == public_error_schema
    assert trend_operation["responses"]["422"]["content"]["application/json"][
        "schema"
    ] == public_error_schema
    assert {parameter["name"] for parameter in summary_operation["parameters"]} == {
        "series_id",
        "start_date",
        "end_date",
    }
    assert {parameter["name"] for parameter in trend_operation["parameters"]} == {
        "series_id",
        "start_date",
        "end_date",
        "granularity",
    }
    assert set(schemas["PriceSummaryResponse"]["properties"]) == {
        "latest_price",
        "latest_date",
        "highest_price",
        "lowest_price",
        "average_price",
        "range_change_percent",
        "change_7d_percent",
        "change_7d_baseline_date",
        "change_30d_percent",
        "change_30d_baseline_date",
        "currency",
        "display_unit",
    }
    assert set(schemas["PriceTrendResponse"]["properties"]) == {
        "points",
        "currency",
        "display_unit",
    }
    assert set(schemas["PriceTrendPoint"]["properties"]) == {
        "date",
        "price",
        "label",
    }
    assert schemas["PublicErrorEnvelope"]["properties"]["error"] == {
        "$ref": "#/components/schemas/PublicError"
    }
    assert set(schemas["PublicError"]["properties"]) == {
        "code",
        "message",
        "details",
    }
