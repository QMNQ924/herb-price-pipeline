from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from statistics import mean, pstdev

import pytest
from sqlalchemy import update

from herb_price_pipeline.database.models import (
    DataSource, Herb, HerbDisplayConfig, PriceObservation, PriceSeries,
)
from tests.api.test_pricing import PRICE_SERIES_NOT_FOUND, replace_observations


START = date(2026, 1, 1)


def prices(count=62, last="105"):
    return [(START + timedelta(days=offset), "100" if offset < count - 1 else last)
            for offset in range(count)]


def query(client, series_id, **params):
    return client.get("/api/v1/anomalies", params={"series_id": series_id, **params})


@pytest.mark.parametrize("last,change", [("105", "5.00"), ("95", "-5.00")])
def test_flat_daily_prices_then_five_percent_jump_and_full_response_contract(
    client, session_factory, catalog_data, last, change,
):
    sid = catalog_data.anguo_series_id
    observations = prices(last=last)
    replace_observations(session_factory, sid, observations)
    target = observations[-1][0]
    response = query(client, sid, start_date=target, end_date=target)
    assert response.status_code == 200
    assert response.json() == {
        "series_id": sid,
        "context": {"herb": "党参", "market": "安国药市", "origin": "甘肃", "specification": "中条"},
        "start_date": target.isoformat(), "end_date": target.isoformat(),
        "data_as_of": target.isoformat(), "rule_version": "daily-returns-v1",
        "reference_days": 60, "min_reference_count": 30, "min_change_percent": 5,
        "evaluated_days": 1, "skipped_gap_days": 0, "skipped_reference_days": 0,
        "points": [{"date": target.isoformat(), "price": f"{last}.0000"}],
        "items": [{"date": target.isoformat(), "price": f"{last}.0000", "previous_price": "100.0000",
                   "change_percent": change, "reference_count": 60, "rules": ["3sigma", "iqr"],
                   "sigma_lower": 0.0, "sigma_upper": 0.0, "iqr_lower": 0.0, "iqr_upper": 0.0}],
    }


