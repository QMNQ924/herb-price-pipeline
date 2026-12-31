from __future__ import annotations

import copy
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    PriceSeries,
)
from tests.api.test_predictions import PREPARING_STATUS, add_run


def bundle_payload(*, data_as_of: date = date(2026, 10, 25)) -> dict:
    return {
        "schema_version": 1,
        "model_name": "weekly_lstm",
        "model_label": "周频 LSTM 实验模型",
        "model_version": "weather-v1",
        "trained_at": None,
        "generated_at": "2026-10-26T10:00:00+08:00",
        "provenance": {"model_sha256": "a" * 64, "feature_sha256": "b" * 64},
        "validation": {
            "sample_count": 42,
            "mae": 1.25,
            "baseline_mae": 0.75,
            "changed_mae": None,
            "baseline_changed_mae": None,
        },
        "series": [{
            "series_code": "zyctd-dangshen-anguo-gansu-zhongtiao",
            "source": "zyctd",
            "herb": "党参",
            "market": "安国药市",
            "origin": "甘肃",
            "specification": "中条",
            "unit_status": "unknown",
            "data_as_of": data_as_of.isoformat(),
            "baseline_price": "51",
            "weather_complete": False,
            "history": [
                {"date": (data_as_of - timedelta(weeks=11 - index)).isoformat(),
                 "price": str(40 + index)}
                for index in range(12)
            ],
            "points": [{
                "target_date": (data_as_of + timedelta(weeks=1)).isoformat(),
                "predicted_price": "52.125",
                "lower_price": None,
                "upper_price": None,
            }],
        }],
    }


@pytest.fixture
def configure_bundle(tmp_path, monkeypatch):
    monkeypatch.delenv("HERB_PREDICTION_BUNDLE", raising=False)

    def configure(payload=None):
        path = tmp_path / "private-model-predictions.json"
        path.write_text(json.dumps(payload if payload is not None else bundle_payload()), encoding="utf-8")
        monkeypatch.setenv("HERB_PREDICTION_BUNDLE", str(path))
        return path

    return configure


def test_bundle_uses_real_database_identity_and_dashboard_provider(
    client, catalog_data, configure_bundle,
) -> None:
    configure_bundle()
    response = client.get(f"/api/v1/predictions/{catalog_data.anguo_series_id}")
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "ready"
    assert result["model_name"] == "weekly_lstm"
    assert result["trained_at"] is None
    assert result["points"] == [{
        "target_date": "2026-11-01",
        "predicted_price": "52.1250",
        "lower_price": None,
        "upper_price": None,
    }]
    assert result["forecast"] == {
        "model_label": "周频 LSTM 实验模型",
        "data_as_of": "2026-10-25",
        "horizon_weeks": 1,
        "is_stale": True,
        "baseline_price": "51.0000",
        "weather_complete": False,
        "history": [
            {"date": entry["date"], "price": f"{float(entry['price']):.4f}"}
            for entry in bundle_payload()["series"][0]["history"]
        ],
        "context": {"source": "zyctd", "herb": "党参", "market": "安国药市", "origin": "甘肃", "specification": "中条"},
        "validation": bundle_payload()["validation"],
    }
    status = client.get("/api/v1/predictions/status")
    assert status.json()["model_version"] == "weather-v1"
    dashboard = client.get(f"/api/v1/dashboard?herb_id={catalog_data.dangshen_id}")
    assert dashboard.status_code == 200
    assert dashboard.json()["prediction"] == result
    assert "provenance" not in result
    assert "series_code" not in result


def test_bundle_checks_all_visibility_gates_in_one_query(session_factory, catalog_data):
    from sqlalchemy import event
    from herb_price_pipeline.api.prediction_bundle import PredictionBundle, matching_bundle_series

    payload = bundle_payload()
    second = dict(payload["series"][0], market="亳州药市", series_code="zyctd-dangshen-bozhou-gansu-zhongtiao")
    payload["series"].append(second)
    bundle = PredictionBundle.model_validate_json(json.dumps(payload))
    with session_factory() as session:
        statements = []
        event.listen(session.connection(), "before_cursor_execute", lambda *args: statements.append(args[2]))
        matches = matching_bundle_series(session, bundle)
        assert set(matches) == {catalog_data.anguo_series_id, catalog_data.bozhou_series_id}
        assert len(statements) == 1


