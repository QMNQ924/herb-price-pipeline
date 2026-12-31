"""Separate explanatory analysis. External signals never enter the price classifiers."""

import argparse
from datetime import date, datetime
from dataclasses import asdict
import json
from pathlib import Path
import shutil
from urllib.parse import parse_qs, urlsplit

import run_monthly_fusion as f
import pandas as pd
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from herb_price_pipeline.training import monthly_hurdle as mh
from herb_price_pipeline.external.weather_parser import parse_daily_weather


def climate(source, weather, out):
    areas = json.loads((source / "inputs/production_areas.json").read_text("utf8"))[
        "mappings"
    ]
    coords = {a["area_id"]: a for m in areas for a in m["areas"]}
    ids = set(pd.read_csv(source / "features.csv").area.dropna())
    history = pd.read_csv(source / "inputs/daily_weather.csv")
    history = history[history.area_id.isin(ids)].copy()
    daily = []
    for area in sorted(ids):
        meta = json.loads((weather / (area + ".meta")).read_text("utf8"))
        path = weather / (area + ".json")
        query = parse_qs(urlsplit(meta["url"]).query)
        if f.digest(path) != meta["sha256"] or any(
            query[k] != [f"{coords[area][k]:.5f}"] for k in ("latitude", "longitude")
        ):
            raise ValueError(area)
        vals = parse_daily_weather(
            json.loads(path.read_bytes()), area, date(2026, 11, 1), date(2026, 11, 30)
        )
        if len(vals) != 30:
            raise ValueError("incomplete refresh")
        daily.extend([asdict(v) for v in vals])
    fresh = pd.DataFrame(daily)
    fresh["weather_date"] = fresh.weather_date.astype(str)
    keys = ["area_id", "weather_date"]
    overlap = history.merge(fresh, on=keys, suffixes=("_old", "_new"))
    f.save(overlap, out / "weather_revisions.csv")
    f.save(fresh, out / "november_weather.csv")
    merged = pd.concat(
        [history[history.weather_date < "2026-11-01"], fresh], ignore_index=True
    )
    months = mh.weather_months(merged)
    if len(months[months.month == pd.Period("2026-11")]) != len(ids):
        raise ValueError("invalid month")
    f.save(months, out / "weather_months.csv")
    return (
        months.rename(columns={"area_id": "area"})
        .assign(month=months.month.astype(str))
        .drop(columns="days")
    )


def analyze(panel, out):
    new_weather = [
        "max_rain",
        "frost_days",
        "hot_days",
        "wet_days",
        "humidity",
        "wind",
        "daily_range",
    ]
    signals = [f"{k}_{w}m" for k in mh.SCOPES for w in [3, 12]]
    base = f.LOCAL + f.INDUSTRY + f.SOURCES + ["temp", "rain", "direct", "context"]
    groups = {"policy": signals, "area": mh.AREA_KINDS, "weather": new_weather}
    all_cols = base + sum(groups.values(), [])
    sub = panel.dropna(subset=f.LOCAL + ["next_return"])
    train = sub[sub.month < "2025-01"]
    test = sub[sub.month >= "2025-01"]
    # Train-only medians. Do not fit unsupported indicators or absent metric types.
    x = sub[all_cols].copy()
    medians = x.loc[train.index].median()
    x = pd.concat([x.fillna(medians), x.isna().astype(float).add_suffix("_na")], axis=1)
    x = x.loc[:, x.loc[train.index].nunique() > 1]
    f.save(
        pd.DataFrame(
            {
                "column": all_cols,
                "training_coverage": [train[c].count() for c in all_cols],
                "training_levels": [train[c].nunique() for c in all_cols],
                "test_coverage": [test[c].count() for c in all_cols],
                "retained_value": [c in x for c in all_cols],
                "retained_missing": [c + "_na" in x for c in all_cols],
            }
        ),
        out / "feature_support.csv",
    )
    summary = []
    details = test[["herb", "month", "next_return"]].copy()
    masks = {
        "legacy": sum(groups.values(), []),
        "expanded": [],
        **{"minus_" + k: v for k, v in groups.items()},
    }
    for label, blocked in masks.items():
        cols = [c for c in x if c.removesuffix("_na") not in blocked]
        values = []
        for seed in (17, 47, 91):
            model = RandomForestRegressor(
                n_estimators=160,
                min_samples_leaf=10,
                max_features=0.7,
                n_jobs=1,
                random_state=seed,
            )
            model.fit(x.loc[train.index, cols], train.next_return)
            values.append(model.predict(x.loc[test.index, cols]))
        details[label] = np.mean(values, axis=0)
        error = 100 * np.abs(details[label] - details.next_return)
        summary.append(
            dict(
                setting=label,
                train_n=len(train),
                test_n=len(test),
                features=len(cols),
                mae_pp=error.mean(),
                rmse_pp=np.sqrt(np.mean(error**2)),
                first_test_origin=test.month.min(),
                last_test_origin=test.month.max(),
            )
        )
    f.save(details, out / "predictions.csv")
    f.save(pd.DataFrame(summary), out / "comparison.csv")


