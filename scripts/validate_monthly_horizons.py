"""Locked historical holdout, paired horizons and prospective scoring of the sealed study."""
import argparse
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import shutil
import sqlite3

import extend_monthly_baselines as b
import numpy as np
import pandas as pd
from herb_price_pipeline.training import monthly_validation as v, monthly_hurdle as mh

f, mf, ml, mm = b.f, b.f.mf, b.ml, b.mm
HURDLE = f.DATA / "monthly_hurdle/20261226-v1"
DAILY = f.DATA / "monthly_hurdle/20261226-daily"
FIELDS = v.KEY + ["group", "herb", "base", "actual", "model", "prediction"]
CLASSICS = ["frozen_" + m for m in b.MODELS]
CONTROLS = ["last_value", "full", "local", "no_peers", "no_index", "no_sources"]


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def inputs(batch):
    f.verify(b.SOURCE)
    for child, parent in [(batch, b.SOURCE), (DAILY, HURDLE), (HURDLE, b.SOURCE)]:
        if f.verify(child)["parent_hash"] != f.digest(parent / "manifest.json"):
            raise ValueError("mismatched snapshot")


def combined(batch, future=False):
    name = "issued.csv" if future else "predictions.csv"
    fusion = pd.read_csv(b.SOURCE / name)
    gates = pd.read_csv(DAILY / name)
    extension = pd.read_csv(batch / name)
    frame = pd.concat([fusion[fusion.model.isin(CONTROLS + CLASSICS)],
                       gates[gates.model == "both"], extension], ignore_index=True)
    v.validate(frame, future=future)
    for group, g in frame.groupby("group"):
        required = CONTROLS + ["both"] + (CLASSICS if group == "core" else [])
        if set(g.model) != set(required):
            raise ValueError("incomplete baseline set")
        ref = g[g.model == "both"]
        if len(ref) != (8 if group == "core" else 20) * (2 if future else 27):
            raise ValueError("unexpected number of samples")
    return frame


def static_classics(batch, output, audit):
    """Fix fitted coefficients and normalization at Dec 2025. ARIMA updates state only."""
    import torch
    from xgboost import XGBRegressor
    from statsmodels.tsa.arima.model import ARIMA

    params = read_json(batch / "selected_parameters.json")
    hist, samples, peers = b.load_calendar()
    train = samples[samples.eligible & (samples.target_month <= v.CUTOFF)]
    test = samples[samples.eligible & (samples.split == "test")]
    result = []
    for (code, h), block in test.groupby(["series_id", "horizon_months"]):
        h = int(h)
        block = block.sort_values("origin_month")
        past = train[(train.series_id == code) & (train.horizon_months == h)]
        if past.target_month.max() > v.CUTOFF or block.origin_month.min() <= v.CUTOFF:
            raise ValueError("invalid temporal split")
        series = hist[hist.series_id == code].set_index("month").sort_index()
        y = series.price_mean.where(series.complete_month).loc[:v.CUTOFF].to_numpy()
        order = tuple(params[f"arima_h{h}"]["parameters"]["order"])
        ar = ARIMA(y, order=order, trend="n" if order[1] else "c").fit(method_kwargs={"maxiter": 200})
        if not ar.mle_retvals["converged"]:
            raise ValueError("ARIMA fixed fit failed")
        xgb = XGBRegressor(objective="reg:squarederror", learning_rate=.05, random_state=20261110,
                           n_jobs=1, tree_method="hist", subsample=1., colsample_bytree=1.,
                           **params[f"xgboost_h{h}"]["parameters"])
        xgb.fit(past[mm.FEATURE_COLUMNS], past.actual)
        features = block[mm.FEATURE_COLUMNS]
        tree = xgb.predict(features)
        data = ml.prepare_lstm_data(hist, train, block.iloc[0], peers[code])
        if data["train_end_month"] > v.CUTOFF or data["train_n"] != len(past):
            raise ValueError("invalid fit boundary")
        fitted = ml.fit_predict(data, "lstm_univariate", params[f"lstm_univariate_h{h}"]["parameters"])
        checkpoint = fitted["checkpoint"]
        torch.save(checkpoint, output / f"{code}_h{h}.pt")
        audit.append(dict(code=code, h=h, model="classic", train_n=len(past),
                          train_end=past.target_month.max(), arima_end=v.CUTOFF))
        for i, r in enumerate(block.itertuples(index=False)):
            available = series.loc["2026-01":r.origin_month]
            state = ar.append(available.price_mean.where(available.complete_month).to_numpy(), refit=False)
            # Reuse the training scalers and weights. Only the input window and base change.
            x = np.log(features.iloc[i].to_numpy(float)[::-1])
            z = ((x - data["center"][0]) / data["scale"][0]).astype("float32")
            pred = ml.predict_checkpoint(dict(checkpoint, origin_price=r.origin_price,
                                              predict_x=z.reshape(1, 12, 1).tolist()))
            if i == 0 and abs(pred - fitted["prediction"]) > 1e-7:
                raise ValueError("frozen input mismatch")
            for model, price in [("arima", state.forecast(steps=h)[-1]), ("xgboost", tree[i]),
                                 ("lstm_univariate", pred)]:
                result.append(dict(code=code, herb=r.herb, group="core", origin=r.origin_month,
                                   target=r.target_month, h=h, base=r.origin_price, actual=r.actual,
                                   model="frozen_" + model, prediction=float(price)))
    return pd.DataFrame(result)