@pytest.mark.parametrize("field,value", [
    ("series_code", "same-names-different-code"),
    ("source", "yt1998"),
    ("herb", "黄芪"),
    ("market", "亳州药市"),
    ("origin", "四川"),
    ("specification", "统货"),
    ("unit_status", "verified"),
])
def test_bundle_never_matches_only_numeric_id_or_partial_dimensions(
    client, catalog_data, configure_bundle, field, value,
) -> None:
    payload = bundle_payload()
    payload["series"][0][field] = value
    configure_bundle(payload)
    assert client.get(f"/api/v1/predictions/{catalog_data.anguo_series_id}").json() == {
        **PREPARING_STATUS, "points": [],
    }
    assert client.get("/api/v1/predictions/status").json() == PREPARING_STATUS


def test_configured_bundle_does_not_mix_uncovered_series_with_published_database(
    client, session_factory, catalog_data, configure_bundle,
) -> None:
    add_run(session_factory, status="published", generated_at=datetime(2026, 11, 1),
            predictions=[(catalog_data.bozhou_series_id, date(2026, 11, 8), "77", "75", "79")])
    configure_bundle()
    response = client.get(f"/api/v1/predictions/{catalog_data.bozhou_series_id}")
    assert response.json() == {**PREPARING_STATUS, "points": []}


@pytest.mark.parametrize("model,field,id_field", [
    (PriceSeries, "enabled", "anguo_series_id"),
    (DataSource, "enabled", "source_id"),
    (Herb, "enabled", "dangshen_id"),
    (HerbDisplayConfig, "public_visible", "dangshen_id"),
])
def test_bundle_honors_public_gate_for_series_and_global_status(
    client, session_factory, catalog_data, configure_bundle, model, field, id_field,
) -> None:
    configure_bundle()
    primary_key = model.herb_id if model is HerbDisplayConfig else model.id
    with session_factory.begin() as session:
        session.execute(update(model).where(primary_key == getattr(catalog_data, id_field)).values(**{field: False}))
    response = client.get(f"/api/v1/predictions/{catalog_data.anguo_series_id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PRICE_SERIES_NOT_FOUND"
    assert client.get("/api/v1/predictions/status").json() == PREPARING_STATUS


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(schema_version=2),
    lambda p: p.update(schema_version=True),
    lambda p: p.update(private_path="/secret/model.pkl"),
    lambda p: p["provenance"].update(model_sha256="a" * 63),
    lambda p: p["provenance"].update(feature_sha256="z" * 64),
    lambda p: p["validation"].update(mae=float("inf")),
    lambda p: p["validation"].update(mae=float("nan")),
    lambda p: p["validation"].update(sample_count=True),
    lambda p: p["validation"].update(sample_count=-1),
    lambda p: p["series"].append(copy.deepcopy(p["series"][0])),
    lambda p: p["series"][0].update(baseline_price="NaN"),
    lambda p: p["series"][0].update(baseline_price="-1"),
    lambda p: p["series"][0].update(baseline_price="50"),
    lambda p: p["series"][0].update(weather_complete="true"),
    lambda p: p["series"][0]["history"].pop(),
    lambda p: p["series"][0]["history"][0].update(date="2026-08-01"),
    lambda p: p["series"][0]["history"][0].update(price="0"),
    lambda p: p["series"][0]["history"][0].update(price=40),
    lambda p: p["series"][0]["points"][0].update(target_date="2026-11-02"),
    lambda p: p["series"][0]["points"][0].update(predicted_price="Infinity"),
    lambda p: p["series"][0]["points"][0].update(lower_price="50"),
    lambda p: p["series"][0]["points"].append(copy.deepcopy(p["series"][0]["points"][0])),
    lambda p: p["series"][0]["points"][0].update(private_path="secret"),
])
def test_invalid_bundle_fails_closed_without_leaking_paths(
    client, catalog_data, configure_bundle, mutation,
) -> None:
    payload = bundle_payload()
    mutation(payload)
    path = configure_bundle(payload)
    for endpoint in ("status", str(catalog_data.anguo_series_id)):
        response = client.get(f"/api/v1/predictions/{endpoint}")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "PREDICTION_UNAVAILABLE"
        assert response.json()["error"]["details"] == {}
        assert str(path) not in response.text