def test_price_floor_is_checked_before_percent_rounding(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    observations = prices(last="104.9999")
    replace_observations(session_factory, sid, observations)
    response = query(client, sid, start_date=observations[-1][0], end_date=observations[-1][0])
    assert response.status_code == 200
    assert response.json()["evaluated_days"] == 1
    assert response.json()["items"] == []


def test_future_prices_cannot_change_historical_events(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    observations = prices()
    target = observations[-1][0]
    future = target + timedelta(days=1)
    replace_observations(session_factory, sid, observations + [(future, "110")])
    before = query(client, sid, start_date=target, end_date=target).json()
    assert "items" in before
    with session_factory.begin() as session:
        session.execute(update(PriceObservation).where(PriceObservation.series_id == sid,
            PriceObservation.quote_date == future).values(source_price=Decimal("9999")))
    after = query(client, sid, start_date=target, end_date=target).json()
    assert before == after
    assert before["data_as_of"] == future.isoformat()
    assert before["items"][0]["sigma_upper"] == 0.0


def test_daily_quotes_are_kept_and_gaps_are_not_bridged(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    observations = prices(65)
    missing = START + timedelta(days=61)
    observations = [(day, value) for day, value in observations if day != missing]
    replace_observations(session_factory, sid, observations)
    response = query(client, sid, start_date=START, end_date=observations[-1][0])
    assert response.status_code == 200
    body = response.json()
    assert len(body["points"]) == 64
    assert body["skipped_gap_days"] == 2
    assert body["skipped_reference_days"] == 30
    assert body["evaluated_days"] == 32
    assert sum(body[key] for key in ("skipped_gap_days", "skipped_reference_days", "evaluated_days")) == len(body["points"])
    assert body["items"][0]["reference_count"] == 58
    assert [point["date"] for point in body["points"]] == [day.isoformat() for day, _ in observations]


def test_jump_after_missing_yesterday_is_not_reported(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    observations = prices()
    target = observations[-1][0]
    replace_observations(session_factory, sid, observations[:-2] + observations[-1:])
    response = query(client, sid, start_date=target, end_date=target)
    assert response.status_code == 200
    body = response.json()
    assert body["skipped_gap_days"] == 1
    assert body["evaluated_days"] == body["skipped_reference_days"] == 0
    assert body["items"] == []


@pytest.mark.parametrize("count,reference,eligible", [(31, 29, False), (32, 30, True)])
def test_reference_count_excludes_target_day_and_accepts_exact_minimum(
    client, session_factory, catalog_data, count, reference, eligible,
):
    sid = catalog_data.anguo_series_id
    observations = prices(count)
    target = observations[-1][0]
    replace_observations(session_factory, sid, observations)
    response = query(client, sid, start_date=target, end_date=target)
    assert response.status_code == 200
    body = response.json()
    assert body["evaluated_days"] == int(eligible)
    assert body["skipped_reference_days"] == int(not eligible)
    assert len(body["items"]) == int(eligible)
    if eligible:
        assert body["items"][0]["reference_count"] == reference


def test_reference_uses_60_calendar_days_not_last_60_returns(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    target = START + timedelta(days=120)
    observations = prices(61, last="100") + [(target - timedelta(days=1), "100"), (target, "105")]
    replace_observations(session_factory, sid, observations)
    response = query(client, sid, start_date=target, end_date=target)
    assert response.status_code == 200
    assert response.json()["skipped_reference_days"] == 1
    assert response.json()["items"] == []


def test_nonconstant_thresholds_use_population_std_and_linear_quartiles(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    values = [Decimal("100")]
    for rate in range(30):
        values.append((values[-1] * (Decimal(1) + Decimal(rate) / 1000)).quantize(Decimal("0.0001")))
    values.append((values[-1] * Decimal("1.20")).quantize(Decimal("0.0001")))
    observations = [(START + timedelta(days=i), str(value)) for i, value in enumerate(values)]
    replace_observations(session_factory, sid, observations)
    target = observations[-1][0]
    response = query(client, sid, start_date=target, end_date=target)
    assert response.status_code == 200
    item = response.json()["items"][0]
    reference = [float((values[i] / values[i - 1] - 1) * 100) for i in range(1, 31)]
    ordered = sorted(reference)
    q1 = ordered[7] * 0.75 + ordered[8] * 0.25
    q3 = ordered[21] * 0.25 + ordered[22] * 0.75
    assert item["sigma_lower"] == pytest.approx(mean(reference) - 3 * pstdev(reference))
    assert item["sigma_upper"] == pytest.approx(mean(reference) + 3 * pstdev(reference))
    assert item["iqr_lower"] == pytest.approx(q1 - 1.5 * (q3 - q1))
    assert item["iqr_upper"] == pytest.approx(q3 + 1.5 * (q3 - q1))


def test_items_descend_points_ascend_and_query_bounds_are_inclusive(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    observations = prices() + [(START + timedelta(days=62), "120")]
    replace_observations(session_factory, sid, observations)
    response = query(client, sid, start_date=observations[-2][0], end_date=observations[-1][0])
    assert response.status_code == 200
    body = response.json()
    assert [p["date"] for p in body["points"]] == [day.isoformat() for day, _ in observations[-2:]]
    assert [p["date"] for p in body["items"]] == [day.isoformat() for day, _ in reversed(observations[-2:])]


def test_default_range_ends_at_series_latest_day(client, session_factory, catalog_data):
    sid = catalog_data.anguo_series_id
    observations = prices(120, last="100")
    replace_observations(session_factory, sid, observations)
    response = query(client, sid)
    assert response.status_code == 200
    body = response.json()
    assert body["end_date"] == observations[-1][0].isoformat()
    assert body["start_date"] == observations[30][0].isoformat()
    assert len(body["points"]) == 90
    assert body["items"] == []


def test_empty_range_keeps_series_latest_date_and_identity(client, catalog_data):
    response = query(client, catalog_data.bozhou_series_id, start_date="2025-01-01", end_date="2025-12-31")
    assert response.status_code == 200
    body = response.json()
    assert body["data_as_of"] == "2026-01-03"
    assert body["context"] == {"herb": "党参", "market": "亳州药市", "origin": "甘肃", "specification": "中条"}
    assert body["points"] == body["items"] == []
    assert body["evaluated_days"] == body["skipped_gap_days"] == body["skipped_reference_days"] == 0


def test_no_observations_defaults_to_today_in_utc_plus_eight(client, catalog_data):
    before = datetime.now(timezone(timedelta(hours=8))).date()
    response = query(client, catalog_data.huangqi_series_id)
    after = datetime.now(timezone(timedelta(hours=8))).date()
    assert response.status_code == 200
    body = response.json()
    assert date.fromisoformat(body["end_date"]) in (before, after)
    assert (date.fromisoformat(body["end_date"]) - date.fromisoformat(body["start_date"])).days == 89
    assert body["data_as_of"] is None
    assert body["points"] == body["items"] == []


@pytest.mark.parametrize("start,end,expected", [("2025-01-01", "2026-01-01", 200),
    ("2025-01-01", "2026-01-02", 422), ("2026-03-02", "2026-03-01", 422),
    ("0001-01-01", "0001-01-01", 200)])
def test_date_range_limits(client, catalog_data, start, end, expected):
    response = query(client, catalog_data.anguo_series_id, start_date=start, end_date=end)
    assert response.status_code == expected
    if expected == 422:
        assert response.json()["error"]["code"] == (
            "INVALID_DATE_RANGE" if start > end else "ANOMALY_RANGE_TOO_LARGE")


def test_start_only_range_too_large_has_a_distinct_error(client, catalog_data):
    response = query(client, catalog_data.bozhou_series_id, start_date="2024-01-01")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ANOMALY_RANGE_TOO_LARGE"
    assert response.json()["error"]["message"] == "查询范围不能超过366天"


@pytest.mark.parametrize("hidden", ["missing", "series", "source", "herb", "private"])
def test_public_access_rejects_hidden_and_missing_series(client, session_factory, catalog_data, hidden):
    sid = catalog_data.anguo_series_id
    if hidden == "missing":
        sid = 999999
    else:
        model, condition, values = {
            "series": (PriceSeries, PriceSeries.id == sid, {"enabled": False}),
            "source": (DataSource, DataSource.id == catalog_data.source_id, {"enabled": False}),
            "herb": (Herb, Herb.id == catalog_data.dangshen_id, {"enabled": False}),
            "private": (HerbDisplayConfig, HerbDisplayConfig.herb_id == catalog_data.dangshen_id, {"public_visible": False}),
        }[hidden]
        with session_factory.begin() as session:
            session.execute(update(model).where(condition).values(**values))
    response = query(client, sid)
    assert response.status_code == 404
    assert response.json() == PRICE_SERIES_NOT_FOUND


def test_openapi_has_explicit_query_and_response_models(client):
    document = client.get("/openapi.json").json()
    assert "/api/v1/anomalies" in document["paths"]
    operation = document["paths"]["/api/v1/anomalies"]["get"]
    assert {item["name"] for item in operation["parameters"]} == {"series_id", "start_date", "end_date"}
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AnomalyResponse"}
