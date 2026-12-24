from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.api.workspace import install
from herb_price_pipeline.database.models import PriceObservation, PriceSeries


@pytest.fixture
def local(monkeypatch, tmp_path, session_factory, catalog_data):
    for key in ("HERB_LOCAL_MODEL", "HERB_MINING_BUNDLE", "HERB_PREDICTION_BUNDLE"):
        monkeypatch.delenv(key, raising=False)
    app = create_app(session_factory)
    install(app, tmp_path / "workspace", data_root=tmp_path)
    with TestClient(app, headers={"X-Herb-Client": "web"}) as client:
        yield client


def url(sid):
    return f"/api/v1/profile/{sid}/analysis"


def test_report_is_local_only(client, catalog_data):
    assert client.get(url(catalog_data.anguo_series_id)).status_code == 404


def test_exact_series_and_missing_history(local, catalog_data):
    path = url(catalog_data.anguo_series_id)
    report = local.get(path).json()
    assert report["latest"] == 52 and report["as_of"] == "2026-01-03"
    assert report["identity"]["market"] == "安国药市"
    assert [r["price"] for r in report["markets"]] == [52, 53]
    assert report["days"] == 3 and report["events"]["evaluated"] == 0
    assert report["percentile"] == pytest.approx(83.33)
    assert all(r["change"] is None for r in report["changes"])
    assert not report["monthly"] and not report["weekly"] and not report["peers"]
    assert not report["season"] and not report["model_enabled"]
    assert local.get(url(catalog_data.huangqi_series_id)).status_code == 404
    assert local.get(url(9999)).status_code == 404
    assert local.post(path, json={"version": report["version"]}).json()["mode"] == "template"


def test_revisions_and_private_markets(local, session_factory, catalog_data):
    path = url(catalog_data.anguo_series_id)
    old = local.get(path).json()
    with session_factory.begin() as s:
        s.get(PriceSeries, catalog_data.bozhou_series_id).market.enabled = False
        s.add(PriceObservation(series_id=catalog_data.anguo_series_id, quote_date=date(2026, 1, 10),
                               source_price=Decimal("65"), unit_status="unknown"))
    new = local.get(path).json()
    assert new["changes"][0]["change"] == 25.0 and not new["markets"]
    assert new["changes"][1]["change"] is None
    assert local.post(path, json={"version": old["version"]}).status_code == 409
    assert local.get(url(catalog_data.bozhou_series_id)).status_code == 404


def test_full_month_and_calendar_gap(local, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    with session_factory.begin() as s:
        for offset in range(31):
            s.add(PriceObservation(series_id=sid, quote_date=date(2025, 1, 1) + timedelta(days=offset),
                                   source_price=Decimal("40"), unit_status="unknown"))
        s.add(PriceObservation(series_id=sid, quote_date=date(2024, 1, 1),
                               source_price=Decimal("100"), unit_status="unknown"))
        s.add(PriceObservation(series_id=sid, quote_date=date(2025, 12, 26),
                               source_price=Decimal("20"), unit_status="unknown"))
    report = local.get(url(sid)).json()
    assert report["season"] == {"mean": 40, "years": 1, "change": 30}
    assert report["changes"][0]["change"] is None  # Dec 26 cannot stand in for Dec 27


def test_model_guard_and_snapshot(local, catalog_data, monkeypatch, session_factory):
    with session_factory.begin() as s:
        for offset in [7, 30, 90]:
            s.add(PriceObservation(series_id=catalog_data.anguo_series_id,
                                   quote_date=date(2026, 1, 3) - timedelta(days=offset),
                                   source_price=Decimal("52"), unit_status="unknown"))
    path = url(catalog_data.anguo_series_id)
    monkeypatch.setenv("HERB_LOCAL_MODEL", "qwen2.5:3b")
    body = {"version": local.get(path).json()["version"]}
    assert local.post(path, json={**body, "prompt": "free text"}).status_code == 422
    assert local.post(path, json=body, headers={"X-Herb-Client": ""}).status_code == 403
    calls = []

    def generate(client, endpoint, *, json):
        assert endpoint == "http://127.0.0.1:11434/api/generate"
        assert "安国药市" not in json["prompt"] and "党参" not in json["prompt"]
        calls.append(endpoint)
        reply = "建议买入，明天上涨80%" if len(calls) == 1 else "最新报价与七天前、三十天前、九十天前相比持平。"
        return httpx.Response(200, request=httpx.Request("POST", endpoint),
                              json={"done": True, "response": reply})

    monkeypatch.setattr(httpx.Client, "post", generate)
    result = local.request("POST", path, json=body).json()
    assert result["mode"] == "template" and "80%" not in str(result)
    result = local.request("POST", path, json=body).json()
    assert result["mode"] == "local" and "最新报价" in result["text"]
    assert result["version"] == body["version"]

def test_check_model_direction_for_each_period():
    from herb_price_pipeline.api.alerts import _matches_comparisons

    facts = "与七天前相比持平，与三十天前相比下跌，与九十天前相比下跌"
    assert _matches_comparisons(facts, "最新报价与七天前相比持平，与三十天前、九十天前相比下跌。")
    assert not _matches_comparisons(facts, "最新报价与七天前相比下跌，与三十天前、九十天前相比持平。")
    assert not _matches_comparisons(facts, facts + "，供需失衡。")
    assert not _matches_comparisons(facts, facts.replace("下跌", "连续下跌"))
    assert not _matches_comparisons(facts, facts.replace("七天前", "三十天前"))


def test_latest_anomaly_uses_most_recent_date(local, session_factory, catalog_data):
    from tests.api.test_anomalies import prices, replace_observations

    sid = catalog_data.anguo_series_id
    observations = prices(last="110")
    end = observations[-1][0] + timedelta(days=1)
    replace_observations(session_factory, sid, observations + [(end, "90")])
    result = local.get(url(sid)).json()["events"]
    assert result["count"] == 2
    assert result["last"]["date"] == end.isoformat()
    assert result["last"]["change_percent"] == "-18.18"