def test_entire_bundle_is_validated_even_for_unmatched_entries(
    client, configure_bundle,
) -> None:
    payload = bundle_payload()
    invalid = copy.deepcopy(payload["series"][0])
    invalid.update(series_code="not-in-database", baseline_price="NaN")
    payload["series"].append(invalid)
    configure_bundle(payload)
    assert client.get("/api/v1/predictions/status").status_code == 503


@pytest.mark.parametrize("contents", [None, "not-json", "{}", "[]"])
def test_configured_missing_or_corrupt_bundle_does_not_fall_back_to_database(
    client, session_factory, catalog_data, configure_bundle, contents,
) -> None:
    add_run(session_factory, status="published", generated_at=datetime(2026, 11, 1),
            predictions=[(catalog_data.anguo_series_id, date(2026, 11, 8), "77", "75", "79")])
    path = configure_bundle()
    if contents is None:
        path.unlink()
    else:
        path.write_text(contents, encoding="utf-8")
    for endpoint in ("status", str(catalog_data.anguo_series_id)):
        assert client.get(f"/api/v1/predictions/{endpoint}").status_code == 503


@pytest.mark.parametrize("offset,expected", [(-1, True), (0, False), (1, False)])
def test_staleness_uses_target_date_and_shanghai_calendar(
    client, catalog_data, configure_bundle, offset, expected,
) -> None:
    today = datetime.now(timezone(timedelta(hours=8))).date()
    configure_bundle(bundle_payload(data_as_of=today + timedelta(days=offset - 7)))
    response = client.get(f"/api/v1/predictions/{catalog_data.anguo_series_id}")
    assert response.status_code == 200
    assert response.json()["forecast"]["is_stale"] is expected


def test_bundle_cache_refreshes_when_file_changes_and_does_not_hide_deletion(
    client, catalog_data, configure_bundle,
) -> None:
    payload = bundle_payload()
    path = configure_bundle(payload)
    url = f"/api/v1/predictions/{catalog_data.anguo_series_id}"
    assert client.get(url).json()["model_version"] == "weather-v1"
    old_stat = path.stat()
    payload["model_version"] = "weather-v2"
    path.write_text(json.dumps(payload), encoding="utf-8")
    os.utime(path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns + 1_000_000))
    assert client.get(url).json()["model_version"] == "weather-v2"
    old_stat = path.stat()
    replacement = path.with_suffix(".new")
    payload["model_version"] = "weather-v3"
    replacement.write_text(json.dumps(payload), encoding="utf-8")
    os.utime(replacement, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
    replacement.replace(path)
    assert client.get(url).json()["model_version"] == "weather-v3"
    path.unlink()
    assert client.get(url).status_code == 503


def test_unconfigured_provider_keeps_database_response_without_forecast_null(
    client, session_factory, catalog_data, monkeypatch,
) -> None:
    monkeypatch.delenv("HERB_PREDICTION_BUNDLE", raising=False)
    add_run(session_factory, status="published", generated_at=datetime(2026, 11, 1),
            predictions=[(catalog_data.anguo_series_id, date(2026, 11, 8), "77", "75", "79")])
    result = client.get(f"/api/v1/predictions/{catalog_data.anguo_series_id}").json()
    assert result["model_name"] == "prophet"
    assert result["points"][0]["predicted_price"] == "77.0000"
    assert "forecast" not in result
