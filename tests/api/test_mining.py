from __future__ import annotations

import copy
import json

import pytest
from sqlalchemy import update

from herb_price_pipeline.database.models import DataSource, Herb, HerbDisplayConfig, Market, PriceSeries


@pytest.fixture
def mining_bundle(catalog_data):
    identities = [
        dict(series_id="zyctd-dangshen-anguo-gansu-zhongtiao", source="zyctd", herb="党参",
             market="安国药市", origin="甘肃", specification="中条", unit="", unit_status="unknown",
             api_series_id=catalog_data.anguo_series_id, herb_id=catalog_data.dangshen_id),
        dict(series_id="zyctd-huangqi-anguo-gansu-tonghuo", source="zyctd", herb="黄芪",
             market="安国药市", origin="甘肃", specification="统货", unit="", unit_status="unknown",
             api_series_id=catalog_data.huangqi_series_id, herb_id=catalog_data.huangqi_id),
    ]
    months = [f"{year}-{month:02d}" for year in range(2020, 2025) for month in range(1, 13)][1:]
    later = [f"2025-{month:02d}" for month in range(1, 13)]
    feature = dict(n=len(months), mean_return_pct=0.2, volatility_pct=3.0, large_change_fraction=0.1)
    later_feature = {**feature, "n": len(later)}
    return dict(
        schema_version="price-mining-v1", batch_id="test-batch", as_of="2026-11-12", data_as_of="2026-11-11",
        discovery_period=dict(start="2020-01", end="2024-12", common_months=months),
        later_period=dict(start="2025-01", end="2026-10", common_months=later),
        method=dict(
            returns="100 * (price_mean / previous_price_mean - 1)",
            features=["mean_return_pct", "volatility_pct", "large_change_fraction"],
            discovery_min_returns=48, later_min_common_months=12,
            kmeans=dict(k_candidates=[2, 3, 4, 5], random_state=20261112, n_init=20, algorithm="lloyd", min_cluster_size=2),
            association=dict(algorithm="FP-Growth", min_support=0.1, min_confidence=0.6, min_lift=1.2, max_len=2, change_threshold_pct=5, threshold_atol_pct=1.7763568394002505e-13),
            correlation="Pearson",
        ),
        coverage=[{**identity, "discovery_n": len(months), "later_n": len(later), "included": True, "reason": ""} for identity in identities],
        clusters=dict(status="insufficient", selected_k=None, silhouette=None, stability_fraction=None,
                      candidates=[], profiles=[], members=[{**identity, "cluster": None, "later_cluster": None,
                      "discovery": feature.copy(), "later": later_feature.copy()} for identity in identities]),
        rules=[dict(antecedent=dict(series_id=identities[0]["series_id"], herb="党参", direction="up"),
                    consequent=dict(series_id=identities[1]["series_id"], herb="黄芪", direction="down"),
                    discovery=dict(n=59, antecedent_n=10, consequent_n=12, joint_n=8,
                                   support=8 / 59, confidence=0.8, lift=0.8 / (12 / 59)),
                    later=dict(n=12, antecedent_n=0, consequent_n=0, joint_n=0, support=0.0, confidence=None, lift=None),
                    later_meets_thresholds=False)],
        correlations=[dict(left_series_id=identities[0]["series_id"], right_series_id=identities[1]["series_id"],
                           discovery_r=0.25, later_r=None, discovery_n=59, later_n=12)],
        notices=["当前修订快照的探索性描述；同期关联不是预测或因果关系。"],
    )


def configure_bundle(tmp_path, monkeypatch, bundle):
    path = tmp_path / "private-mining.json"
    path.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("HERB_MINING_BUNDLE", str(path))
    return path


def test_unconfigured_mining_is_preparing(research_client, monkeypatch):
    monkeypatch.delenv("HERB_MINING_BUNDLE", raising=False)
    response = research_client.get("/api/v1/mining")
    assert response.status_code == 200
    assert response.json() == {"status": "preparing", "message": "关联分析结果正在准备中"}


def test_valid_bundle_is_read_only_ready(research_client, tmp_path, monkeypatch, mining_bundle):
    path = configure_bundle(tmp_path, monkeypatch, mining_bundle)
    original = path.read_bytes()
    response = research_client.get("/api/v1/mining")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "analysis": mining_bundle}
    assert path.read_bytes() == original


