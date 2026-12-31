"""Independently recompute monthly scores, point-in-time index joins and saved forecasts."""

import numpy as np
import pandas as pd
import torch
import json
import hashlib
from pathlib import Path
import argparse


def main():
    torch.set_num_threads(1)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--tables", type=Path)
    args = parser.parse_args()
    root = args.root
    if not __debug__:
        raise RuntimeError("Verification requires assertions")

    def read(p):
        return pd.read_csv(root / p)

    meta = json.loads((root / "manifest.json").read_text(encoding="utf8"))
    for file, digest in meta["sha256"].items():
        assert hashlib.sha256((root / file).read_bytes()).hexdigest() == digest
    print("verified inputs/output files", len(meta["sha256"]))
    prices = (
        read("inputs/primary_months.csv").set_index(["code", "month"]).price.to_dict()
    )
    q = read("predictions.csv")
    peers = json.loads((root / "peers.json").read_text(encoding="utf8"))
    prot = json.loads((root / "protocol.json").read_text(encoding="utf8"))
    assert all(
        set(values) <= set(prot["core"]) - {key} and len(set(values)) == 2
        for key, values in peers.items()
    )
    assert not set(q[q.group == "core"].herb) & set(q[q.group == "transfer"].herb)
    assert not q.duplicated(["origin", "h", "code", "model"]).any()
    for r in q.itertuples():
        assert (
            abs(prices[(r.code, r.target)] - r.actual) < 1e-7
            and abs(prices[(r.code, r.origin)] - r.base) < 1e-7
        )
        assert str(pd.Period(r.origin, freq="M") + r.h) == r.target
        assert r.prediction > 0
    t = read("fit_audit.csv")
    assert (t.training_end <= t.origin).all() and t.train_herbs.eq(8).all()
    print("prediction records", len(q), "training boundaries", len(t))
    idx = read("inputs/industry_zyctd200.csv")
    lookup = {r.as_of[:7]: r for r in idx.itertuples()}
    for r in read("features.csv").itertuples():
        month = pd.Period(r.month, "M")
        v = lookup.get(str(month - 1))
        w = lookup.get(str(month - 2))
        if v and w and max(v.published, w.published)[:7] <= r.month:
            assert abs(r.industry - np.log(v.value / w.value)) < 1e-9
        else:
            assert pd.isna(r.industry)
    print("checked all industry timestamps")
    q["ape"] = (q.prediction / q.actual - 1).abs() * 100

    def sign(x):
        return np.where(x > 1e-8, 1, np.where(x < -1e-8, -1, 0))

    q["right"] = 100 * (sign(q.prediction - q.base) == sign(q.actual - q.base))
    for r in read("comparison.csv").itertuples():
        sub = q[
            (q.model == r.model)
            & (q.group == r.group)
            & (q.h == r.h)
            & (q.period == r.period)
        ]
        assert (
            len(sub) == r.n
            and abs(sub.ape.mean() - r.mape) < 1e-7
            and abs(sub.right.mean() - r.da) < 1e-7
        )
    print("checked all scores")
    issued = read("issued.csv")
    assert (issued.issued.str[:7] < issued.target).all() and not issued.duplicated(
        ["code", "target", "model"]
    ).any()
    cand = read("future_candidates.csv")
    expected_issued = cand[cand.target > meta["created"][:7]]
    cols = ["target", "code", "model"]
    assert not issued.empty and issued.issued.eq(meta["created"]).all()
    pd.testing.assert_frame_equal(
        issued.drop(columns="issued").sort_values(cols).reset_index(drop=True),
        expected_issued.drop(columns="actual").sort_values(cols).reset_index(drop=True),
    )
    total = 0
    for h in (1, 2, 3):
        m = np.load(root / f"weights/inputs_h{h}.npz", allow_pickle=False)
        for model in prot["masks"]:
            outs = []
            for seed in prot["seeds"]:
                ck = torch.load(
                    root / f"weights/{model}_h{h}_s{seed}.pt",
                    weights_only=True,
                    map_location="cpu",
                )
                x = ((m["x"] - m["center"]) / m["scale"]).clip(-5, 5)
                x[:, :, ck["masked"]] = 0
                net = torch.nn.LSTM(x.shape[-1], 12, batch_first=True)
                net.load_state_dict(ck["lstm"])
                with torch.no_grad():
                    z, _ = net(torch.tensor(x, dtype=torch.float32))
                    pred = (
                        torch.nn.functional.linear(z[:, -1], **ck["head"])
                        .numpy()
                        .ravel()
                        .astype(float)
                    )
                outs.append(m["base"] * np.exp(pred * ck["y_scale"] + ck["y_mean"]))
                total += 1
            expected = (
                cand[(cand.model == model) & (cand.h == h)]
                .set_index("code")
                .loc[m["codes"]]
                .prediction
            )
            np.testing.assert_allclose(
                np.mean(outs, axis=0), expected, atol=1e-7, rtol=1e-7
            )
    print("replayed checkpoints", total, "future records", len(issued))
    k = q[
        (q.period == "replay")
        & (
            q.model.isin(
                [
                    "full",
                    "no_sources",
                    "no_index",
                    "no_peers",
                    "local",
                    "frozen_arima",
                    "last_value",
                ]
            )
        )
    ]
    paired = []
    for (group, h), v in k.groupby(["group", "h"]):
        diff = (
            v.pivot(index=["target", "herb"], columns="model", values="ape")
            .groupby(level=0)
            .mean()
        )
        assert diff.notna().all().all()
        for c in diff:
            if c != "full":
                gap = diff[c] - diff.full
                paired.append(
                    dict(
                        group=group,
                        h=h,
                        comparator=c,
                        months=len(diff),
                        wins=int((gap > 0).sum()),
                        delta_mape_pp=gap.mean(),
                    )
                )
        print(
            group,
            h,
            len(diff),
            {
                c: (
                    round(float((diff[c] - diff.full).mean()), 3),
                    int((diff[c] > diff.full).sum()),
                )
                for c in diff
                if c != "full"
            },
        )
    if args.tables:
        if args.tables.resolve().is_relative_to(root.resolve()):
            raise ValueError("audit tables must stay outside the sealed run")
        args.tables.mkdir(exist_ok=False, parents=True)
        states = (
            k.assign(changed=(k.actual - k.base).abs() > 1e-8)
            .groupby(["group", "h", "model", "changed"])
            .agg(n=("ape", "size"), mape=("ape", "mean"), da=("right", "mean"))
            .reset_index()
        )
        states.to_csv(args.tables / "by_change.csv", index=False, encoding="utf-8-sig")
        pd.DataFrame(paired).to_csv(
            args.tables / "paired.csv", index=False, encoding="utf-8-sig"
        )


if __name__ == "__main__":
    main()