def static_shared(output, audit):
    import torch

    rows, x, _ = f.design(pd.read_csv(b.SOURCE / "features.csv"), read_json(b.SOURCE / "peers.json"))
    gate = read_json(HURDLE / "protocol.json")["gate"] + ["steps", "quiet_days", "last_gap", "off_mean"]
    joined = rows
    for path in [HURDLE / "gate_features.csv", DAILY / "daily_features.csv"]:
        joined = joined.merge(pd.read_csv(path), how="left", on=["code", "origin"], validate="m:1")
    pd.testing.assert_frame_equal(rows, joined[rows.columns])
    result = []
    for h in b.HORIZONS:
        train, moved = v.frozen_masks(rows, h)
        test = (rows.h == h) & (rows.origin >= "2026-01") & rows.actual.notna()
        target = rows.loc[test]
        base = target.base.to_numpy()
        prob, state = mh.classify(joined.loc[train, gate].to_numpy(), moved[train].to_numpy(),
                                  joined.loc[test, gate].to_numpy(), balanced=True)
        np.savez(output / f"gate_h{h}.npz", **state)
        result.append(target.assign(model="last_value", prediction=base))
        for name, mask in [("full", train), ("both", moved)]:
            past = rows[mask]
            if past.target.max() > v.CUTOFF or set(past.group) != {"core"}:
                raise ValueError("invalid fit boundary")
            audit.append(dict(code="core_pool", h=h, model=name, train_n=len(past),
                              train_end=past.target.max()))
            y = np.log(past.actual.to_numpy()/past.base.to_numpy())
            z = mf.standardize(np.concatenate([x[mask], x[test]]), len(y), [])
            runs = []
            for seed in f.SEEDS:
                ret, state = mf.lstm(z, y, seed)
                torch.save(state, output / f"{name}_h{h}_s{seed}.pt")
                runs.append(base * np.exp(ret))
            price = np.mean(runs, axis=0)
            if name == "both":
                price = mh.combine(base, prob, price)["hard"]
                result.append(target.assign(model=name, prediction=price, gate_score=prob))
            else:
                result.append(target.assign(model=name, prediction=price))
    return pd.concat(result, ignore_index=True)


def report(frame, out):
    matched = v.common_targets(frame[frame.target <= "2026-10"])
    if not matched.target.between("2026-04", "2026-10").all():
        raise ValueError("invalid horizon comparison")
    frames = []
    for period, subset in [("replay", frame[frame.target <= "2026-10"]), ("matched", matched),
                           ("november", frame[frame.target == "2026-11"])]:
        frames.append(v.summarize(subset).assign(period=period))
    scores = pd.concat(frames, ignore_index=True)
    f.save(scores, out / "comparison.csv")
    f.save(v.summarize(frame, ["target"]), out / "by_target.csv")
    f.save(v.summarize(matched, ["herb"]), out / "matched_by_herb.csv")
    moved = (matched.actual - matched.base).abs() > 1e-8
    f.save(v.summarize(matched.assign(changed=moved), ["changed"]), out / "matched_by_change.csv")


def run(batch, out):
    inputs(batch)
    out.mkdir(parents=True, exist_ok=False)
    weights = out / "weights"
    weights.mkdir()
    audit = []
    rolling = combined(batch)
    f.save(rolling, out / "rolling.csv")
    fixed = pd.concat([static_shared(weights, audit), static_classics(batch, weights, audit)], ignore_index=True)
    v.validate(fixed)
    for (group, h, model), g in fixed.groupby(["group", "h", "model"]):
        ref = rolling[(rolling.group == group) & (rolling.h == h) & (rolling.model == model)]
        mf.check_reference(g, ref)
    f.save(fixed, out / "fixed.csv")
    f.save(pd.DataFrame(audit), out / "training_cutoffs.csv")
    for name, frame in [("rolling", rolling), ("fixed", fixed)]:
        folder = out / name
        folder.mkdir()
        report(frame, folder)
    future = combined(batch, future=True)
    f.save(future, out / "issued.csv")
    for path in [__file__, v.__file__, mh.__file__, b.__file__]:
        shutil.copyfile(path, out / Path(path).name)
    shutil.copyfile(b.SOURCE / "inputs/catalog.csv", out / "catalog.csv")
    f.seal(out, dict(created=datetime.now(f.BJ).isoformat(), cutoff=v.CUTOFF, previously_seen=True,
                     baseline_hash=f.digest(batch / "manifest.json"),
                     daily_hash=f.digest(DAILY / "manifest.json")))
    f.verify(out)
    print("rolling", len(rolling), "fixed", len(fixed), "future", len(future))


def score(source, out):
    from herb_price_pipeline.api.quality import CATALOG

    meta = f.verify(source)
    issued = pd.read_csv(source / "issued.csv")
    now = datetime.now(f.BJ)
    with closing(sqlite3.connect((f.DATA / "live/market.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        catalog = pd.read_sql(CATALOG, db)
        sealed = pd.read_csv(source / "catalog.csv").rename(columns={"spec": "specification"})
        keys = ["code", "herb", "market", "origin", "specification", "unit_status"]
        live = catalog[catalog.source == "zyctd"].merge(sealed[keys], on=keys, validate="1:1")
        complete = f.primary(db, now.strftime("%Y-%m"))
        complete = complete[complete.code.isin(live.code)]
    follow = v.follow_up(issued, complete, now.date())
    follow.loc[~follow.code.isin(live.code) & (follow.status == "missing"), "status"] = "identity_mismatch"
    out.mkdir(exist_ok=False, parents=True)
    f.save(follow, out / "follow_up.csv")
    ready = follow[follow.status == "scored"]
    if not ready.empty:
        f.save(v.summarize(ready, ["target"]), out / "scores.csv")
    f.seal(out, dict(as_of=now.isoformat(), issued_hash=meta["sha256"]["issued.csv"],
                     status=follow.status.value_counts().to_dict()))
    print(follow.status.value_counts())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--baselines", type=Path)
    mode.add_argument("--score", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.score:
        score(args.score, args.output)
    else:
        run(args.baselines, args.output)
