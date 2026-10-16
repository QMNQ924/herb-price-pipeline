from datetime import date

from fastapi.testclient import TestClient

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
