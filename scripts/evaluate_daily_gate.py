"""Paired exploratory daily/class-weight controls for the sealed conditional LSTM."""

import argparse
from datetime import datetime
import json
from contextlib import closing
import sqlite3
from pathlib import Path
import shutil

import run_monthly_fusion as f
import numpy as np
import pandas as pd
from herb_price_pipeline.training import monthly_hurdle as mh


def run(source, parent, out):
    f.verify(source)
    meta = f.verify(parent)
    if meta["parent_hash"] != f.digest(source / "manifest.json"):
        raise ValueError("hurdle/fusion version mismatch")
    out.mkdir(parents=True, exist_ok=False)
    panel = pd.read_csv(source / "features.csv")
    rows, _, _ = f.design(panel, json.loads((source / "peers.json").read_text("utf8")))
    monthly = pd.read_csv(parent / "gate_features.csv")
    cols = json.loads((parent / "protocol.json").read_text("utf8"))["gate"]
    extra = ["steps", "quiet_days", "last_gap", "off_mean"]
    with closing(
        sqlite3.connect(
            (f.DATA / "live/market.sqlite3").as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        quotes = pd.read_sql(
            """SELECT s.series_code code,o.quote_date date,o.source_price price
          FROM price_observation o JOIN price_series s ON s.id=o.series_id
          WHERE s.enabled=1 AND o.quote_date < ? ORDER BY 1,2""",
            db,
            params=[str(pd.Period(panel.month.max(), "M") + 1) + "-01"],
        )
    raw = quotes[quotes.code.isin(rows.code)].copy()
    f.save(raw, out / "daily.csv")
    daily = mh.daily_features(raw)
    f.save(daily, out / "daily_features.csv")
    checks = pd.read_csv(source / "inputs/primary_months.csv")
    checks = checks[checks.code.isin(rows.code)].rename(columns={"month": "origin"})
    aligned = checks.merge(daily, on=["code", "origin"], how="outer", validate="1:1")
    if not np.allclose(aligned.price, aligned.month_price, rtol=0, atol=1e-7):
        raise ValueError("different daily/monthly snapshots")
    rows = rows.merge(monthly, on=["code", "origin"], validate="m:1", how="left").merge(
        daily, on=["code", "origin"], validate="m:1", how="left"
    )
    saved = pd.concat(
        [pd.read_csv(parent / name) for name in ["predictions.csv", "candidates.csv"]]
    )
    keys = ["code", "origin", "h", "target"]
    reference = saved.pivot(index=keys, columns="model", values="prediction")
    forecasts = []
    params = []
    for (origin, h), targets in reference.reset_index().groupby(["origin", "h"]):
        train, moved = mh.masks(rows, origin, h)
        t = targets.merge(rows, on=keys, how="left", validate="1:1")
        for name, features, balanced in [
            ("monthly", cols, False),
            ("balanced", cols, True),
            ("daily", cols + extra, False),
            ("both", cols + extra, True),
        ]:
            p, checkpoint = mh.classify(
                rows.loc[train, features].to_numpy(),
                moved[train].to_numpy(),
                t[features].to_numpy(),
                balanced=balanced,
            )
            if not np.allclose(p, mh.apply_gate(checkpoint, t[features].to_numpy())):
                raise ValueError("coefficient replay failed")
            price = mh.combine(t.base.to_numpy(), p, t.conditional.to_numpy())["hard"]
            if name == "monthly" and not np.allclose(price, t.hard, rtol=0, atol=1e-7):
                raise ValueError("changed original gate")
            params.append(
                dict(
                    origin=origin,
                    h=int(h),
                    name=name,
                    features=features,
                    **{k: v.tolist() for k, v in checkpoint.items()},
                )
            )
            forecasts.append(
                t[keys + ["group", "herb", "base", "actual"]].assign(
                    model=name, prediction=price, gate_score=p
                )
            )
    d = pd.concat(forecasts, ignore_index=True)
    back = d[d.actual.notna()].copy()
    back["period"] = np.where(back.target <= "2026-10", "replay", "november")
    back["changed"] = (back.actual - back.base).abs() > mh.EPS
    f.save(back, out / "predictions.csv")
    group = ["period", "group", "h", "model"]
    stats = []
    for key, g in back.groupby(group):
        stats.append(
            dict(
                zip(group, key),
                **f.mf.metrics(g),
                **mh.detection(g.changed.to_numpy(), g.gate_score.to_numpy()),
            )
        )
    f.save(pd.DataFrame(stats), out / "comparison.csv")
    f.write(params, out / "gates.json")
    now = datetime.now(f.BJ)
    future = d[(d.target > now.strftime("%Y-%m")) & (d.model != "monthly")].drop(
        columns="actual"
    )
    if not future.empty:
        f.save(future.assign(issued=now.isoformat()), out / "issued.csv")
    for path in [Path(__file__), Path(mh.__file__)]:
        shutil.copyfile(path, out / path.name)
    f.seal(
        out,
        dict(
            created=now.isoformat(),
            parent_hash=f.digest(parent / "manifest.json"),
            daily_match=len(aligned),
            exploratory=True,
        ),
    )
    f.verify(out)
    print(
        "Daily vs sealed monthly checks",
        len(aligned),
        "new prospective records",
        len(future),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "parent", "output"):
        p.add_argument("--" + arg, type=Path, required=True)
    args = p.parse_args()
    run(args.source, args.parent, args.output)
