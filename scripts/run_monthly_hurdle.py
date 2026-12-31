"""Refit change gates and conditional LSTMs on the frozen monthly fusion panel."""

import argparse
from datetime import datetime
from pathlib import Path
import shutil

import run_monthly_fusion as fusion
import numpy as np
import pandas as pd
import torch
from herb_price_pipeline.training import monthly_fusion as mf, monthly_hurdle as mh


def run(parent, out):
    fusion.verify(parent)
    reference = pd.concat(
        [
            pd.read_csv(parent / f).query("model == 'full'")
            for f in ("predictions.csv", "future_candidates.csv")
        ],
        ignore_index=True,
    )
    import json

    peers = json.loads((parent / "peers.json").read_text("utf8"))
    panel = pd.read_csv(parent / "features.csv")
    latest = panel.month.max()
    rows, x, names = fusion.design(panel, peers)
    activity = []
    for code, f in panel.groupby("code"):
        p = f.price.copy()
        p.index = pd.PeriodIndex(f.month, freq="M")
        activity.append(mh.activity(p).assign(code=code, origin=f.month.to_numpy()))
    keys = ["code", "origin", "target", "h"]
    activity = pd.concat(activity, ignore_index=True)
    gate_names = [c for c in activity if c not in ("code", "origin")]
    a = rows.merge(activity, on=["code", "origin"], how="left", validate="m:1")
    pd.testing.assert_frame_equal(rows, a[rows.columns])
    if a[gate_names].isna().any().any():
        raise ValueError("missing change features")
    out.mkdir(parents=True, exist_ok=False)
    weights = out / "weights"
    weights.mkdir()
    fusion.save(activity, out / "gate_features.csv")
    fusion.write(
        dict(
            gate=gate_names,
            channels=names,
            seeds=fusion.SEEDS,
            threshold=0.5,
            tolerance=mh.EPS,
            regression="changed only",
            core=sorted(rows[rows.group == "core"].code.unique()),
        ),
        out / "protocol.json",
    )
    predictions, audits = [], []
    for (origin, h), ref in reference.groupby(["origin", "h"]):
        test = (
            (rows.origin == origin)
            & (rows.h == h)
            & (rows.actual.notna() | (origin == latest))
        )
        train, move = mh.masks(rows, origin, h)
        validation = rows[test].copy()
        expected = validation.merge(
            ref[keys + ["base", "actual", "prediction"]],
            on=keys,
            how="outer",
            suffixes=("", "_old"),
            validate="1:1",
        )
        if not np.allclose(
            expected.base, expected.base_old, atol=1e-7, rtol=0
        ) or not np.allclose(
            expected.actual, expected.actual_old, atol=1e-7, rtol=0, equal_nan=True
        ):
            raise ValueError("different evaluation keys or prices")
        one_stage = (
            ref.set_index(keys)
            .prediction.reindex(pd.MultiIndex.from_frame(validation[keys]))
            .to_numpy()
        )
        if not np.isfinite(one_stage).all():
            raise ValueError("missing paired predictions")
        p, params = mh.classify(
            a.loc[train, gate_names].to_numpy(),
            move[train].to_numpy(),
            a.loc[test, gate_names].to_numpy(),
        )
        y = np.log(rows.actual[move].to_numpy() / rows.base[move].to_numpy())
        joint = np.concatenate([x[move], x[test]])
        z = mf.standardize(joint, len(y), [])
        base = validation.base.to_numpy()
        runs = []
        for seed in fusion.SEEDS:
            logret, state = mf.lstm(z, y, seed)
            runs.append(base * np.exp(logret))
            if origin == latest:
                torch.save(state, weights / f"conditional_h{h}_s{seed}.pt")
        if origin == latest:
            np.savez(
                weights / f"inputs_h{h}.npz",
                **params,
                gate=a.loc[test, gate_names].to_numpy(),
                x=x[test],
                mu=x[move].mean(axis=(0, 1)),
                sigma=x[move].std(axis=(0, 1)),
                base=base,
                codes=validation.code.to_numpy(str),
            )
        conditional = np.mean(runs, axis=0)
        estimators = dict(
            **mh.combine(base, p, conditional),
            conditional=conditional,
            gate_only=mh.combine(base, p, one_stage)["hard"],
            full=one_stage,
            last_value=base,
        )
        for i, seed in enumerate(fusion.SEEDS):
            estimators[f"hard_s{seed}"] = mh.combine(base, p, runs[i])["hard"]
        for model, pred in estimators.items():
            predictions.append(
                validation.assign(model=model, prediction=pred, p_change=p)
            )
        audits.append(
            dict(
                origin=origin,
                h=h,
                training_end=rows[train].target.max(),
                total=int(train.sum()),
                changed=int(move.sum()),
                n_test=len(base),
                train_herbs=rows[train].herb.nunique(),
                transfer_in_train=int((train & (rows.group == "transfer")).sum()),
            )
        )
    d = pd.concat(predictions, ignore_index=True).drop(columns=["seasonal", "mean"])
    if len(d) != len(reference) * 9:
        raise ValueError("incomplete run")
    back = d[d.actual.notna()].copy()
    back["period"] = np.where(back.target <= "2026-10", "replay", "november")
    back["changed"] = (back.actual - back.base).abs() > mh.EPS
    fusion.save(back, out / "predictions.csv")
    fusion.save(pd.DataFrame(audits), out / "fit_audit.csv")
    for cols, file in [
        ([], "comparison"),
        (["changed"], "by_change"),
        (["herb"], "by_herb"),
    ]:
        group = ["period", "group", "h", "model"] + cols
        res = [dict(zip(group, k), **mf.metrics(g)) for k, g in back.groupby(group)]
        fusion.save(pd.DataFrame(res), out / (file + ".csv"))
    group = ["period", "group", "h"]
    detects = [
        dict(
            zip(group, k),
            n=len(g),
            **mh.detection(g.changed.to_numpy(), g.p_change.to_numpy()),
        )
        for k, g in back[back.model == "hard"].groupby(group)
    ]
    fusion.save(pd.DataFrame(detects), out / "detection.csv")
    future = d[d.actual.isna()].drop(columns=["actual"])
    fusion.save(future, out / "candidates.csv")
    now = datetime.now(fusion.BJ)
    # Existing single-stage forecasts stay with the original issuance.
    issued = future[
        (future.target > now.strftime("%Y-%m"))
        & future.model.isin(["hard", "soft", "gate_only"])
    ]
    if not issued.empty:
        fusion.save(issued.assign(issued=now.isoformat()), out / "issued.csv")
    for path in [
        Path(__file__),
        Path(mh.__file__),
        Path(fusion.__file__),
        Path(mf.__file__),
    ]:
        shutil.copyfile(path, out / path.name)
    fusion.seal(
        out,
        dict(
            created=now.isoformat(),
            parent_hash=fusion.digest(parent / "manifest.json"),
            torch=str(torch.__version__),
            numpy=np.__version__,
            pandas=pd.__version__,
        ),
    )
    fusion.verify(out)
    print("Backtest", len(back), "forecasts", len(issued))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.parent, args.output)
