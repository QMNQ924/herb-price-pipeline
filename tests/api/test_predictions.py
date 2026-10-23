from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from herb_price_pipeline.database.models import (
    DataSource,
    HerbDisplayConfig,
    PredictionRun,
    PricePrediction,
    PriceSeries,
)
from tests.api.conftest import CatalogData


PREPARING_STATUS = {
    "enabled": False,
    "status": "preparing",
    "message": "预测模型正在准备中",
}


def add_run(
    session_factory: sessionmaker,
    *,
    status: str,
    generated_at: datetime,
    predictions: list[tuple[int, date, str, str, str]],
    model_name: str = "prophet",
    model_version: str = "v1",
    trained_at: datetime | None = datetime(2026, 2, 28, 8, 0),
) -> int:
    with session_factory.begin() as session:
        run = PredictionRun(
            model_name=model_name,
            model_version=model_version,
            status=status,
            trained_at=trained_at,
            generated_at=generated_at,
            metrics={"mae": 1.23, "private": "must not leak"},
        )
        session.add(run)
        session.flush()
        session.add_all(
            PricePrediction(
                run_id=run.id,
                series_id=series_id,
                target_date=target_date,
                predicted_price=Decimal(predicted),
                lower_price=Decimal(lower),
                upper_price=Decimal(upper),
            )
            for series_id, target_date, predicted, lower, upper in predictions
        )
        return run.id


def test_prediction_endpoints_are_preparing_without_successful_run(
    client,
    catalog_data: CatalogData,
) -> None:
    status = client.get("/api/v1/predictions/status")
    series = client.get(
        f"/api/v1/predictions/{catalog_data.anguo_series_id}"
    )

    assert status.status_code == 200
    assert status.json() == PREPARING_STATUS
    assert series.status_code == 200
    assert series.json() == {**PREPARING_STATUS, "points": []}


def test_prediction_uses_latest_published_global_run_and_orders_points(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    add_run(
        session_factory,
        status="published",
        generated_at=datetime(2026, 3, 1, 9, 0),
        model_version="old",
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 2),
                "51",
                "49",
                "53",
            )
        ],
    )
    add_run(
        session_factory,
        status="draft",
        generated_at=datetime(2026, 3, 5, 9, 0),
        model_version="draft-secret",
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 6),
                "999",
                "998",
                "1000",
            )
        ],
    )
    add_run(
        session_factory,
        status="failed",
        generated_at=datetime(2026, 3, 6, 9, 0),
        model_version="failed-secret",
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 7),
                "777",
                "776",
                "778",
            )
        ],
    )
    add_run(
        session_factory,
        status="published",
        generated_at=datetime(2026, 3, 3, 9, 0),
        model_name="xgboost",
        model_version="2026.03",
        trained_at=datetime(2026, 3, 2, 7, 30),
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 5),
                "53.123456",
                "50.2",
                "55.99999",
            ),
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 4),
                "52",
                "49.5",
                "54.5",
            ),
        ],
    )

    status = client.get("/api/v1/predictions/status")
    response = client.get(
        f"/api/v1/predictions/{catalog_data.anguo_series_id}"
    )

    assert status.status_code == 200
    assert status.json() == {
        "enabled": True,
        "status": "ready",
        "model_name": "xgboost",
        "model_version": "2026.03",
        "trained_at": "2026-03-02T07:30:00",
        "generated_at": "2026-03-03T09:00:00",
    }
    assert response.status_code == 200
    assert response.json() == {
        "enabled": True,
        "status": "ready",
        "points": [
            {
                "target_date": "2026-03-04",
                "predicted_price": "52.0000",
                "lower_price": "49.5000",
                "upper_price": "54.5000",
            },
            {
                "target_date": "2026-03-05",
                "predicted_price": "53.1235",
                "lower_price": "50.2000",
                "upper_price": "56.0000",
            },
        ],
        "model_name": "xgboost",
        "model_version": "2026.03",
        "trained_at": "2026-03-02T07:30:00",
        "generated_at": "2026-03-03T09:00:00",
        "currency": "CNY",
        "display_unit": "元",
    }
    serialized = str(response.json()) + str(status.json())
    for forbidden in ("metrics", "run_id", "series_id", "id", "private"):
        assert forbidden not in serialized


