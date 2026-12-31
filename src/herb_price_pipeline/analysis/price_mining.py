"""Reproducible calendar-month clustering and same-month association mining.

All fitting and eligibility decisions use the fixed discovery period. Later
observations only describe the frozen groups and rules on the same series.
"""

from itertools import combinations
import json

import numpy as np
import pandas as pd
from mlxtend.frequent_patterns import fpgrowth
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from threadpoolctl import threadpool_limits

from herb_price_pipeline.training.monthly_baseline import IDENTITY


IDENTITY_COLUMNS = [*IDENTITY, "api_series_id", "herb_id"]
FEATURES = ["mean_return_pct", "volatility_pct", "large_change_fraction"]
DISCOVERY_START = "2020-01"
DISCOVERY_END = "2024-12"
LATER_START = "2025-01"
MIN_DISCOVERY_RETURNS = 48
MIN_LATER_MONTHS = 12
SEED = 20261112
THRESHOLD = 5.0
# Ratio subtraction can lose a few ULPs at exactly five percent. This tolerance
# is in percentage points, is recorded in the protocol, and never rounds returns.
THRESHOLD_ATOL = float(8 * np.finfo(np.float64).eps * 100)
METRICS = ["n", "antecedent_n", "consequent_n", "joint_n", "support", "confidence", "lift"]
RETURN_COLUMNS = [*IDENTITY_COLUMNS, "month", "period", "previous_month", "price_mean",
                  "previous_price", "eligible", "reason", "return_pct", "direction"]
CANDIDATE_COLUMNS = ["k", "silhouette", "min_size", "status", "reason"]
ITEMSET_COLUMNS = ["size", "n", "count", "support", "item_1_series_id", "item_1_direction",
                   "item_2_series_id", "item_2_direction"]
CORRELATION_COLUMNS = ["left_series_id", "right_series_id", "discovery_r", "later_r",
                       "discovery_n", "later_n"]


def _direction(value):
    if value >= THRESHOLD or abs(value - THRESHOLD) <= THRESHOLD_ATOL:
        return "up"
    if value <= -THRESHOLD or abs(value + THRESHOLD) <= THRESHOLD_ATOL:
        return "down"
    return ""


def _inputs(monthly, selected):
    monthly, selected = monthly.copy(), selected.copy()
    for name, frame, columns in (
        ("selected", selected, IDENTITY_COLUMNS),
        ("monthly", monthly, [*IDENTITY, "month", "price_mean", "month_closed", "complete_month"]),
    ):
        missing = set(columns) - set(frame.columns)
        if missing:
            raise ValueError(f"{name} missing columns: {sorted(missing)}")
        for column in IDENTITY:
            frame[column] = frame[column].fillna("").astype(str)
        if (frame.series_id == "").any():
            raise ValueError(f"{name} has empty series_id")
    if selected.series_id.duplicated().any():
        raise ValueError("duplicate selected series_id")
    for column in ("api_series_id", "herb_id"):
        values = pd.to_numeric(selected[column], errors="raise")
        if (not np.isfinite(values).all() or (values <= 0).any()
                or (values != np.floor(values)).any() or values.duplicated().any()):
            raise ValueError(f"invalid or duplicate {column}")
        selected[column] = values.astype(int)
    selected = selected[IDENTITY_COLUMNS].sort_values("series_id").reset_index(drop=True)
    monthly = monthly[monthly.series_id.isin(selected.series_id)].copy()
    monthly["month"] = monthly.month.map(lambda value: str(pd.Period(value, freq="M")))
    if monthly.duplicated(["series_id", "month"]).any():
        raise ValueError("duplicate monthly series/month key")
    for column in ("month_closed", "complete_month"):
        if not monthly[column].map(lambda value: isinstance(value, (bool, np.bool_))).all():
            raise ValueError(f"{column} must contain booleans")
    monthly["price_mean"] = pd.to_numeric(monthly.price_mean, errors="raise")
    prices = monthly.price_mean.dropna()
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError("expected positive finite monthly prices")
    if (monthly.complete_month & (~monthly.month_closed | monthly.price_mean.isna())).any():
        raise ValueError("complete monthly prices must be closed and nonempty")
    identities = selected.set_index("series_id")
    for identifier, part in monthly.groupby("series_id", sort=True):
        for column in IDENTITY[1:]:
            if not (part[column] == identities.loc[identifier, column]).all():
                raise ValueError(f"monthly identity mismatch for {identifier}: {column}")
    return monthly, selected


