from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from herb_price_pipeline.api import exports as exports_api
from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.api.pricing import PriceDetailItem, PriceRangeQuery
from herb_price_pipeline.database.models import (
    Herb,
    HerbSpecification,
    Market,
    PriceObservation,
    Region,
)
from tests.api.conftest import CatalogData


def seed_prices(
    session_factory: sessionmaker,
    series_id: int,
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
            for quote_date, price in (
                (date(2026, 1, 1), "50"),
                (date(2026, 1, 2), "51.2"),
                (date(2026, 1, 3), "52.34567"),
            )
        )


def test_price_details_are_newest_first_paginated_and_public_only(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_prices(session_factory, catalog_data.anguo_series_id)

    response = client.get(
        "/api/v1/prices",
        params={"series_id": catalog_data.anguo_series_id, "page": 2, "page_size": 2},
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "date": "2026-01-01",
                "herb": "党参",
                "market": "安国药市",
                "origin": "甘肃",
                "specification": "中条",
                "price": "50.0000",
                "display_unit": "元",
            }
        ],
        "page": 2,
        "page_size": 2,
        "has_previous": True,
        "has_next": False,
    }
    forbidden = {
        "id",
        "series_id",
        "source",
        "raw_artifact_id",
        "unit_status",
        "created_at",
        "updated_at",
        "first_seen_at",
        "last_seen_at",
        "total",
    }
    assert forbidden.isdisjoint(response.json())
    assert all(forbidden.isdisjoint(item) for item in response.json()["items"])


