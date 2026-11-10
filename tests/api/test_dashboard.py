from __future__ import annotations

from datetime import date, datetime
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
    PricePrediction,
    PriceSeries,
    PredictionRun,
    Region,
)
from tests.api.conftest import CatalogData


HERB_NOT_FOUND = {
    "error": {
        "code": "HERB_NOT_FOUND",
        "message": "未找到指定药材",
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


def add_public_herb(
    session: Session,
    *,
    source_id: int,
    market_id: int,
    region_id: int,
    code: str,
    name: str,
    display_order: int,
    observations: list[tuple[date, str]],
) -> tuple[int, int]:
    herb = Herb(code=code, name=name)
    specification = HerbSpecification(herb=herb, name="统货")
    session.add_all([herb, specification])
    session.flush()
    series = PriceSeries(
        series_code=f"dashboard-{code}",
        source_id=source_id,
        herb_id=herb.id,
        market_id=market_id,
        origin_region_id=region_id,
        specification_id=specification.id,
        source_params={},
        unit_status="unknown",
    )
    session.add(series)
    session.flush()
    session.add(
        HerbDisplayConfig(
            herb_id=herb.id,
            primary_series_id=series.id,
            public_visible=True,
            display_order=display_order,
        )
    )
    session.add_all(
        PriceObservation(
            series_id=series.id,
            quote_date=quote_date,
            source_price=Decimal(price),
            unit_status="unknown",
        )
        for quote_date, price in observations
    )
    return herb.id, series.id


def seed_ranking_history(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    replace_observations(
        session_factory,
        catalog_data.huangqi_series_id,
        [
            (date(2026, 1, 29), "80"),
            (date(2026, 2, 21), "100"),
            (date(2026, 3, 1), "120"),
        ],
    )
    replace_observations(
        session_factory,
        catalog_data.anguo_series_id,
        [
            (date(2026, 1, 29), "50"),
            (date(2026, 2, 22), "100"),
            (date(2026, 3, 1), "110"),
        ],
    )
    replace_observations(
        session_factory,
        catalog_data.bozhou_series_id,
        [
            (date(2026, 1, 29), "1"),
            (date(2026, 3, 1), "1000"),
        ],
    )


def seed_dashboard_history(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    replace_observations(
        session_factory,
        catalog_data.anguo_series_id,
        [
            (date(2024, 12, 1), "40"),
            (date(2025, 3, 1), "50"),
            (date(2025, 12, 1), "60"),
            (date(2026, 1, 30), "80"),
            (date(2026, 2, 22), "100"),
            (date(2026, 3, 1), "120"),
        ],
    )
    replace_observations(
        session_factory,
        catalog_data.bozhou_series_id,
        [
            (date(2026, 2, 22), "90"),
            (date(2026, 3, 1), "130"),
        ],
    )
    replace_observations(session_factory, catalog_data.huangqi_series_id, [])


def test_rankings_use_only_primary_series_and_period_cutoff_fallbacks(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_ranking_history(session_factory, catalog_data)

    seven_day = client.get("/api/v1/rankings", params={"period": "7d"})
    thirty_day = client.get("/api/v1/rankings", params={"period": "30d"})

    assert seven_day.status_code == 200
    assert seven_day.json() == {
        "period": "7d",
        "items": [
            {
                "herb_id": catalog_data.huangqi_id,
                "herb_code": "huangqi",
                "herb_name": "黄芪",
                "series_id": catalog_data.huangqi_series_id,
                "latest_price": "120.0000",
                "latest_date": "2026-03-01",
                "baseline_date": "2026-02-21",
                "change_percent": "20.00",
                "currency": "CNY",
                "display_unit": "元",
            },
            {
                "herb_id": catalog_data.dangshen_id,
                "herb_code": "dangshen",
                "herb_name": "党参",
                "series_id": catalog_data.anguo_series_id,
                "latest_price": "110.0000",
                "latest_date": "2026-03-01",
                "baseline_date": "2026-02-22",
                "change_percent": "10.00",
                "currency": "CNY",
                "display_unit": "元",
            },
        ],
        "missing_count": 0,
        "currency": "CNY",
        "display_unit": "元",
    }
    assert thirty_day.status_code == 200
    assert [item["herb_code"] for item in thirty_day.json()["items"]] == [
        "dangshen",
        "huangqi",
    ]
    assert [
        (item["baseline_date"], item["change_percent"])
        for item in thirty_day.json()["items"]
    ] == [("2026-01-29", "120.00"), ("2026-01-29", "50.00")]
    assert all(
        item["series_id"] != catalog_data.bozhou_series_id
        for item in seven_day.json()["items"] + thirty_day.json()["items"]
    )


def test_rankings_default_to_30d_and_break_ties_by_display_order(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    for series_id, latest in (
        (catalog_data.huangqi_series_id, "110"),
        (catalog_data.anguo_series_id, "220"),
    ):
        replace_observations(
            session_factory,
            series_id,
            [(date(2026, 1, 30), str(Decimal(latest) / Decimal("1.1"))),
             (date(2026, 3, 1), latest)],
        )

    response = client.get("/api/v1/rankings")

    assert response.status_code == 200
    assert response.json()["period"] == "30d"
    assert [item["herb_code"] for item in response.json()["items"]] == [
        "huangqi",
        "dangshen",
    ]


def test_rankings_count_missing_public_primary_data_and_exclude_hidden_herbs(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_ranking_history(session_factory, catalog_data)
    replace_observations(
        session_factory,
        catalog_data.huangqi_series_id,
        [(date(2026, 3, 1), "120")],
    )
    with session_factory.begin() as session:
        hidden_id, _ = add_public_herb(
            session,
            source_id=catalog_data.source_id,
            market_id=catalog_data.anguo_market_id,
            region_id=catalog_data.gansu_region_id,
            code="hidden-dashboard-herb",
            name="隐藏药材",
            display_order=1,
            observations=[],
        )
        session.execute(
            update(HerbDisplayConfig)
            .where(HerbDisplayConfig.herb_id == hidden_id)
            .values(public_visible=False)
        )

    response = client.get("/api/v1/rankings", params={"period": "30d"})

    assert response.status_code == 200
    assert [item["herb_code"] for item in response.json()["items"]] == ["dangshen"]
    assert response.json()["missing_count"] == 1


@pytest.mark.parametrize("disabled_kind", ["series", "source"])
def test_rankings_treat_disabled_primary_dependencies_as_missing(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    disabled_kind: str,
) -> None:
    seed_ranking_history(session_factory, catalog_data)
    with session_factory.begin() as session:
        if disabled_kind == "series":
            session.execute(
                update(PriceSeries)
                .where(PriceSeries.id == catalog_data.huangqi_series_id)
                .values(enabled=False)
            )
            expected_missing = 1
        else:
            session.execute(
                update(DataSource)
                .where(DataSource.id == catalog_data.source_id)
                .values(enabled=False)
            )
            expected_missing = 2

    response = client.get("/api/v1/rankings")

    assert response.status_code == 200
    assert response.json()["missing_count"] == expected_missing
    assert len(response.json()["items"]) == 2 - expected_missing


def test_rankings_treat_disabled_herb_as_missing(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_ranking_history(session_factory, catalog_data)
    with session_factory.begin() as session:
        session.execute(
            update(Herb)
            .where(Herb.id == catalog_data.dangshen_id)
            .values(enabled=False)
        )

    response = client.get("/api/v1/rankings")

    assert response.status_code == 200
    assert response.json()["missing_count"] == 1
    assert [item["herb_code"] for item in response.json()["items"]] == ["huangqi"]


def test_rankings_reject_invalid_period_with_sanitized_public_error_and_openapi(
    client,
) -> None:
    response = client.get("/api/v1/rankings", params={"period": "365d"})

    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "VALIDATION_ERROR",
            "message": "请求参数格式不正确",
            "details": {
                "errors": [{"field": "period", "message": "参数值不正确"}]
            },
        }
    }
    operation = client.get("/openapi.json").json()["paths"][
        "/api/v1/rankings"
    ]["get"]
    assert operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/RankingResponse"}
    assert operation["responses"]["422"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/PublicErrorEnvelope"}


def test_dashboard_returns_required_public_sections_and_primary_data(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_dashboard_history(session_factory, catalog_data)
    with session_factory.begin() as session:
        wrong_specification = HerbSpecification(
            herb_id=catalog_data.dangshen_id,
            name="非代表规格",
        )
        wrong_markets = [
            Market(code="wrong-spec-first", name="异规格一号市场"),
            Market(code="wrong-spec-second", name="异规格二号市场"),
        ]
        session.add_all([wrong_specification, *wrong_markets])
        session.flush()
        wrong_series = [
            PriceSeries(
                series_code=f"wrong-spec-dashboard-{index}",
                source_id=catalog_data.source_id,
                herb_id=catalog_data.dangshen_id,
                market_id=market.id,
                origin_region_id=catalog_data.gansu_region_id,
                specification_id=wrong_specification.id,
                source_params={},
                unit_status="unknown",
            )
            for index, market in enumerate(wrong_markets)
        ]
        session.add_all(wrong_series)
        session.flush()
        session.add_all(
            PriceObservation(
                series_id=series.id,
                quote_date=date(2026, 3, 2),
                source_price=Decimal("999"),
                unit_status="unknown",
            )
            for series in wrong_series
        )

    response = client.get(
        "/api/v1/dashboard", params={"herb_id": catalog_data.dangshen_id}
    )

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "herb",
        "summary",
        "trend",
        "market_comparison",
        "ranking",
        "herb_overview",
        "prediction",
        "data_as_of",
    }
    assert payload["herb"] == {
        "id": catalog_data.dangshen_id,
        "code": "dangshen",
        "name": "党参",
        "primary_series_id": catalog_data.anguo_series_id,
    }
    assert payload["data_as_of"] == "2026-03-01"
    assert payload["summary"]["latest_price"] == "120.0000"
    assert payload["summary"]["change_7d_percent"] == "20.00"
    assert payload["summary"]["change_30d_percent"] == "50.00"
    assert payload["market_comparison"]["comparison_date"] == "2026-03-01"
    assert {
        item["series_id"] for item in payload["market_comparison"]["markets"]
    } == {catalog_data.anguo_series_id, catalog_data.bozhou_series_id}
    assert payload["ranking"]["period"] == "30d"
    assert payload["prediction"] == {
        "enabled": False,
        "status": "preparing",
        "message": "预测模型正在准备中",
        "points": [],
    }
    assert [item["herb_id"] for item in payload["herb_overview"]] == [
        catalog_data.huangqi_id,
        catalog_data.dangshen_id,
    ]
    assert payload["herb_overview"][0]["latest_price"] is None
    assert payload["herb_overview"][0]["change_30d_percent"] is None
    assert payload["herb_overview"][1]["series_context"] == {
        "market_name": "安国药市",
        "origin_name": "甘肃",
        "specification_name": "中条",
    }

    forbidden = {"record_count", "series_count", "quality", "import_count"}

    def assert_no_internal_fields(value) -> None:
        if isinstance(value, dict):
            assert forbidden.isdisjoint(value)
            for child in value.values():
                assert_no_internal_fields(child)
        elif isinstance(value, list):
            for child in value:
                assert_no_internal_fields(child)

    assert_no_internal_fields(payload)


def test_dashboard_prediction_uses_latest_successful_global_run_for_selection(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_dashboard_history(session_factory, catalog_data)
    with session_factory.begin() as session:
        run = PredictionRun(
            model_name="prophet",
            model_version="v2",
            status="published",
            trained_at=datetime(2026, 2, 28, 8, 0),
            generated_at=datetime(2026, 3, 1, 8, 0),
        )
        session.add(run)
        session.flush()
        session.add(
            PricePrediction(
                run_id=run.id,
                series_id=catalog_data.anguo_series_id,
                target_date=date(2026, 3, 2),
                predicted_price=Decimal("121"),
                lower_price=Decimal("115"),
                upper_price=Decimal("127"),
            )
        )

    ready = client.get(
        "/api/v1/dashboard", params={"herb_id": catalog_data.dangshen_id}
    )
    preparing = client.get(
        "/api/v1/dashboard", params={"herb_id": catalog_data.huangqi_id}
    )

    assert ready.status_code == 200
    assert ready.json()["prediction"]["enabled"] is True
    assert ready.json()["prediction"]["status"] == "ready"
    assert ready.json()["prediction"]["model_version"] == "v2"
    assert ready.json()["prediction"]["points"][0]["predicted_price"] == "121.0000"
    assert preparing.status_code == 200
    assert preparing.json()["prediction"] == {
        "enabled": False,
        "status": "preparing",
        "message": "预测模型正在准备中",
        "points": [],
    }


@pytest.mark.parametrize(
    ("trend_range", "expected_dates"),
    [
        ("1m", ["2026-01-30", "2026-02-22", "2026-03-01"]),
        ("3m", ["2025-12-01", "2026-01-30", "2026-02-22", "2026-03-01"]),
        (
            "1y",
            [
                "2025-03-01",
                "2025-12-01",
                "2026-01-30",
                "2026-02-22",
                "2026-03-01",
            ],
        ),
        (
            "all",
            [
                "2024-12-01",
                "2025-03-01",
                "2025-12-01",
                "2026-01-30",
                "2026-02-22",
                "2026-03-01",
            ],
        ),
    ],
)
def test_dashboard_trend_range_only_trims_trend_points(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    trend_range: str,
    expected_dates: list[str],
) -> None:
    seed_dashboard_history(session_factory, catalog_data)

    response = client.get(
        "/api/v1/dashboard",
        params={"herb_id": catalog_data.dangshen_id, "trend_range": trend_range},
    )
    canonical = client.get(
        "/api/v1/dashboard",
        params={"herb_id": catalog_data.dangshen_id, "trend_range": "all"},
    )

    assert response.status_code == 200
    assert response.json()["trend"]["range"] == trend_range
    assert [point["date"] for point in response.json()["trend"]["points"]] == (
        expected_dates
    )
    assert response.json()["summary"] == canonical.json()["summary"]
    assert response.json()["ranking"] == canonical.json()["ranking"]
    assert {
        key: value
        for key, value in response.json().items()
        if key != "trend"
    } == {
        key: value
        for key, value in canonical.json().items()
        if key != "trend"
    }


@pytest.mark.parametrize("herb_state", ["missing", "hidden"])
def test_dashboard_returns_exact_public_404_for_non_public_herb(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    herb_state: str,
) -> None:
    herb_id = 999999
    if herb_state == "hidden":
        herb_id = catalog_data.dangshen_id
        with session_factory.begin() as session:
            session.execute(
                update(HerbDisplayConfig)
                .where(HerbDisplayConfig.herb_id == herb_id)
                .values(public_visible=False)
            )

    response = client.get("/api/v1/dashboard", params={"herb_id": herb_id})

    assert response.status_code == 404
    assert response.json() == HERB_NOT_FOUND


def test_dashboard_disabled_primary_has_stable_public_series_error(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(PriceSeries)
            .where(PriceSeries.id == catalog_data.anguo_series_id)
            .values(enabled=False)
        )

    response = client.get(
        "/api/v1/dashboard", params={"herb_id": catalog_data.dangshen_id}
    )

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "PRICE_SERIES_NOT_FOUND",
            "message": "未找到指定价格序列",
            "details": {},
        }
    }


def test_dashboard_disabled_herb_has_stable_public_series_error(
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

    response = client.get(
        "/api/v1/dashboard", params={"herb_id": catalog_data.dangshen_id}
    )

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "PRICE_SERIES_NOT_FOUND",
            "message": "未找到指定价格序列",
            "details": {},
        }
    }


def test_dashboard_invalid_range_is_public_and_openapi_models_are_concrete(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get(
        "/api/v1/dashboard",
        params={"herb_id": catalog_data.dangshen_id, "trend_range": "6m"},
    )

    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "VALIDATION_ERROR",
        "message": "请求参数格式不正确",
        "details": {"errors": [{"field": "trend_range", "message": "参数值不正确"}]},
    }
    document = client.get("/openapi.json").json()
    operation = document["paths"]["/api/v1/dashboard"]["get"]
    public_error = {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    assert operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/DashboardResponse"}
    assert operation["responses"]["404"]["content"]["application/json"][
        "schema"
    ] == public_error
    assert operation["responses"]["422"]["content"]["application/json"][
        "schema"
    ] == public_error


def test_dashboard_uses_bounded_select_count_for_six_public_herbs(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_dashboard_history(session_factory, catalog_data)
    with session_factory.begin() as session:
        for offset in range(4):
            add_public_herb(
                session,
                source_id=catalog_data.source_id,
                market_id=catalog_data.anguo_market_id,
                region_id=catalog_data.gansu_region_id,
                code=f"query-count-{offset}",
                name=f"查询药材{offset}",
                display_order=30 + offset,
                observations=[
                    (date(2026, 1, 30), "100"),
                    (date(2026, 3, 1), "110"),
                ],
            )

    engine = session_factory.kw["bind"]
    select_count = 0

    def count_selects(_conn, _cursor, statement, _parameters, _context, _many):
        nonlocal select_count
        if statement.lstrip().upper().startswith("SELECT"):
            select_count += 1

    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        response = client.get(
            "/api/v1/dashboard", params={"herb_id": catalog_data.dangshen_id}
        )
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)

    assert response.status_code == 200
    assert len(response.json()["herb_overview"]) == 6
    assert select_count <= 16


@pytest.mark.parametrize("contents", [None, "corrupt prediction bundle"])
def test_dashboard_preserves_history_when_prediction_bundle_is_unavailable(
    client, catalog_data: CatalogData, tmp_path, monkeypatch, contents,
) -> None:
    monkeypatch.delenv("HERB_PREDICTION_BUNDLE", raising=False)
    url = f"/api/v1/dashboard?herb_id={catalog_data.dangshen_id}"
    original = client.get(url).json()
    path = tmp_path / "predictions.json"
    if contents is not None:
        path.write_text(contents, encoding="utf-8")
    monkeypatch.setenv("HERB_PREDICTION_BUNDLE", str(path))

    response = client.get(url)

    assert response.status_code == 200
    assert response.json() == {**original, "prediction": None}
    prediction = client.get(f"/api/v1/predictions/{catalog_data.anguo_series_id}")
    assert prediction.status_code == 503
    assert prediction.json()["error"]["code"] == "PREDICTION_UNAVAILABLE"


def test_dashboard_does_not_hide_other_prediction_errors(
    client, catalog_data: CatalogData, monkeypatch,
) -> None:
    from herb_price_pipeline.api.errors import ApiError

    def fail(_session, _series_id):
        raise ApiError(
            status_code=503, code="DATABASE_UNAVAILABLE", message="数据库暂时不可用",
        )

    monkeypatch.setattr("herb_price_pipeline.api.dashboard.get_series_prediction", fail)
    response = client.get(f"/api/v1/dashboard?herb_id={catalog_data.dangshen_id}")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
