import json

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.analysis.price_mining import analyze_monthly
from herb_price_pipeline.training.monthly_baseline import IDENTITY


def sample(end="2026-11"):
    patterns = [[10, 0, 0, 0, 0], [10.5, .1, 0, 0, 0],
                [-10, 0, 0, 0, 0], [-10.5, -.1, 0, 0, 0],
                [0, 1, 0, -1, 0], [.1, 1.1, 0, -1, 0]]
    identities, rows = [], []
    months = pd.period_range("2020-01", end, freq="M")
    for index, pattern in enumerate(patterns):
        identity = dict(series_id=f"s{index}", source="zyctd", herb=f"药材{index}",
                        market="市场", origin="产地", specification="统", unit="",
                        unit_status="unknown", api_series_id=index + 1, herb_id=index + 1)
        identities.append(identity)
        price = 100.0
        for month_index, month in enumerate(months):
            if month_index:
                price *= 1 + pattern[(month_index - 1) % len(pattern)] / 100
            rows.append({**{key: identity[key] for key in IDENTITY}, "month": str(month),
                         "price_mean": price, "month_closed": month < months[-1],
                         "complete_month": month < months[-1]})
    return pd.DataFrame(rows), pd.DataFrame(identities)


def result_for(monthly, selected):
    result = analyze_monthly(monthly, selected)
    assert isinstance(result, dict), "analyze_monthly must return the analysis artifacts"
    assert set(result) == {"tables", "bundle", "model"}
    return result


def test_missing_months_never_bridge_and_current_month_is_excluded():
    monthly, selected = sample()
    monthly = monthly[~((monthly.series_id == "s0") & (monthly.month == "2023-01"))]
    result = result_for(monthly, selected)
    returns = result["tables"]["returns"].set_index(["series_id", "month"])
    assert not returns.loc[("s0", "2023-01"), "eligible"]
    assert not returns.loc[("s0", "2023-02"), "eligible"]
    assert pd.isna(returns.loc[("s0", "2023-02"), "return_pct"])
    assert returns.loc[("s0", "2025-01"), "eligible"]
    assert not returns.loc[("s0", "2026-11"), "eligible"]
    assert len(result["bundle"]["discovery_period"]["common_months"]) == 57
    assert result["bundle"]["later_period"]["end"] == "2026-10"


def test_future_prices_cannot_change_discovery_selection_model_or_rules():
    monthly, selected = sample()
    original = result_for(monthly, selected)
    monthly.loc[monthly.month >= "2025-01", "price_mean"] *= np.arange(1, len(monthly[monthly.month >= "2025-01"]) + 1)
    revised = result_for(monthly, selected)
    assert original["model"] == revised["model"]
    for key in ("candidates", "profiles", "selected_k", "silhouette"):
        assert original["bundle"]["clusters"][key] == revised["bundle"]["clusters"][key]
    before = [(row["antecedent"], row["consequent"], row["discovery"]) for row in original["bundle"]["rules"]]
    after = [(row["antecedent"], row["consequent"], row["discovery"]) for row in revised["bundle"]["rules"]]
    assert before == after


def test_fpgrowth_keeps_empty_transaction_denominator_and_exact_counts():
    monthly, selected = sample()
    result = result_for(monthly, selected)
    rules = result["bundle"]["rules"]
    rule = next(row for row in rules if row["antecedent"]["series_id"] == "s0" and row["consequent"]["series_id"] == "s1")
    metrics = rule["discovery"]
    assert metrics["n"] == 59
    assert metrics["antecedent_n"] == metrics["consequent_n"] == metrics["joint_n"] == 12
    assert metrics["support"] == pytest.approx(12 / 59)
    assert metrics["confidence"] == 1
    assert metrics["lift"] == pytest.approx(59 / 12)
    assert result["bundle"]["method"]["association"]["algorithm"] == "FP-Growth"
    assert set(result["tables"]["itemsets"]["size"]) == {1, 2}
    assert all(row["antecedent"]["series_id"] != row["consequent"]["series_id"] for row in rules)


def test_zero_later_antecedent_returns_null_conditional_metrics():
    monthly, selected = sample()
    for identifier in selected.series_id:
        price = monthly.loc[(monthly.series_id == identifier) & (monthly.month == "2024-12"), "price_mean"].iloc[0]
        monthly.loc[(monthly.series_id == identifier) & (monthly.month >= "2025-01"), "price_mean"] = price
    result = result_for(monthly, selected)
    assert result["bundle"]["rules"]
    for rule in result["bundle"]["rules"]:
        assert rule["later"]["n"] == 22
        assert rule["later"]["support"] == 0
        assert rule["later"]["confidence"] is None
        assert rule["later"]["lift"] is None
        assert not rule["later_meets_thresholds"]


def test_clustering_uses_population_volatility_stable_labels_and_saved_centers():
    monthly, selected = sample()
    result = result_for(monthly, selected)
    clusters, model = result["bundle"]["clusters"], result["model"]
    assert clusters["status"] == "ready"
    assert all(profile["size"] >= 2 for profile in clusters["profiles"])
    ordering = [(p["volatility_pct"], p["mean_return_pct"], p["large_change_fraction"]) for p in clusters["profiles"]]
    assert ordering == sorted(ordering)
    features = np.array([[member["discovery"][key] for key in model["feature_names"]] for member in clusters["members"]])
    standardized = (features - model["scaler"]["mean"]) / model["scaler"]["scale"]
    centers = np.array(model["centers"])
    labels = np.square(standardized[:, None, :] - centers[None, :, :]).sum(axis=2).argmin(axis=1) + 1
    assert labels.tolist() == [member["cluster"] for member in clusters["members"]]
    discovery = result["tables"]["returns"]
    values = discovery[(discovery.series_id == "s0") & discovery.month.isin(result["bundle"]["discovery_period"]["common_months"])].return_pct
    first = clusters["members"][0]["discovery"]
    assert first["volatility_pct"] == pytest.approx(values.std(ddof=0))
    assert first["large_change_fraction"] == pytest.approx(12 / 59)
    shuffled = result_for(monthly.sample(frac=1, random_state=11), selected.iloc[::-1])
    assert result["bundle"] == shuffled["bundle"]
    assert result["model"] == shuffled["model"]


