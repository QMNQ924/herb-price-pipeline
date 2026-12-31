"""Publish the verified December study as a compact, read-only Web snapshot."""
import csv
from collections import defaultdict
from math import isclose
from pathlib import Path

from run_monthly_fusion import DATA, ROOT, digest, verify
from herb_price_pipeline.api.research_lab import Publication

FUSION = DATA / "monthly_fusion/20261226-v2"
HURDLE = DATA / "monthly_hurdle/20261226-v1"
DAILY = DATA / "monthly_hurdle/20261226-daily"
CONTEXT = DATA / "monthly_hurdle/20261226-context"
BASELINES = DATA / "monthly_validation/20261226-baselines"
VALIDATION = DATA / "monthly_validation/20261226-eval-v2"


def rows(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def subset(row, names):
    return {key: row[key] or None for key in names.split()}


def comparison():
    results = []
    samples = {}
    for folder, models in (
        (DAILY, "both monthly daily balanced"),
        (HURDLE, "soft conditional gate_only"),
        (BASELINES, "frozen_arima frozen_xgboost frozen_lstm_multivariate frozen_lstm_univariate "
                    "frozen_lstm_peer_ablation"),
        (FUSION, "full last_value local mean3 ridge seasonal no_index no_peers no_sources "
                 "frozen_arima frozen_xgboost frozen_lstm_multivariate frozen_lstm_univariate "
                 "frozen_lstm_peer_ablation"),
    ):
        for row in rows(folder / "comparison.csv"):
            if row["model"] not in models.split():
                continue
            key = (row["period"], row["group"], row["h"])
            counts = subset(row, "n up flat down")
            if samples.setdefault(key, counts) != counts:
                raise ValueError(f"Unequal comparison samples: {key}")
            record = subset(row, "period group h model n mape mae rmse da r2")
            if folder == DAILY:
                record.update(subset(row, "tp tn fp fn"))
            results.append(record)
    for mode, periods in [("rolling", {"matched": "matched"}),
                          ("fixed", {"replay": "fixed", "matched": "fixed_matched"})]:
        for row in rows(VALIDATION / mode / "comparison.csv"):
            if row["period"] in periods:
                record = subset(row, "group h model n mape mae rmse da r2")
                results.append(dict(record, period=periods[row["period"]]))
    if len({(r["group"], r["period"], r["h"], r["model"]) for r in results}) != len(results):
        raise ValueError("duplicate comparison")
    return results


def build():
    verify(FUSION)
    for folder, parent in [(HURDLE, FUSION), (DAILY, HURDLE), (CONTEXT, FUSION), (BASELINES, FUSION)]:
        if verify(folder)["parent_hash"] != digest(parent / "manifest.json"):
            raise ValueError(f"Different parent: {folder.name}")
    validation = verify(VALIDATION)
    for key, parent in [("baseline_hash", BASELINES), ("daily_hash", DAILY)]:
        if validation[key] != digest(parent / "manifest.json"):
            raise ValueError("Mismatched validation batch")
    inputs = FUSION / "inputs"
    catalog = {r["code"]: r for r in rows(inputs / "catalog.csv")}
    history = defaultdict(list)
    for row in rows(inputs / "primary_months.csv"):
        if row["price"]:
            history[row["code"]].append(subset(row, "month price"))
    issued = rows(DAILY / "issued.csv")
    (month,) = {r["origin"] for r in issued}
    (stamp,) = {r["issued"] for r in issued}
    series = {}
    for row in issued:
        code = row["code"]
        item = catalog[code]
        if code not in series:
            recent = sorted((p for p in history[code] if p["month"] <= month), key=lambda p: p["month"])[-12:]
            series[code] = dict(**subset(item, "code herb market origin unit_status"),
                                specification=item["spec"], group=row["group"], history=recent, forecasts=[])
        s = series[code]
        if (item["herb"] != row["herb"] or s["group"] != row["group"]
                or not isclose(float(s["history"][-1]["price"]), float(row["base"]))):
            raise ValueError(f"Mismatched forecast: {code}")
        s["forecasts"].append(dict(**subset(row, "target h model"), score=row["gate_score"],
                                   price=row["prediction"]))
    cover = rows(CONTEXT / "coverage.csv")

    def count(key):
        return sum(int(r[key]) > 0 for r in cover)

    payload = Publication(
        issued=stamp, month=month, series=list(series.values()),
        industry=rows(inputs / "industry_zyctd200.csv"),
        factors=[subset(r, "group delta_mae_pp min_delta max_delta train test base_mae_pp")
                 for r in rows(FUSION / "factor_importance.csv")],
        coverage=dict(total=len(cover), weather=count("weather"), policy=count("any_policy"), area=count("area")),
        context=[subset(r, "setting features mae_pp rmse_pp first_test_origin last_test_origin test_n")
                 for r in rows(CONTEXT / "comparison.csv")],
        comparison=comparison(),
    )
    if len(series) != 28 or any(len({(f.h, f.model) for f in s.forecasts}) != 6 for s in payload.series):
        raise ValueError("Incomplete publication")
    return payload


if __name__ == "__main__":
    output = ROOT / "config/research_lab.json"
    publication = build()
    temp = output.with_suffix(".json.tmp")
    temp.write_text(publication.model_dump_json(exclude_none=True) + "\n", encoding="utf8")
    temp.replace(output)
    print(len(publication.series), "series,", len(publication.comparison), "comparison rows,", output.stat().st_size, "bytes")
