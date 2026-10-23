from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.api.errors import ApiError


def test_api_error_encodes_date_details_and_preserves_status() -> None:
    application = create_app()

    @application.get("/error")
    def error() -> None:
        raise ApiError(
            status_code=422,
            code="invalid_date",
            message="日期无效",
            details={"as_of": date(2026, 10, 16)},
        )

    response = TestClient(application).get("/error")

    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "invalid_date",
            "message": "日期无效",
            "details": {"as_of": "2026-10-16"},
        }
    }


@pytest.mark.parametrize(
    ("path", "params", "field"),
    [
        (
            "/api/v1/prices/trend",
            {"series_id": "1", "granularity": "week"},
            "granularity",
        ),
        (
            "/api/v1/prices/summary",
            {"series_id": "1", "start_date": "not-a-date"},
            "start_date",
        ),
        (
            "/api/v1/prices/summary",
            {"series_id": "private-token-123"},
            "series_id",
        ),
    ],
)
def test_request_validation_errors_use_sanitized_public_envelope(
    client,
    path: str,
    params: dict[str, str],
    field: str,
) -> None:
    response = client.get(path, params=params)

    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "VALIDATION_ERROR",
            "message": "请求参数格式不正确",
            "details": {
                "errors": [
                    {
                        "field": field,
                        "message": "参数值不正确",
                    }
                ]
            },
        }
    }


class BrokenDatabaseSession:
    def scalar(self, _statement):
        raise SQLAlchemyError(
            "SELECT password FROM users; mysql://root:secret@localhost/private"
        )

    def close(self) -> None:
        return None


def test_database_errors_are_503_and_do_not_leak_internal_details() -> None:
    application = create_app(lambda: BrokenDatabaseSession())

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/prices", params={"series_id": 1})

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "DATABASE_UNAVAILABLE",
            "message": "数据库暂时不可用，请稍后重试",
            "details": {},
        }
    }
    body = response.text.lower()
    for secret in (
        "select password",
        "mysql://",
        "root:secret",
        "localhost",
        "traceback",
        "sqlalchemy",
        "d:\\",
    ):
        assert secret not in body


def test_unknown_errors_are_stable_500_and_do_not_leak_exception_text() -> None:
    application = create_app()

    @application.get("/unexpected")
    def unexpected() -> None:
        raise RuntimeError(
            "password=hunter2 at D:\\private\\secrets.py; traceback follows"
        )

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/unexpected")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "服务器内部错误，请稍后重试",
            "details": {},
        }
    }
    body = response.text.lower()
    for secret in ("hunter2", "d:\\private", "traceback", "runtimeerror"):
        assert secret not in body
