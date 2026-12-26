from datetime import timedelta

import pytest

from tests.api.test_anomalies import prices, replace_observations

URL = "/api/v1/anomalies/report"


@pytest.mark.parametrize("last,level", [
    ("107.9999", "low"), ("92", "medium"), ("111.9999", "medium"),
    ("112", "high"), ("85", "high"),
])
def test_report_uses_unrounded_change_and_prior_quotes(client, session_factory, catalog_data, last, level):
    sid = catalog_data.anguo_series_id
    rows = prices(92, last=last)
    target = rows[-1][0]
    replace_observations(session_factory, sid, rows)
    result = client.get(URL, params=dict(series_id=sid, start_date=target, end_date=target))
    assert result.status_code == 200
    event = result.json()["items"][0]
    assert event["risk"]["level"] == level
    assert "3σ" in event["risk"]["summary"] and "IQR" in event["risk"]["summary"]
    assert ("上涨" if float(last) > 100 else "下跌") in event["risk"]["summary"]
    assert [v["days"] for v in event["risk"]["changes"]] == [7, 30, 90]
    assert "均为 100 元" in event["risk"]["summary"]
    assert event["follow_up"]["state"] == "pending"
    assert client.get(URL, params={"series_id": 9999999}).status_code == 404


@pytest.mark.parametrize("last,after,state", [
    ("110", "105", "retained"), ("90", "95", "retained"),
    ("90", "96", "faded"), ("110", "90", "faded"), ("110", None, "missing"),
])
def test_follow_up_requires_exact_date_and_does_not_affect_risk(
    client, session_factory, catalog_data, last, after, state,
):
    sid = catalog_data.anguo_series_id
    rows = prices(last=last)
    target = rows[-1][0]
    rows += [(target + timedelta(days=6), "999"), (target + timedelta(days=8), "999")]
    if after:
        rows.append((target + timedelta(days=7), after))
    replace_observations(session_factory, sid, rows)

    def day(n):
        response = client.get(URL, params=dict(series_id=sid, start_date=target,
                                               end_date=target + timedelta(days=n)))
        assert response.status_code == 200
        return next(e for e in response.json()["items"] if e["date"] == str(target))

    before, later = day(0), day(8)
    assert before["follow_up"]["state"] == "pending"
    assert later["follow_up"]["state"] == state
    assert later["risk"] == before["risk"]
    assert later["risk"]["changes"][-1]["change"] is None


def test_report_uses_same_visibility_and_limits(client, catalog_data):
    assert client.get(URL, params=dict(series_id=catalog_data.anguo_series_id,
                      start_date="2024-01-01", end_date="2026-01-01")).status_code == 422
    assert client.get(URL, params=dict(series_id=catalog_data.anguo_series_id,
                      start_date="0001-01-01", end_date="0001-01-01")).json()["items"] == []


@pytest.mark.parametrize("last,level", [("112", "medium"), ("115", "high")])
def test_single_rule_needs_fifteen_percent_for_high(client, session_factory, catalog_data, last, level):
    sid = catalog_data.anguo_series_id
    rows = prices(62, last=last)
    rows[30] = (rows[30][0], "160")
    replace_observations(session_factory, sid, rows)
    report = client.get(URL, params={"series_id": sid}).json()
    event = report["items"][0]
    assert event["rules"] == ["iqr"]
    assert event["risk"]["level"] == level
    assert "四分位距为零" in event["risk"]["summary"]


def test_public_overview_tracks_catalog_visibility_and_matches_report(client, session_factory, catalog_data):
    from sqlalchemy import update
    from herb_price_pipeline.database.models import HerbDisplayConfig

    sid = catalog_data.anguo_series_id
    rows = prices(100, "115")
    replace_observations(session_factory, sid, rows)
    replace_observations(session_factory, catalog_data.huangqi_series_id, prices(210, "99"))
    with session_factory.begin() as session:
        session.execute(update(HerbDisplayConfig).where(
            HerbDisplayConfig.herb_id == catalog_data.huangqi_id).values(public_visible=False))
    response = client.get("/api/v1/anomalies/overview")
    assert response.status_code == 200
    data = response.json()
    assert data["series_count"] == 2 and data["end_date"] == str(rows[-1][0])
    assert data["start_date"] == str(rows[-90][0])
    assert len(data["items"]) == 1
    event = data["items"][0]
    assert event["series_id"] == sid and event["herb_id"] == catalog_data.dangshen_id
    assert event["herb"] == "党参"
    assert event["risk"] == client.get(URL, params={"series_id": sid}).json()["items"][0]["risk"]
    assert set(event).isdisjoint({"feedback", "status", "note", "owner"})
    with session_factory.begin() as session:
        session.execute(update(HerbDisplayConfig).values(public_visible=False))
    empty = client.get("/api/v1/anomalies/overview").json()
    assert empty["items"] == [] and empty["end_date"] is None