def test_reuse_requires_identical_content_and_live_visibility(
    research_client, tmp_path, monkeypatch, mining_bundle, catalog_data, session_factory,
):
    import os
    from herb_price_pipeline.api import mining

    path = configure_bundle(tmp_path, monkeypatch, mining_bundle)
    stat = path.stat()
    mining._validated_bundle.cache_clear()
    url = "/api/v1/mining"
    assert research_client.get(url).json()["status"] == "ready"
    assert research_client.get(url).json()["status"] == "ready"
    assert mining._validated_bundle.cache_info().hits == 1
    next_batch = path.read_bytes().replace(b"test-batch", b"next-batch")
    path.write_bytes(next_batch)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert research_client.get(url).json()["analysis"]["batch_id"] == "next-batch"
    path.write_bytes(b"{}")
    assert research_client.get(url).json()["status"] == "unavailable"
    path.write_bytes(next_batch)
    assert research_client.get(url).json()["status"] == "ready"
    with session_factory.begin() as session:
        session.execute(update(HerbDisplayConfig).where(
            HerbDisplayConfig.herb_id == catalog_data.huangqi_id
        ).values(public_visible=False))
    assert research_client.get(url).json()["status"] == "unavailable"


def test_excluded_public_series_are_preserved(research_client, tmp_path, monkeypatch, mining_bundle):
    mining_bundle["coverage"][1].update(included=False, discovery_n=0, reason="insufficient_discovery_returns")
    mining_bundle["clusters"]["members"].pop()
    mining_bundle["rules"] = []
    mining_bundle["correlations"] = []
    configure_bundle(tmp_path, monkeypatch, mining_bundle)
    response = research_client.get("/api/v1/mining")
    assert response.json()["status"] == "ready"
    assert response.json()["analysis"]["coverage"][1]["reason"] == "insufficient_discovery_returns"


@pytest.mark.parametrize("corruption", ["invalid_json", "missing", "extra", "nan", "inf", "string_number", "negative_count", "duplicate_identity", "member_identity", "unknown_rule", "unknown_correlation", "invalid_counts", "invalid_metrics", "bad_period", "missing_member"])
def test_malformed_bundle_fails_closed_without_path(research_client, tmp_path, monkeypatch, mining_bundle, corruption):
    bundle = copy.deepcopy(mining_bundle)
    if corruption == "missing":
        del bundle["coverage"]
    elif corruption == "extra":
        bundle["private_path"] = "secret-path"
    elif corruption in ("nan", "inf", "string_number"):
        bundle["clusters"]["members"][0]["discovery"]["volatility_pct"] = {"nan": float("nan"), "inf": float("inf"), "string_number": "3.0"}[corruption]
    elif corruption == "negative_count":
        bundle["rules"][0]["discovery"]["joint_n"] = -1
    elif corruption == "duplicate_identity":
        bundle["coverage"].append(bundle["coverage"][0])
    elif corruption == "member_identity":
        bundle["clusters"]["members"][0]["herb"] = "不匹配"
    elif corruption == "unknown_rule":
        bundle["rules"][0]["antecedent"]["series_id"] = "private-series"
    elif corruption == "unknown_correlation":
        bundle["correlations"][0]["left_series_id"] = "private-series"
    elif corruption == "invalid_counts":
        bundle["rules"][0]["discovery"]["joint_n"] = 11
    elif corruption == "invalid_metrics":
        bundle["rules"][0]["discovery"]["support"] = 0.5
    elif corruption == "bad_period":
        bundle["later_period"]["common_months"].append("2020-12")
    elif corruption == "missing_member":
        bundle["clusters"]["members"].pop()
    path = configure_bundle(tmp_path, monkeypatch, bundle)
    if corruption == "invalid_json":
        path.write_text("{broken", encoding="utf-8")
    response = research_client.get("/api/v1/mining")
    assert response.status_code == 200
    assert response.json() == {"status": "unavailable", "message": "关联分析结果暂时不可用，请稍后重试"}
    assert str(tmp_path) not in response.text