def _returns(monthly, selected):
    rows = []
    last = max(DISCOVERY_START, monthly.month.max()) if len(monthly) else DISCOVERY_START
    calendar = pd.period_range(DISCOVERY_START, last, freq="M").astype(str)
    for identity in selected.to_dict("records"):
        part = monthly[monthly.series_id == identity["series_id"]].set_index("month").reindex(calendar)
        for month, current in part.iterrows():
            previous_month = str(pd.Period(month, freq="M") - 1)
            previous = part.loc[previous_month] if previous_month in part.index else None
            reason = ""
            if pd.isna(current.get("complete_month")) or not current.complete_month:
                reason = "current_month_incomplete"
            elif previous is None or pd.isna(previous.complete_month) or not previous.complete_month:
                reason = "previous_month_incomplete"
            value = None if reason else float(100 * (current.price_mean / previous.price_mean - 1))
            rows.append({**identity, "month": month,
                         "period": "discovery" if month <= DISCOVERY_END else "later",
                         "previous_month": previous_month, "price_mean": current.price_mean,
                         "previous_price": previous.price_mean if previous is not None else None,
                         "eligible": not reason, "reason": reason, "return_pct": value,
                         "direction": _direction(value) if value is not None else ""})
    return pd.DataFrame(rows, columns=RETURN_COLUMNS)


def _feature(values):
    values = np.asarray(values, dtype=float)
    if not len(values):
        return {"n": 0, **dict.fromkeys(FEATURES)}
    return {"n": int(len(values)), "mean_return_pct": float(values.mean()),
            "volatility_pct": float(values.std(ddof=0)),
            "large_change_fraction": float(np.mean([bool(_direction(value)) for value in values]))}


def _clusters(included, discovery, later):
    identities = included.to_dict("records")
    members = [{**identity, "cluster": None, "later_cluster": None,
                "discovery": _feature(discovery[identity["series_id"]].to_numpy()),
                "later": _feature(later[identity["series_id"]].to_numpy())}
               for identity in identities]
    have_features = bool(members) and len(discovery) > 0
    raw = np.array([[member["discovery"][key] for key in FEATURES] for member in members], dtype=float)
    mean = raw.mean(axis=0) if have_features else np.zeros(len(FEATURES))
    scale = raw.std(axis=0, ddof=0) if have_features else np.ones(len(FEATURES))
    scale[scale == 0] = 1.0
    standardized = (raw - mean) / scale if have_features else np.empty((0, len(FEATURES)))
    candidates, fitted = [], {}
    with threadpool_limits(limits=1):
        for k in (2, 3, 4, 5):
            row = dict(k=k, silhouette=None, min_size=0, status="invalid", reason="insufficient_samples")
            if len(standardized) > k and len(np.unique(standardized, axis=0)) >= k:
                fit = KMeans(n_clusters=k, n_init=20, random_state=SEED, algorithm="lloyd").fit(standardized)
                sizes = np.bincount(fit.labels_, minlength=k)
                row["min_size"] = int(sizes.min())
                if row["min_size"] >= 2:
                    row.update(silhouette=float(silhouette_score(standardized, fit.labels_)), status="valid", reason="")
                    fitted[k] = fit
                else:
                    row["reason"] = "cluster_too_small"
            elif have_features and len(standardized) > k:
                row["reason"] = "insufficient_distinct_features"
            candidates.append(row)
    valid = [candidate for candidate in candidates if candidate["status"] == "valid"]
    result = dict(status="insufficient", selected_k=None, silhouette=None, stability_fraction=None,
                  candidates=candidates, profiles=[], members=members)
    model = dict(feature_names=list(FEATURES), selected_k=None, random_state=SEED, n_init=20,
                 algorithm="lloyd", fit_n=len(standardized), scaler={"mean": mean.tolist(), "scale": scale.tolist()},
                 centers=[])
    center_rows = []
    if valid:
        best = min(valid, key=lambda candidate: (-candidate["silhouette"], candidate["k"]))
        fit = fitted[best["k"]]
        raw_centers = fit.cluster_centers_ * scale + mean
        order = sorted(range(best["k"]), key=lambda label: (raw_centers[label, 1], raw_centers[label, 0], raw_centers[label, 2]))
        remap = {old: new + 1 for new, old in enumerate(order)}
        centers = fit.cluster_centers_[order]
        for member, label in zip(members, fit.labels_):
            member["cluster"] = remap[int(label)]
            if len(later) >= MIN_LATER_MONTHS:
                features = np.array([member["later"][key] for key in FEATURES])
                distances = np.square((features - mean) / scale - centers).sum(axis=1)
                member["later_cluster"] = int(np.argmin(distances)) + 1
        for label, old in enumerate(order, start=1):
            feature_map = dict(zip(FEATURES, map(float, raw_centers[old])))
            result["profiles"].append(dict(cluster=label, size=sum(member["cluster"] == label for member in members), **feature_map))
            center_rows.append(dict(cluster=label, **feature_map,
                                    **{f"standardized_{key}": float(value) for key, value in zip(FEATURES, centers[label - 1])}))
        result.update(status="ready", selected_k=best["k"], silhouette=best["silhouette"])
        if len(later) >= MIN_LATER_MONTHS:
            result["stability_fraction"] = float(np.mean([member["cluster"] == member["later_cluster"] for member in members]))
        model.update(selected_k=best["k"], centers=centers.tolist())
    feature_rows = [{**{key: member[key] for key in IDENTITY_COLUMNS}, "period": period,
                     **member[period], "cluster": member["cluster" if period == "discovery" else "later_cluster"]}
                    for member in members for period in ("discovery", "later")]
    return (result, model,
            pd.DataFrame(feature_rows, columns=[*IDENTITY_COLUMNS, "period", "n", *FEATURES, "cluster"]),
            pd.DataFrame(center_rows, columns=["cluster", *FEATURES, *[f"standardized_{key}" for key in FEATURES]]))