def test_insufficient_training_is_excluded_without_replacing_identity():
    monthly, selected = sample()
    monthly.loc[(monthly.series_id == "s0") & (monthly.month < "2024-01"), "complete_month"] = False
    result = result_for(monthly, selected)
    excluded = next(row for row in result["bundle"]["coverage"] if row["series_id"] == "s0")
    assert excluded["discovery_n"] == 11
    assert not excluded["included"]
    assert excluded["reason"]
    assert excluded["specification"] == "统"
    assert "s0" not in {member["series_id"] for member in result["bundle"]["clusters"]["members"]}


def test_constant_series_have_null_correlations_and_insufficient_clustering():
    monthly, selected = sample()
    monthly.price_mean = 100.0
    result = result_for(monthly, selected)
    assert result["bundle"]["clusters"]["status"] == "insufficient"
    assert result["bundle"]["clusters"]["selected_k"] is None
    assert result["model"]["scaler"]["scale"] == [1.0, 1.0, 1.0]
    assert result["bundle"]["rules"] == []
    assert len(result["bundle"]["correlations"]) == 15
    assert all(row["discovery_r"] is None and row["later_r"] is None for row in result["bundle"]["correlations"])
    assert all(len(table.columns) for table in result["tables"].values())
    json.dumps(result["bundle"], allow_nan=False)
    json.dumps(result["model"], allow_nan=False)


def test_five_percent_boundary_preserves_raw_return_precision():
    monthly, selected = sample()
    monthly.loc[(monthly.series_id == "s0") & (monthly.month == "2020-01"), "price_mean"] = 20.0
    monthly.loc[(monthly.series_id == "s0") & (monthly.month == "2020-02"), "price_mean"] = 21.0
    monthly.loc[(monthly.series_id == "s0") & (monthly.month == "2020-03"), "price_mean"] = 19.95
    monthly.loc[(monthly.series_id == "s0") & (monthly.month == "2020-04"), "price_mean"] = 19.95 * 1.049999999
    result = result_for(monthly, selected)
    returns = result["tables"]["returns"].set_index(["series_id", "month"])
    assert returns.loc[("s0", "2020-02"), "direction"] == "up"
    assert returns.loc[("s0", "2020-03"), "direction"] == "down"
    assert returns.loc[("s0", "2020-04"), "direction"] == ""
    assert returns.loc[("s0", "2020-02"), "return_pct"] == 100 * (21 / 20 - 1)


def test_no_later_common_months_has_null_metrics_and_no_later_assignments():
    monthly, selected = sample(end="2025-01")
    result = result_for(monthly, selected)
    assert result["bundle"]["later_period"] == {"start": "2025-01", "end": None, "common_months": []}
    assert all(member["later_cluster"] is None and member["later"]["n"] == 0 for member in result["bundle"]["clusters"]["members"])
    assert all(rule["later"]["support"] is None for rule in result["bundle"]["rules"])
    assert result["bundle"]["clusters"]["stability_fraction"] is None


def test_stability_fraction_counts_members_remaining_in_the_original_cluster():
    monthly, selected = sample()
    clusters = result_for(monthly, selected)["bundle"]["clusters"]
    members = clusters["members"]
    expected = sum(member["cluster"] == member["later_cluster"] for member in members) / len(members)
    assert expected == 1
    assert clusters["stability_fraction"] == expected


def test_infrequent_singletons_cannot_enter_discovery_itemsets():
    monthly, selected = sample()
    monthly.loc[monthly.series_id == "s4", "price_mean"] = 100.0
    monthly.loc[(monthly.series_id == "s4") & (monthly.month >= "2024-12"), "price_mean"] = 110.0
    result = result_for(monthly, selected)
    itemsets = result["tables"]["itemsets"]
    assert "s4" not in set(itemsets.item_1_series_id) | set(itemsets.item_2_series_id)
    assert all(rule["antecedent"]["series_id"] != "s4" and rule["consequent"]["series_id"] != "s4"
               for rule in result["bundle"]["rules"])


def test_fewer_than_twelve_later_months_do_not_allocate_later_clusters():
    monthly, selected = sample(end="2025-12")
    clusters = result_for(monthly, selected)["bundle"]["clusters"]
    assert all(member["later"]["n"] == 11 and member["later_cluster"] is None for member in clusters["members"])
    assert clusters["stability_fraction"] is None


@pytest.mark.parametrize("problem", ["duplicate", "identity", "bad_price"])
def test_invalid_monthly_input_is_rejected(problem):
    monthly, selected = sample()
    if problem == "duplicate":
        monthly = pd.concat([monthly, monthly.iloc[:1]], ignore_index=True)
    elif problem == "identity":
        monthly.loc[0, "specification"] = "另一品规"
    else:
        monthly.loc[0, "price_mean"] = float("inf")
    with pytest.raises(ValueError):
        analyze_monthly(monthly, selected)
