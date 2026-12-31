"""Extend classic rolling forecasts using the verified 8-series calendar and 2025 grid."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil

import run_monthly_fusion as f
import numpy as np
import pandas as pd
import run_monthly_comparison as classic
import run_monthly_lstm as neural
from herb_price_pipeline.training import monthly_baseline as mb, monthly_models as mm, monthly_lstm as ml

SOURCE = f.DATA / "monthly_fusion/20261226-v2"
OLD = f.OLD
GRID = {**classic.CANDIDATES, **{name: neural.CANDIDATES for name in neural.MODELS}}
MODELS = [*GRID, neural.ABLATION]
HORIZONS = (1, 2, 3)


def load_calendar():
    f.verify(SOURCE)
    manifest = json.loads((OLD / "manifest.json").read_text("utf8"))
    for name in ["selected_parameters.json", "inputs/comparison/selected_parameters.json",
                 "inputs/comparison/inputs/manifest.json", "predictions.csv"]:
        if f.digest(OLD / name) != manifest["artifacts_sha256"][name]:
            raise ValueError("classic input changed: " + name)
    if f.digest(OLD / "predictions.csv") != f.digest(SOURCE / "inputs/predictions.csv"):
        raise ValueError("different reference")
    monthly, _, selected, _ = classic.load_inputs(OLD / "inputs/comparison/inputs")
    selected = selected[mb.IDENTITY]
    history = monthly.loc[monthly.series_id.isin(selected.series_id),
                          mb.IDENTITY + ["month", "split", "price_mean", "complete_month"]].copy()
    fresh = pd.read_csv(SOURCE / "inputs/primary_months.csv")
    fresh = fresh[fresh.code.isin(selected.series_id)].rename(columns={"code": "series_id"})
    history = history.merge(fresh, on=["series_id", "month"], how="outer", validate="1:1")
    past = history.month < "2026-11"
    if (history.series_id.nunique() != 8 or history.month.max() != "2026-11"
            or history.loc[~past, "price"].isna().any()
            or not np.allclose(history.price_mean.where(history.complete_month)[past],
                               history.price[past], equal_nan=True, atol=1e-7, rtol=0)):
        raise ValueError("calendar mismatch")
    history.loc[~past, "price_mean"] = history.price[~past]
    history.loc[~past, "complete_month"] = True
    history = history.drop(columns=["price", "days"])
    samples = mm.prepare_samples(history, mb.build_pairs(history, horizons=HORIZONS),
                                 selected, horizons=HORIZONS)
    ranks = ml.select_peers(history, selected)
    peers = ranks[ranks.selected].sort_values("rank").groupby("target_series_id").peer_series_id.agg(list)
    return history, samples, peers


def prepare_inputs(history, samples, peers, subset):
    return ml.prepare_lstm_batch(history, samples, subset, peers)


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    history, samples, peers = load_calendar()
    val = samples[samples.eligible & (samples.split == "validation") & (samples.horizon_months == 2)]
    test = samples[samples.eligible & (samples.split == "test") &
                   ((samples.horizon_months == 2) | (samples.target_month == "2026-11"))]
    # Inference rows have complete trailing inputs but intentionally no future label.
    future = samples[(samples.origin_month == "2026-11") & samples.horizon_months.isin([2, 3])].copy()
    if (len(val), len(test), len(future)) != (80, 88, 16) or not future.actual.isna().all():
        raise ValueError("unexpected sample calendar")
    future["eligible"] = True
    future["exclusion_reason"] = ""
    f.save(history, out / "calendar.csv")
    f.save(samples, out / "sample_audit.csv")
    f.write(dict(validation="2025", criterion="macro_mape_pct", grid=GRID,
                 replay="2026-01 origins through 2026-10 targets", separate="2026-11",
                 retrospective=True, issue_horizons=[2, 3]), out / "protocol.json")
    ordinary, networks = [], []
    data = prepare_inputs(history, samples, peers, val)

    def predict(rows, model, candidate, params):
        if model in classic.CANDIDATES:
            return classic.predict_batch(history, samples, rows, model, candidate, params, ordinary)
        return neural.predict_batch(data, rows, model, candidate, params, out, networks)

    scores, candidates = [], []
    for model, grid in GRID.items():
        for candidate, params in grid.items():
            pred = predict(val, model, candidate, params)
            score = dict(model=model, horizon_months=2, candidate_id=candidate,
                         complete=len(pred) == len(val), n=len(pred), macro_mape_pct=np.nan)
            if score["complete"]:
                score.update(mm.evaluate_predictions(pred)[0].iloc[0].to_dict())
            scores.append(score)
            candidates.append(pred)
            print(candidate, model, len(pred), score["macro_mape_pct"], flush=True)
    f.save(pd.DataFrame(scores), out / "candidate_scores.csv")
    f.save(pd.concat(candidates), out / "validation_predictions.csv")
    winners = classic.select_candidates(pd.DataFrame(scores))
    params = {}
    for path in [OLD / "selected_parameters.json", OLD / "inputs/comparison/selected_parameters.json"]:
        params.update(json.loads(path.read_text("utf8")))
    for (model, h), candidate in winners.items():
        params[f"{model}_h{h}"] = dict(candidate_id=candidate, parameters=GRID[model][candidate])
    params[neural.ABLATION+"_h2"] = params["lstm_multivariate_h2"]
    f.write(params, out / "selected_parameters.json")
    batch = pd.concat([test, future])
    data = prepare_inputs(history, samples, peers, batch)
    result = []
    for h, rows in batch.groupby("horizon_months"):
        for model in MODELS:
            setting = params[f"{model}_h{h}"]
            pred = predict(rows, model, setting["candidate_id"], setting["parameters"])
            if len(pred) != len(rows):
                f.save(pd.DataFrame(ordinary), out / "model_diagnostics.csv")
                raise ValueError(f"incomplete {model} h{h}")
            result.append(pred)
            print(h, model, len(pred), flush=True)
    f.save(pd.DataFrame(ordinary), out / "model_diagnostics.csv")
    for r in ordinary + networks:
        if r["status"] == "ok" and r["train_end_month"] > r["origin_month"]:
            raise ValueError("training leakage")
    table = f.mf.reference_rows(pd.concat(result))
    table = table.assign(group="core", model="frozen_" + table.model)
    actual = table[table.actual.notna()].copy()
    actual["period"] = np.where(actual.target == "2026-11", "november", "replay")
    reference = pd.read_csv(SOURCE / "predictions.csv").query("group=='core' and model=='full'")
    ref = reference[(reference.h == 2) | (reference.period == "november")]
    for _, g in actual.groupby("model"):
        f.mf.check_reference(g, ref)
    f.save(actual, out / "predictions.csv")
    keys = ["period", "group", "h", "model"]
    f.save(pd.DataFrame([dict(zip(keys, key), **f.mf.metrics(g)) for key, g in actual.groupby(keys)]),
           out / "comparison.csv")
    issued = table[table.actual.isna()].drop(columns="actual")
    now = datetime.now(f.BJ)
    issued = issued[issued.target > now.strftime("%Y-%m")]
    if not issued.empty:
        f.save(issued.assign(issued=now.isoformat()), out / "issued.csv")
    for module in (classic, neural, mb, mm, ml, f, f.mf):
        shutil.copyfile(module.__file__, out / Path(module.__file__).name)
    shutil.copyfile(__file__, out / Path(__file__).name)
    f.seal(out, dict(created=now.isoformat(), parent_hash=f.digest(SOURCE / "manifest.json"),
                     classic_hash=f.digest(OLD / "manifest.json"), versions=neural.runtime_versions()))
    f.verify(out)
    print("rolling", len(actual), "issued", len(issued))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output.resolve())