def _transactions(matrix):
    encoded = {}
    for identifier in matrix.columns:
        directions = matrix[identifier].map(_direction)
        for direction in ("down", "up"):
            key = json.dumps([identifier, direction], ensure_ascii=False, separators=(",", ":"))
            encoded[key] = directions == direction
    return pd.DataFrame(encoded, index=matrix.index, dtype=bool)


def _rule_metrics(transactions, antecedent, consequent):
    n = len(transactions)
    antecedent_n = int(transactions[antecedent].sum())
    consequent_n = int(transactions[consequent].sum())
    joint_n = int((transactions[antecedent] & transactions[consequent]).sum())
    confidence = joint_n / antecedent_n if antecedent_n else None
    return dict(n=n, antecedent_n=antecedent_n, consequent_n=consequent_n, joint_n=joint_n,
                support=joint_n / n if n else None, confidence=confidence,
                lift=confidence / (consequent_n / n) if n and consequent_n and confidence is not None else None)


def _meets_thresholds(metrics):
    return all(metrics[key] is not None and metrics[key] >= limit
               for key, limit in (("support", .1), ("confidence", .6), ("lift", 1.2)))


def _associations(included, discovery, later):
    transactions, later_transactions = _transactions(discovery), _transactions(later)
    names = included.set_index("series_id").herb.to_dict()
    itemsets, rules = [], []
    if len(transactions) and len(transactions.columns):
        frequent = fpgrowth(transactions, min_support=.1, use_colnames=True, max_len=2)
        for itemset in sorted(frequent.itemsets, key=lambda items: (len(items), sorted(items))):
            items = sorted(itemset)
            decoded = [json.loads(item) for item in items]
            if len(decoded) == 2 and decoded[0][0] == decoded[1][0]:
                continue
            count = int(transactions[items].all(axis=1).sum())
            itemsets.append(dict(size=len(items), n=len(transactions), count=count, support=count / len(transactions),
                                 item_1_series_id=decoded[0][0], item_1_direction=decoded[0][1],
                                 item_2_series_id=decoded[1][0] if len(items) == 2 else "",
                                 item_2_direction=decoded[1][1] if len(items) == 2 else ""))
            if len(items) != 2:
                continue
            for antecedent, consequent in (items, items[::-1]):
                metrics = _rule_metrics(transactions, antecedent, consequent)
                if not _meets_thresholds(metrics):
                    continue
                later_metrics = _rule_metrics(later_transactions, antecedent, consequent)
                a_id, a_direction = json.loads(antecedent)
                c_id, c_direction = json.loads(consequent)
                rules.append(dict(antecedent=dict(series_id=a_id, herb=names[a_id], direction=a_direction),
                                  consequent=dict(series_id=c_id, herb=names[c_id], direction=c_direction),
                                  discovery=metrics, later=later_metrics,
                                  later_meets_thresholds=_meets_thresholds(later_metrics)))
    rules.sort(key=lambda rule: (-rule["discovery"]["lift"], -rule["discovery"]["confidence"],
                                -rule["discovery"]["support"], rule["antecedent"]["series_id"],
                                rule["antecedent"]["direction"], rule["consequent"]["series_id"],
                                rule["consequent"]["direction"]))
    rule_columns = [f"{side}_{key}" for side in ("antecedent", "consequent") for key in ("series_id", "herb", "direction")]
    rule_columns += [f"{period}_{key}" for period in ("discovery", "later") for key in METRICS]
    rule_columns += ["later_meets_thresholds"]
    rule_rows = [{**{f"{side}_{key}": value for side in ("antecedent", "consequent") for key, value in rule[side].items()},
                  **{f"{period}_{key}": value for period in ("discovery", "later") for key, value in rule[period].items()},
                  "later_meets_thresholds": rule["later_meets_thresholds"]} for rule in rules]
    return rules, pd.DataFrame(itemsets, columns=ITEMSET_COLUMNS), pd.DataFrame(rule_rows, columns=rule_columns)


