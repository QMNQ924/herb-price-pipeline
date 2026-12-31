"""Verify paired monthly estimates, class gates and checkpoint forecasts offline."""

import argparse
import json
from pathlib import Path
import run_monthly_fusion as f
import numpy as np
import pandas as pd
import torch


def main(source, first, daily, context, out):
    if not __debug__:
        raise RuntimeError("enable assertions")
    torch.set_num_threads(1)
    f.verify(source)
    for path, parent in ((first, source), (daily, first), (context, source)):
        info = f.verify(path)
        assert info["parent_hash"] == f.digest(parent / "manifest.json")
    keys = ["code", "origin", "target", "h"]
    rows = pd.read_csv(first / "predictions.csv")
    detail = pd.read_csv(daily / "predictions.csv")
    panel = pd.read_csv(source / "features.csv")
    prices = panel.set_index(["code", "month"]).price
    for frame in [rows, detail]:
        assert not frame.duplicated(keys + ["model"]).any()
        for col, month in [("actual", "target"), ("base", "origin")]:
            np.testing.assert_allclose(
                frame[col],
                prices.reindex(
                    pd.MultiIndex.from_frame(frame[["code", month]])
                ).to_numpy(),
                rtol=0,
                atol=1e-7,
            )
        assert (
            pd.PeriodIndex(frame.origin, freq="M").asi8 + frame.h
            == pd.PeriodIndex(frame.target, freq="M").asi8
        ).all()
    assert set(rows.query("group=='core'").herb).isdisjoint(
        set(rows.query("group=='transfer'").herb)
    )
    fits = pd.read_csv(first / "fit_audit.csv")
    assert (
        (fits.training_end <= fits.origin).all()
        and fits.train_herbs.eq(8).all()
        and not fits.transfer_in_train.any()
    )
    assert (fits.total > fits.changed).all()
    for path in (first, daily):
        issued = pd.read_csv(path / "issued.csv")
        assert len(issued) > 0 and (issued.target > issued.issued.str[:7]).all()
        assert not issued.duplicated(keys + ["model"]).any()
        assert not set(["actual", "changed"]) & set(issued)
    issued = pd.read_csv(daily / "issued.csv")
    candidates = pd.read_csv(first / "candidates.csv")
    protocol = json.loads((first / "protocol.json").read_text("utf8"))
    first_issued = pd.read_csv(first / "issued.csv")
    gates = json.loads((daily / "gates.json").read_text("utf8"))
    activity = pd.read_csv(first / "gate_features.csv").merge(
        pd.read_csv(daily / "daily_features.csv"), on=["code", "origin"], validate="1:1"
    )
    gate_data = pd.concat([detail, issued], ignore_index=True)
    for params in gates:
        g = gate_data[
            (gate_data.model == params["name"])
            & (gate_data.h == params["h"])
            & (gate_data.origin == params["origin"])
        ]
        if g.empty:
            continue
        t = g.merge(activity, on=["code", "origin"], validate="1:1", how="left")
        z = (t[params["features"]].to_numpy() - params["center"]) / params["scale"]
        score = 1 / (1 + np.exp(-(z @ params["coef"] + params["intercept"])))
        np.testing.assert_allclose(score, t.gate_score, atol=1e-10)
        pred = pd.concat([rows, candidates], ignore_index=True).query(
            "model=='conditional'"
        )
        v = t.merge(pred[keys + ["prediction"]], on=keys, validate="1:1", how="left")
        np.testing.assert_allclose(
            v.prediction_x, np.where(score >= 0.5, v.prediction_y, v.base), atol=1e-8
        )
    for h in [1, 2, 3]:
        data = np.load(first / f"weights/inputs_h{h}.npz", allow_pickle=False)
        x = (
            (data["x"] - data["mu"])
            / np.where(data["sigma"] > 1e-8, data["sigma"], 1.0)
        ).clip(-5, 5)
        runs = []
        for s in protocol["seeds"]:
            ck = torch.load(
                first / f"weights/conditional_h{h}_s{s}.pt",
                map_location="cpu",
                weights_only=True,
            )
            model = torch.nn.LSTM(x.shape[-1], 12, batch_first=True)
            model.load_state_dict(ck["lstm"])
            with torch.no_grad():
                seq, _ = model(torch.tensor(x, dtype=torch.float32))
                z = (
                    torch.nn.functional.linear(seq[:, -1], **ck["head"])
                    .numpy()
                    .ravel()
                    .astype(float)
                )
            runs.append(data["base"] * np.exp(z * ck["y_scale"] + ck["y_mean"]))
        conditional = np.mean(runs, axis=0)
        g = (data["gate"] - data["center"]) / data["scale"]
        p = 1 / (1 + np.exp(-(g @ data["coef"] + data["intercept"])))
        for name, expected in dict(
            conditional=conditional,
            hard=np.where(p >= 0.5, conditional, data["base"]),
            soft=data["base"] + p * (conditional - data["base"]),
        ).items():
            actual = (
                candidates[(candidates.h == h) & (candidates.model == name)]
                .set_index("code")
                .loc[data["codes"]]
            )
            np.testing.assert_allclose(expected, actual.prediction, atol=1e-7)
    published = first_issued.merge(
        candidates, on=keys + ["model"], validate="1:1", how="left"
    )
    np.testing.assert_allclose(published.prediction_x, published.prediction_y)
    for frame, path in [(rows, first), (detail, daily)]:
        cmp = pd.read_csv(path / "comparison.csv").set_index(
            ["period", "group", "h", "model"]
        )
        for key, g in frame.groupby(["period", "group", "h", "model"]):
            r = cmp.loc[key]

            def sign(a):
                return np.where(a > 1e-8, 1, np.where(a < -1e-8, -1, 0))

            assert len(g) == r.n
            da = 100 * np.mean(sign(g.prediction - g.base) == sign(g.actual - g.base))
            np.testing.assert_allclose(
                [100 * (g.prediction / g.actual - 1).abs().mean(), da],
                [r.mape, r.da],
                atol=1e-7,
            )
    factors = pd.read_csv(context / "predictions.csv")
    for rec in pd.read_csv(context / "comparison.csv").itertuples():
        assert (
            abs(
                100 * (factors[rec.setting] - factors.next_return).abs().mean()
                - rec.mae_pp
            )
            < 1e-8
        )
    combined = pd.concat(
        [
            rows[
                rows.model.isin(
                    ["full", "last_value", "hard", "soft", "conditional", "gate_only"]
                )
            ],
            detail[detail.model != "monthly"],
        ]
    )
    combined["ape"] = 100 * (combined.prediction / combined.actual - 1).abs()
    combined["abs_error"] = (combined.prediction - combined.actual).abs()
    out.mkdir(exist_ok=False, parents=True)
    for col in ["target", "changed", "herb"]:
        tab = (
            combined.groupby(["period", "group", "h", "model", col])
            .agg(n=("ape", "size"), mape=("ape", "mean"), mae=("abs_error", "mean"))
            .reset_index()
        )
        f.save(tab, out / f"by_{col}.csv")
    print(
        f"Checked {len(fits)} training splits, {len(rows) + len(detail)} prediction rows, 9 LSTM checkpoints, {len(first_issued) + len(issued)} prospective records and {len(factors)} external evaluations."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "first", "daily", "context", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    main(**vars(parser.parse_args()))