def test_latest_successful_global_run_does_not_fall_back_per_series(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    add_run(
        session_factory,
        status="published",
        generated_at=datetime(2026, 3, 1, 9, 0),
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 2),
                "51",
                "49",
                "53",
            )
        ],
    )
    add_run(
        session_factory,
        status="published",
        generated_at=datetime(2026, 3, 2, 9, 0),
        model_version="global-latest",
        predictions=[
            (
                catalog_data.huangqi_series_id,
                date(2026, 3, 3),
                "80",
                "75",
                "85",
            )
        ],
    )

    response = client.get(
        f"/api/v1/predictions/{catalog_data.anguo_series_id}"
    )

    assert response.status_code == 200
    assert response.json() == {**PREPARING_STATUS, "points": []}


def test_latest_successful_run_breaks_generated_at_ties_by_id(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    generated_at = datetime(2026, 3, 2, 9, 0)
    add_run(
        session_factory,
        status="published",
        generated_at=generated_at,
        model_version="lower-id",
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 3),
                "51",
                "49",
                "53",
            )
        ],
    )
    add_run(
        session_factory,
        status="published",
        generated_at=generated_at,
        model_version="higher-id",
        predictions=[
            (
                catalog_data.anguo_series_id,
                date(2026, 3, 3),
                "52",
                "50",
                "54",
            )
        ],
    )

    response = client.get(
        f"/api/v1/predictions/{catalog_data.anguo_series_id}"
    )

    assert response.status_code == 200
    assert response.json()["model_version"] == "higher-id"
    assert response.json()["points"][0]["predicted_price"] == "52.0000"


def test_empty_published_runs_are_not_successful(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    add_run(
        session_factory,
        status="published",
        generated_at=datetime(2026, 3, 2, 9, 0),
        model_version="empty",
        predictions=[],
    )

    assert client.get("/api/v1/predictions/status").json() == PREPARING_STATUS
    assert client.get(
        f"/api/v1/predictions/{catalog_data.anguo_series_id}"
    ).json() == {**PREPARING_STATUS, "points": []}


def test_prediction_series_uses_public_visibility_gate(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    state_updates = (
        (
            HerbDisplayConfig,
            HerbDisplayConfig.herb_id == catalog_data.dangshen_id,
            {"public_visible": False},
        ),
        (
            PriceSeries,
            PriceSeries.id == catalog_data.anguo_series_id,
            {"enabled": False},
        ),
        (
            DataSource,
            DataSource.id == catalog_data.source_id,
            {"enabled": False},
        ),
    )
    for model, condition, values in state_updates:
        with session_factory.begin() as session:
            session.execute(update(model).where(condition).values(**values))
        response = client.get(
            f"/api/v1/predictions/{catalog_data.anguo_series_id}"
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "PRICE_SERIES_NOT_FOUND"
        with session_factory.begin() as session:
            if model is HerbDisplayConfig:
                session.execute(
                    update(model).where(condition).values(public_visible=True)
                )
            else:
                session.execute(update(model).where(condition).values(enabled=True))


def test_prediction_openapi_uses_concrete_success_and_error_models(client) -> None:
    document = client.get("/openapi.json").json()
    status_operation = document["paths"]["/api/v1/predictions/status"]["get"]
    series_operation = document["paths"]["/api/v1/predictions/{series_id}"]["get"]

    assert status_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ]
    assert series_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ]
    error_schema = {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    for status in ("404", "422", "500", "503"):
        assert series_operation["responses"][status]["content"]["application/json"][
            "schema"
        ] == error_schema