def main(source, weather, out):
    f.verify(source)
    out.mkdir(exist_ok=False, parents=True)
    config = out / "inputs"
    config.mkdir()
    for name in (
        "monthly_context_documents",
        "monthly_policy_signals",
        "monthly_area_signals",
    ):
        shutil.copyfile(f.ROOT / f"config/external/{name}.csv", config / f"{name}.csv")
    shutil.copyfile(
        f.DATA / "external/evidence/20261104/production_statistics.csv",
        config / "areas.csv",
    )
    shutil.copytree(weather, config / "weather")
    docs = pd.read_csv(config / "monthly_context_documents.csv")

    def linked(name):
        q = pd.read_csv(config / f"monthly_{name}_signals.csv").merge(
            docs, on="doc", how="left", validate="m:1"
        )
        if q.known.isna().any() or (q.known < q.published).any():
            raise ValueError("unknown source")
        return q

    events = linked("policy")
    new = linked("area")
    legacy = (
        pd.read_csv(config / "areas.csv")
        .query("metric=='planted_area' and unit=='mu'")
        .copy()
    )
    codes = json.loads((source / "inputs/production_areas.json").read_text("utf8"))[
        "mappings"
    ]
    mapping = {a["region_code"]: a["area_id"] for e in codes for a in e["areas"]}
    legacy["area"] = legacy.region_code.map(mapping)
    legacy["kind"] = legacy.feature_scope.map(
        {"origin_level": "province_mu", "representative_county_context": "county_mu"}
    )
    legacy = legacy.rename(
        columns={
            "known_from": "known",
            "published_at": "published",
            "source_url": "url",
        }
    )
    areas = pd.concat([legacy, new], ignore_index=True)
    f.save(areas, out / "area_sources.csv")
    f.save(events, out / "policy_sources.csv")
    cat = pd.read_csv(source / "inputs/catalog.csv").set_index("code")
    panel = pd.read_csv(source / "features.csv").drop(columns=["temp", "rain"])
    panel = panel.merge(
        climate(source, config / "weather", out),
        on=["area", "month"],
        how="left",
        validate="m:1",
    )
    parts = []
    for code, part in panel.groupby("code"):
        herb, origin = cat.loc[code, ["herb", "origin"]]
        area = part.area.iloc[0]
        months = pd.PeriodIndex(part.month, freq="M")
        e = mh.events_at(events, herb, origin, area, months)
        a = mh.area_at(areas, herb, origin, area, months)
        parts.append(
            pd.concat(
                [
                    part.reset_index(drop=True),
                    e.reset_index(drop=True),
                    a.reset_index(drop=True),
                ],
                axis=1,
            )
        )
    panel = pd.concat(parts, ignore_index=True)
    f.save(panel, out / "context.csv")
    metrics = pd.DataFrame(
        dict(
            herb=panel.herb,
            weather=panel.temp.notna(),
            old_policy=(panel.direct + panel.context) > 0,
            new_policy=panel.filter(regex="_12m$").sum(axis=1) > 0,
            area=panel[mh.AREA_KINDS].notna().any(axis=1),
        )
    )
    metrics["any_policy"] = metrics.old_policy | metrics.new_policy
    coverage = metrics.groupby("herb").sum().reset_index()
    f.save(coverage, out / "coverage.csv")
    print((coverage.set_index("herb") > 0).sum(), flush=True)
    analyze(panel, out)
    for script in (Path(__file__), Path(mh.__file__)):
        shutil.copyfile(script, out / script.name)
    f.seal(
        out,
        dict(
            created=datetime.now(f.BJ).isoformat(),
            parent_hash=f.digest(source / "manifest.json"),
        ),
    )
    f.verify(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "weather", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    main(args.source, args.weather, args.out)