def _correlations(discovery, later):
    rows = []
    for left, right in combinations(discovery.columns, 2):
        row = dict(left_series_id=left, right_series_id=right)
        for period, matrix in (("discovery", discovery), ("later", later)):
            x, y = matrix[left].to_numpy(dtype=float), matrix[right].to_numpy(dtype=float)
            coefficient = None
            if len(x) >= 2 and np.ptp(x) > 0 and np.ptp(y) > 0:
                coefficient = float(np.corrcoef(x, y)[0, 1])
            row.update({f"{period}_r": coefficient, f"{period}_n": len(x)})
        rows.append(row)
    return rows


def analyze_monthly(monthly, selected):
    """Return stable-schema tables, a JSON-native bundle, and frozen parameters.

    ``monthly`` uses ``aggregate_monthly`` columns; ``selected`` contains the
    frozen public main-series mapping. No model or threshold is fit on later data.
    """
    monthly, selected = _inputs(monthly, selected)
    returns = _returns(monthly, selected)
    coverage = []
    for identity in selected.to_dict("records"):
        valid = returns[(returns.series_id == identity["series_id"]) & returns.eligible]
        discovery_n = int((valid.period == "discovery").sum())
        included = discovery_n >= MIN_DISCOVERY_RETURNS
        coverage.append({**identity, "discovery_n": discovery_n, "later_n": int((valid.period == "later").sum()),
                         "included": included, "reason": "" if included else "insufficient_discovery_returns"})
    included_ids = [row["series_id"] for row in coverage if row["included"]]
    included = selected[selected.series_id.isin(included_ids)]
    common, matrices = {}, {}
    for period in ("discovery", "later"):
        valid = returns[(returns.period == period) & returns.eligible & returns.series_id.isin(included_ids)]
        matrix = valid.pivot(index="month", columns="series_id", values="return_pct").reindex(columns=included_ids)
        matrix = matrix.dropna().sort_index() if included_ids else matrix.iloc[:0]
        common[period] = list(matrix.index)
        matrices[period] = matrix
    clusters, model, features, centers = _clusters(included, matrices["discovery"], matrices["later"])
    rules, itemsets, rule_table = _associations(included, matrices["discovery"], matrices["later"])
    correlations = _correlations(matrices["discovery"], matrices["later"])
    closed_later = monthly.loc[monthly.month_closed & (monthly.month >= LATER_START), "month"]
    later_end = str(closed_later.max()) if len(closed_later) else None
    method = dict(returns="100 * (price_mean / previous_price_mean - 1)", features=list(FEATURES),
                  discovery_min_returns=MIN_DISCOVERY_RETURNS, later_min_common_months=MIN_LATER_MONTHS,
                  kmeans=dict(k_candidates=[2, 3, 4, 5], random_state=SEED, n_init=20,
                              algorithm="lloyd", min_cluster_size=2),
                  association=dict(algorithm="FP-Growth", min_support=.1, min_confidence=.6, min_lift=1.2,
                                   max_len=2, change_threshold_pct=THRESHOLD, threshold_atol_pct=THRESHOLD_ATOL),
                  correlation="Pearson")
    bundle = dict(schema_version="price-mining-v1",
                  discovery_period=dict(start=DISCOVERY_START, end=DISCOVERY_END, common_months=common["discovery"]),
                  later_period=dict(start=LATER_START, end=later_end, common_months=common["later"]),
                  method=method, coverage=coverage, clusters=clusters, rules=rules, correlations=correlations,
                  notices=["当前修订快照的探索性描述，缺乏历史 known_from 保障。",
                           "后续年份此前已查看，后续区间不是未接触测试集。",
                           "关联规则和相关系数描述同月共现，不证明因果或领先预测能力。",
                           "分组保持比例表示跨时期描述稳定性，不是预测准确率；变化比例为 1 减保持比例。",
                           "空交易月份保留在支持度分母中；无有效分母的指标为 null。"])
    common_rows = [dict(period=period, month=month) for period in ("discovery", "later") for month in common[period]]
    tables = dict(selected=selected, coverage=pd.DataFrame(coverage, columns=[*IDENTITY_COLUMNS, "discovery_n", "later_n", "included", "reason"]),
                  returns=returns, common_months=pd.DataFrame(common_rows, columns=["period", "month"]),
                  features=features, candidates=pd.DataFrame(clusters["candidates"], columns=CANDIDATE_COLUMNS),
                  cluster_centers=centers, itemsets=itemsets, rules=rule_table,
                  correlations=pd.DataFrame(correlations, columns=CORRELATION_COLUMNS))
    return dict(tables=tables, bundle=bundle, model=model)