def test_price_details_use_inclusive_filters_and_page_size_plus_one(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_prices(session_factory, catalog_data.anguo_series_id)

    first = client.get(
        "/api/v1/prices",
        params={
            "series_id": catalog_data.anguo_series_id,
            "start_date": "2026-01-01",
            "end_date": "2026-01-03",
            "page_size": 2,
        },
    )

    assert first.status_code == 200
    assert [item["date"] for item in first.json()["items"]] == [
        "2026-01-03",
        "2026-01-02",
    ]
    assert first.json()["has_previous"] is False
    assert first.json()["has_next"] is True


def test_price_details_use_documented_pagination_defaults(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get(
        "/api/v1/prices",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 200
    assert response.json()["page"] == 1
    assert response.json()["page_size"] == 50
    assert response.json()["has_previous"] is False


@pytest.mark.parametrize(
    "params",
    [
        {"page": 0},
        {"page_size": 0},
        {"page_size": 201},
    ],
)
def test_price_details_reject_invalid_pagination(
    client,
    catalog_data: CatalogData,
    params: dict[str, int],
) -> None:
    response = client.get(
        "/api/v1/prices",
        params={"series_id": catalog_data.anguo_series_id, **params},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_price_details_validation_visibility_and_openapi(
    client,
    catalog_data: CatalogData,
) -> None:
    missing = client.get("/api/v1/prices", params={"series_id": 999999})
    reversed_range = client.get(
        "/api/v1/prices",
        params={
            "series_id": catalog_data.anguo_series_id,
            "start_date": "2026-02-02",
            "end_date": "2026-02-01",
        },
    )
    oversized = client.get(
        "/api/v1/prices",
        params={"series_id": catalog_data.anguo_series_id, "page_size": 201},
    )

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "PRICE_SERIES_NOT_FOUND"
    assert reversed_range.status_code == 422
    assert reversed_range.json()["error"]["code"] == "INVALID_DATE_RANGE"
    assert oversized.status_code == 422
    operation = client.get("/openapi.json").json()["paths"]["/api/v1/prices"]["get"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/PriceDetailsResponse"
    }
    error_schema = {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    for status in ("404", "422", "500", "503"):
        assert operation["responses"][status]["content"]["application/json"][
            "schema"
        ] == error_schema


def test_csv_matches_filtered_json_rows_and_has_safe_headers(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    seed_prices(session_factory, catalog_data.anguo_series_id)
    params = {
        "series_id": catalog_data.anguo_series_id,
        "start_date": "2026-01-02",
        "end_date": "2026-01-03",
    }

    json_response = client.get("/api/v1/prices", params={**params, "page_size": 200})
    csv_response = client.get("/api/v1/exports/prices.csv", params=params)

    assert csv_response.status_code == 200
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    assert csv_response.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert rows[0] == ["日期", "药材", "市场", "产地", "规格", "价格", "价格单位"]
    assert rows[1:] == [
        [
            item["date"],
            item["herb"],
            item["market"],
            item["origin"],
            item["specification"],
            item["price"],
            item["display_unit"],
        ]
        for item in json_response.json()["items"]
    ]
    disposition = csv_response.headers["content-disposition"]
    assert "filename=" in disposition
    assert "filename*=UTF-8''" in disposition
    assert quote("党参", safe="") in disposition
    assert date.today().isoformat() in disposition


def test_csv_stream_emits_first_row_without_consuming_remaining_rows() -> None:
    consumed = 0

    def lazy_rows():
        nonlocal consumed
        for day in (1, 2):
            consumed += 1
            if consumed > 1:
                raise AssertionError("CSV stream consumed rows beyond the requested chunk")
            yield PriceDetailItem(
                date=date(2026, 1, day),
                herb="党参",
                market="安国药市",
                origin="甘肃",
                specification="中条",
                price="50.0000",
            )

    stream = exports_api._stream_csv(lazy_rows())

    assert next(stream) == "\ufeff"
    assert next(stream) == "日期,药材,市场,产地,规格,价格,价格单位\r\n"
    assert consumed == 0
    assert next(stream) == "2026-01-01,党参,安国药市,甘肃,中条,50.0000,元\r\n"
    assert consumed == 1


def test_csv_stream_close_closes_lazy_row_iterator() -> None:
    class ClosingRows:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self):
            yield PriceDetailItem(
                date=date(2026, 1, 1),
                herb="党参",
                market="安国药市",
                origin="甘肃",
                specification="中条",
                price="50.0000",
            )

        def close(self) -> None:
            self.closed = True

    rows = ClosingRows()
    stream = exports_api._stream_csv(rows)
    next(stream)
    next(stream)
    next(stream)

    stream.close()

    assert rows.closed is True


def test_csv_export_does_not_call_eager_price_list_loader(
    client,
    catalog_data: CatalogData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("CSV export must not load all rows into a list")

    monkeypatch.setattr(
        exports_api,
        "load_public_price_rows",
        fail_if_called,
        raising=False,
    )

    response = client.get(
        "/api/v1/exports/prices.csv",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 200


def test_public_price_export_iterator_uses_streaming_execution_options(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    iterator_factory = getattr(exports_api, "iter_public_price_rows", None)
    assert callable(iterator_factory), "CSV export needs a dedicated lazy row iterator"
    query = PriceRangeQuery(series_id=catalog_data.anguo_series_id)

    with session_factory() as session:
        execution_options: list[dict[str, object]] = []
        execute = session.execute

        def capture_execute(statement, *args, **kwargs):
            execution_options.append(dict(statement.get_execution_options()))
            return execute(statement, *args, **kwargs)

        monkeypatch.setattr(session, "execute", capture_execute)
        rows = iterator_factory(session, query)

        assert execution_options == [{"stream_results": True, "yield_per": 500}]
        first = next(rows)
        rows.close()

    assert first.date == date(2026, 1, 3)
    assert execution_options == [{"stream_results": True, "yield_per": 500}]


def test_public_price_export_iterator_executes_before_consuming_and_closes_result(
    catalog_data: CatalogData,
) -> None:
    class TrackingResult:
        def __init__(self) -> None:
            self.consumed = 0
            self.closed = False
            self._rows = iter(
                [
                    SimpleNamespace(
                        quote_date=date(2026, 1, 3),
                        herb="党参",
                        market="安国药市",
                        origin="甘肃",
                        specification="中条",
                        source_price=Decimal("52.34567"),
                    ),
                    SimpleNamespace(
                        quote_date=date(2026, 1, 2),
                        herb="党参",
                        market="安国药市",
                        origin="甘肃",
                        specification="中条",
                        source_price=Decimal("51.2"),
                    ),
                ]
            )

        def __iter__(self):
            return self

        def __next__(self):
            row = next(self._rows)
            self.consumed += 1
            return row

        def close(self) -> None:
            self.closed = True

    class TrackingSession:
        def __init__(self, result: TrackingResult) -> None:
            self.result = result
            self.executed = False

        def execute(self, _statement):
            self.executed = True
            return self.result

    result = TrackingResult()
    session = TrackingSession(result)

    rows = exports_api.iter_public_price_rows(
        session,
        PriceRangeQuery(series_id=catalog_data.anguo_series_id),
    )

    assert session.executed is True
    assert result.consumed == 0
    assert next(rows).date == date(2026, 1, 3)
    assert result.consumed == 1
    rows.close()
    assert result.closed is True


def test_csv_query_failure_is_public_503_before_streaming(
    session_factory: sessionmaker,
    catalog_data: CatalogData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_session_factory():
        session = session_factory()

        def fail_execute(*_args, **_kwargs):
            raise SQLAlchemyError("private database detail")

        monkeypatch.setattr(session, "execute", fail_execute)
        return session

    with TestClient(
        create_app(failing_session_factory),
        raise_server_exceptions=False,
    ) as failure_client:
        response = failure_client.get(
            "/api/v1/exports/prices.csv",
            params={"series_id": catalog_data.anguo_series_id},
        )

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "private database detail" not in response.text


def test_csv_escapes_formula_text_and_never_exports_internal_fields(
    client,
    session_factory: sessionmaker,
    catalog_data: CatalogData,
) -> None:
    with session_factory.begin() as session:
        session.execute(
            update(Herb)
            .where(Herb.id == catalog_data.dangshen_id)
            .values(name="=恶意药材")
        )
        session.execute(
            update(Market)
            .where(Market.id == catalog_data.anguo_market_id)
            .values(name="+恶意市场")
        )
        session.execute(
            update(Region)
            .where(Region.id == catalog_data.gansu_region_id)
            .values(name="-恶意产地")
        )
        session.execute(
            update(HerbSpecification)
            .where(HerbSpecification.id == catalog_data.dangshen_specification_id)
            .values(name="@恶意规格")
        )

    response = client.get(
        "/api/v1/exports/prices.csv",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert response.status_code == 200
    text = response.content.decode("utf-8-sig")
    row = list(csv.reader(io.StringIO(text)))[1]
    assert row[1:5] == ["'=恶意药材", "'+恶意市场", "'-恶意产地", "'@恶意规格"]
    for internal in ("raw_artifact", "series_id", "unit_status", "first_seen_at"):
        assert internal not in text


def test_csv_has_public_errors_and_concrete_openapi(
    client,
    catalog_data: CatalogData,
) -> None:
    missing = client.get("/api/v1/exports/prices.csv", params={"series_id": 999999})
    invalid = client.get("/api/v1/exports/prices.csv", params={"series_id": "secret"})
    reversed_range = client.get(
        "/api/v1/exports/prices.csv",
        params={
            "series_id": catalog_data.anguo_series_id,
            "start_date": "2026-02-02",
            "end_date": "2026-02-01",
        },
    )
    success = client.get(
        "/api/v1/exports/prices.csv",
        params={"series_id": catalog_data.anguo_series_id},
    )

    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/json")
    assert missing.json()["error"]["code"] == "PRICE_SERIES_NOT_FOUND"
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    assert reversed_range.status_code == 422
    assert reversed_range.headers["content-type"].startswith("application/json")
    assert reversed_range.json()["error"]["code"] == "INVALID_DATE_RANGE"
    operation = client.get("/openapi.json").json()["paths"][
        "/api/v1/exports/prices.csv"
    ]["get"]
    assert operation["responses"]["200"]["content"]["text/csv"]["schema"] == {
        "type": "string",
        "format": "binary",
    }
    assert success.headers["content-type"].split(";", 1)[0] in operation[
        "responses"
    ]["200"]["content"]
    error_schema = {"$ref": "#/components/schemas/PublicErrorEnvelope"}
    for status in ("404", "422", "500", "503"):
        assert operation["responses"][status]["content"]["application/json"][
            "schema"
        ] == error_schema


def test_empty_filtered_csv_filename_still_contains_herb_and_export_date(
    client,
    catalog_data: CatalogData,
) -> None:
    response = client.get(
        "/api/v1/exports/prices.csv",
        params={
            "series_id": catalog_data.anguo_series_id,
            "start_date": "2030-01-01",
            "end_date": "2030-01-02",
        },
    )

    assert response.status_code == 200
    assert list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")))) == [
        ["日期", "药材", "市场", "产地", "规格", "价格", "价格单位"]
    ]
    disposition = response.headers["content-disposition"]
    assert quote("党参", safe="") in disposition
    assert date.today().isoformat() in disposition
