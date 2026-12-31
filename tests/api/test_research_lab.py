from datetime import date

import pytest

from herb_price_pipeline.api import research_lab as lab
from herb_price_pipeline.database.models import Market, PriceObservation


def test_lab_serves_only_matching_public_forecasts(research_client, catalog_data, session_factory):
    payload = research_client.get("/api/v1/research/lab").json()
    [item] = payload["series"]
    assert item["series_id"] == catalog_data.anguo_series_id
    assert item["herb"] == "党参"
    assert {r["target"] for r in item["forecasts"]} == {"2027-01", "2027-02"}
    assert len(item["forecasts"]) == 6
    assert len(item["history"]) == 12
    with session_factory.begin() as session:
        session.get(Market, catalog_data.anguo_market_id).name = "其他市场"
    assert research_client.get("/api/v1/research/lab").json()["series"] == []


def test_publication_consistency():
    result = lab.read_snapshot()
    assert len(result.series) == 28
    assert len(result.industry) == 82
    assert result.industry[-1].value == 2185.74
    assert result.coverage.policy == 11
    assert len(result.factors) == len(result.context) == 5
    for item in result.series:
        for f in item.forecasts:
            if f.score < 0.5:
                assert f.price == item.history[-1].price
    rows = [r for r in result.comparison if r.group == "transfer" and r.period == "replay" and r.h == 1]
    assert {r.n for r in rows} == {180}
    assert all(not r.model.startswith("frozen_") for r in rows)
    assert next(r for r in rows if r.model == "both").da == pytest.approx(70)


def test_parsed_lab_keeps_request_ids_and_actuals_separate(
    research_client, catalog_data, monkeypatch, tmp_path,
):
    path = tmp_path / "lab.json"
    path.write_bytes(lab.SNAPSHOT.read_bytes())
    monkeypatch.setenv("HERB_RESEARCH_LAB", str(path))
    lab._validated_publication.cache_clear()
    monkeypatch.setattr(lab, "actuals", lambda *args: {catalog_data.anguo_series_id: 25.0})
    url = "/api/v1/research/lab"
    first = research_client.get(url).json()["series"][0]
    assert first["forecasts"][0]["actual"] == 25
    monkeypatch.setattr(lab, "actuals", lambda *args: {})
    assert research_client.get(url).json()["series"][0]["forecasts"][0]["actual"] is None
    assert lab._validated_publication.cache_info().hits == 1
    baseline = lab._validated_publication(path.read_bytes())
    assert len(baseline.series) == 28
    assert all(s.series_id is None and s.herb_id is None for s in baseline.series)
    assert all(f.actual is None for s in baseline.series for f in s.forecasts)
    path.write_bytes(b"{}")
    assert research_client.get(url).status_code == 503


def test_complete_month_required(session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    with session_factory.begin() as session:
        assert lab.actuals(session, [sid], "2026-01", date(2026, 2, 1)) == {}
        for day in range(4, 32):
            session.add(PriceObservation(series_id=sid, quote_date=date(2026, 1, day),
                                         source_price=51, unit_status="unknown"))
        session.flush()
        assert lab.actuals(session, [sid], "2026-01", date(2026, 1, 31)) == {}
        assert lab.actuals(session, [sid], "2026-01", date(2026, 2, 1)) == {sid: 51}


def test_horizon_comparisons_are_scoped_to_design():
    data = lab.read_snapshot()
    for period, n in [("replay", 64), ("november", 8), ("matched", 56), ("fixed", 64), ("fixed_matched", 56)]:
        rows = [r for r in data.comparison if r.group == "core" and r.period == period and r.h == 2]
        assert {r.n for r in rows} == {n}
        assert len(rows) == len({r.model for r in rows})
        assert {"both", "full", "frozen_arima", "frozen_xgboost", "frozen_lstm_univariate"} <= {r.model for r in rows}


def test_corrupt_publication_does_not_leak_paths(research_client, tmp_path, monkeypatch):
    broken = tmp_path / "private.json"
    broken.write_text('{"series":[]}')
    monkeypatch.setattr(lab, "SNAPSHOT", broken)
    response = research_client.get("/api/v1/research/lab")
    assert response.status_code == 503
    assert "private.json" not in response.text


def test_default_app_keeps_public_overview_without_local_routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/anomalies/overview" in paths
    for prefix in ("mining", "research", "workspace", "assistant"):
        assert not any(path.startswith(f"/api/v1/{prefix}") for path in paths)
    assert client.get("/api/v1/mining").status_code == 404
    assert client.get("/api/v1/research/lab").status_code == 404
