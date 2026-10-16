from fastapi.testclient import TestClient

from herb_price_pipeline.api.app import create_app


def test_health_endpoint_returns_chinese_ready_state() -> None:
    client = TestClient(create_app())
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "message": "服务运行正常"}