@pytest.mark.parametrize("change", ["hidden", "herb_disabled", "source_disabled", "series_disabled", "market_disabled", "primary_changed", "identity_changed", "excluded_hidden", "coverage_removed"])
def test_catalog_changes_invalidate_entire_snapshot(research_client, session_factory, catalog_data, tmp_path, monkeypatch, mining_bundle, change):
    if change == "excluded_hidden":
        mining_bundle["coverage"][1].update(included=False, discovery_n=0, reason="insufficient_discovery_returns")
        mining_bundle["clusters"]["members"].pop()
        mining_bundle["rules"] = []
        mining_bundle["correlations"] = []
    if change == "coverage_removed":
        mining_bundle["coverage"].pop()
        mining_bundle["clusters"]["members"].pop()
        mining_bundle["rules"] = []
        mining_bundle["correlations"] = []
    configure_bundle(tmp_path, monkeypatch, mining_bundle)
    with session_factory.begin() as session:
        if change in ("hidden", "excluded_hidden"):
            session.execute(update(HerbDisplayConfig).where(HerbDisplayConfig.herb_id == catalog_data.huangqi_id).values(public_visible=False))
        elif change == "herb_disabled":
            session.execute(update(Herb).where(Herb.id == catalog_data.dangshen_id).values(enabled=False))
        elif change == "source_disabled":
            session.execute(update(DataSource).values(enabled=False))
        elif change == "series_disabled":
            session.execute(update(PriceSeries).where(PriceSeries.id == catalog_data.anguo_series_id).values(enabled=False))
        elif change == "market_disabled":
            session.execute(update(Market).where(Market.id == catalog_data.anguo_market_id).values(enabled=False))
        elif change == "primary_changed":
            session.execute(update(HerbDisplayConfig).where(HerbDisplayConfig.herb_id == catalog_data.dangshen_id).values(primary_series_id=catalog_data.bozhou_series_id))
        elif change == "identity_changed":
            session.execute(update(PriceSeries).where(PriceSeries.id == catalog_data.anguo_series_id).values(series_code="changed-series"))
    assert research_client.get("/api/v1/mining").json()["status"] == "unavailable"


def test_missing_or_oversized_bundle_is_unavailable(research_client, tmp_path, monkeypatch):
    path = tmp_path / "missing-private.json"
    monkeypatch.setenv("HERB_MINING_BUNDLE", str(path))
    assert research_client.get("/api/v1/mining").json()["status"] == "unavailable"
    path.write_bytes(b" " * (4 * 1024 * 1024 + 1))
    assert research_client.get("/api/v1/mining").json()["status"] == "unavailable"


def test_ready_clusters_use_fraction_retaining_original_group(mining_bundle):
    from itertools import combinations
    from herb_price_pipeline.api.mining import MiningBundle

    bundle = copy.deepcopy(mining_bundle)
    for index in range(2):
        coverage = copy.deepcopy(bundle["coverage"][index])
        coverage.update(series_id=f"extra-{index}", api_series_id=100 + index, herb_id=100 + index, herb=f"药材{index}")
        member = copy.deepcopy(bundle["clusters"]["members"][index])
        member.update({key: coverage[key] for key in ("series_id", "api_series_id", "herb_id", "herb")})
        bundle["coverage"].append(coverage)
        bundle["clusters"]["members"].append(member)
    for index, member in enumerate(bundle["clusters"]["members"]):
        member["cluster"] = 1 if index < 2 else 2
        member["later_cluster"] = 1 if index == 0 else 2
    bundle["clusters"].update(status="ready", selected_k=2, silhouette=0.5, stability_fraction=0.75,
        candidates=[dict(k=2, silhouette=0.5, min_size=2, status="valid", reason="")],
        profiles=[dict(cluster=label, size=2, mean_return_pct=0.2, volatility_pct=3.0, large_change_fraction=0.1) for label in (1, 2)])
    bundle["correlations"] = [dict(left_series_id=left["series_id"], right_series_id=right["series_id"], discovery_r=0.2, later_r=0.1,
        discovery_n=59, later_n=12) for left, right in combinations(bundle["coverage"], 2)]
    validated = MiningBundle.model_validate(bundle)
    assert validated.clusters.stability_fraction == 0.75
