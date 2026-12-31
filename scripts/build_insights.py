"""Offline publication for the fixed eight-series monthly study."""

import hashlib
import io
import sqlite3
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from herb_price_pipeline.api.quality import catalog
from herb_price_pipeline.storage import _atomic_write
from herb_price_pipeline.training.monthly_lstm import predict_checkpoint
from herb_price_pipeline.training.monthly_baseline import IDENTITY, build_pairs, split_for_month
from herb_price_pipeline.training.monthly_models import FEATURE_COLUMNS, prepare_samples, predict_one
from herb_price_pipeline.runtime_lock import file_lock

ROOT = Path(__file__).resolve().parents[1]


def window(prices, channels, month):
    values = prices.reindex(pd.period_range(end=month, periods=12, freq="M"))[channels].to_numpy(float)
    if not np.isfinite(values).all() or np.any(values <= 0):
        raise ValueError("12 complete positive monthly prices required for each channel")
    return values


def explore(prices):
    from sklearn.ensemble import IsolationForest, RandomForestRegressor
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import StandardScaler

    frames = []
    for code, p in prices.items():
        r = p.pct_change(fill_method=None)
        frames.append(
            pd.DataFrame(
                {
                    "上月涨跌": r,
                    "三月涨跌": p.pct_change(3, fill_method=None),
                    "半年波动": r.rolling(6).std(),
                    "月份正弦": np.sin(p.index.month * np.pi / 6),
                    "月份余弦": np.cos(p.index.month * np.pi / 6),
                    "next": r.shift(-1),
                    "code": code,
                }
            )
        )
    frame = pd.concat(frames)
    features = list(frame.columns[:-2])
    train = frame.dropna()
    latest = frame[frame.index == prices.index[-1]].dropna(subset=features)
    if len(latest) < 3 or len(train) < 30:
        return None
    model = RandomForestRegressor(n_estimators=100, min_samples_leaf=5, random_state=42)
    model.fit(train[features], train["next"])
    scaler = StandardScaler().fit(train[features])
    x, recent = scaler.transform(train[features]), scaler.transform(latest[features])
    pca = PCA(n_components=2).fit(x)
    forest = IsolationForest(random_state=42, contamination=0.05).fit(x)
    points = [
        dict(code=code, x=float(x), y=float(y), score=float(-score), flag=bool(score < 0))
        for code, (x, y), score in zip(
            latest.code, pca.transform(recent), forest.decision_function(recent)
        )
    ]
    return dict(
        importance=dict(zip(features, model.feature_importances_.tolist())),
        n=len(train),
        variance=float(pca.explained_variance_ratio_.sum()),
        points=points,
    )


def monthly(session, mapping, month):
    values = session.execute(
        text("""SELECT series_id,substr(quote_date,1,7) AS month,avg(source_price) AS price
        FROM price_observation WHERE quote_date>= '2020-01-01' AND quote_date<:end
        GROUP BY series_id,substr(quote_date,1,7)
        HAVING count(distinct quote_date)=cast(strftime('%d',date(substr(quote_date,1,7)||'-01','+1 month','-1 day')) as integer)
        AND count(*)=count(distinct quote_date)"""),
        {"end": str(month + 1) + "-01"},
    )
    by_id = {s["series_id"]: s["code"] for s in mapping}
    rows = [(by_id[sid], m, p) for sid, m, p in values if sid in by_id]
    prices = pd.DataFrame(rows, columns=["code", "month", "price"]).pivot(
        index="month", columns="code", values="price"
    )
    prices.index = pd.PeriodIndex(prices.index, freq="M")
    return prices.reindex(pd.period_range("2020-01", month, freq="M"))


def comparison_inputs(prices, identity, month, horizon):
    """Reuse the original split and lag rules, without requiring a future label."""
    code = identity.series_id.item()
    observed = prices.loc[:month, code]
    history = pd.DataFrame(
        {
            "month": observed.index.astype(str),
            "price_mean": observed.to_numpy(),
            "complete_month": observed.notna().to_numpy(),
        }
    ).assign(**identity.iloc[0].to_dict())
    history["split"] = history.month.map(split_for_month)
    samples = prepare_samples(history, build_pairs(history), identity)
    lags = window(prices, [code], month)[::-1, 0]
    row = dict(
        series_id=code,
        origin_month=str(month),
        target_month=str(month + horizon),
        split=split_for_month(month),
        horizon_months=horizon,
        eligible=True,
    )
    row.update(zip(FEATURE_COLUMNS, lags))
    return history, samples, row


def score_issued(directory, prices):
    """Keep the first forecast per origin, model and series made before its target month."""
    seen = set()
    groups = {}
    for path in sorted(directory.glob("*.json")):
        snapshot = json.loads(path.read_text(encoding="utf8"))
        issued = datetime.fromisoformat(snapshot["created"]).astimezone(timezone(timedelta(hours=8)))
        for row in snapshot["monthly"]:
            code, target = row["code"], pd.Period(row["target"], freq="M")
            if (
                issued.strftime("%Y-%m") >= str(target)
                or target not in prices.index
                or code not in prices
                or pd.isna(prices.at[target, code])
            ):
                continue
            for model, value in row["forecast"].items():
                key = (code, row["horizon"], model)
                if (key, target) not in seen:
                    seen.add((key, target))
                    groups.setdefault(key, []).append(abs(value - float(prices.at[target, code])))
    return [
        dict(code=code, horizon=h, model=model, count=len(errors), mae=float(np.mean(errors)))
        for (code, h, model), errors in groups.items()
    ]


def needs_monthly(directory, fingerprint):
    try:
        previous = json.loads((directory / "current.json").read_text(encoding="utf8"))
        return previous.get("input") != fingerprint
    except (OSError, ValueError, AttributeError):
        return True


def build(data):
    if (ROOT / ".codex-tmp/lstm-runtime-local").is_dir():
        sys.path.append(str(ROOT / ".codex-tmp/lstm-runtime-local"))
    import torch

    batch = data / "monthly_lstm/20261110-verified"
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf8"))
    if manifest["status"] != "complete":
        raise ValueError("experiment incomplete")

    def verified(name):
        raw = (batch / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["artifacts_sha256"][name]:
            raise ValueError("artifact mismatch: " + name)
        return io.BytesIO(raw)

    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(
            (data / "live/market.sqlite3").resolve().as_uri() + "?mode=ro", uri=True
        ),
    )
    with Session(engine) as session:
        session.execute(text("BEGIN"))
        mapping = catalog(session)
        as_of = session.scalar(text("SELECT max(quote_date) FROM price_observation"))
        month = pd.Period(as_of, freq="M") - 1
        prices = monthly(session, mapping, month)
    engine.dispose()
    signature = hashlib.sha256(json.dumps(mapping, sort_keys=True).encode())
    signature.update(prices.to_csv().encode())
    signature.update((batch / "manifest.json").read_bytes())
    signature.update(Path(__file__).read_bytes())
    folder = data / "insights"
    if not needs_monthly(folder, signature.hexdigest()):
        print(json.dumps({"status": "unchanged", "month": str(month)}))
        return
    predictions = pd.read_csv(verified("predictions.csv"), keep_default_na=False)
    metrics = pd.read_csv(verified("comparison_by_series.csv"))
    comparison_params = json.load(verified("inputs/comparison/selected_parameters.json"))
    output = []
    for code, history in predictions[predictions.split == "test"].groupby("series_id"):
        info = next(s for s in mapping if s["code"] == code)
        if any(
            not history[k].eq(info[k]).all()
            for k in ["herb", "market", "origin", "specification", "source", "unit_status"]
        ):
            raise ValueError("study series changed: " + code)
        for h in (1, 3):
            rows = history[history.horizon_months == h]
            comparison = metrics[
                (metrics.series_id == code) & (metrics.split == "test") & (metrics.horizon_months == h)
            ]
            table = comparison[["model", "mae", "rmse", "mape_pct", "direction_accuracy_pct", "r2", "n"]]
            timeline = rows.pivot(index="target_month", columns="model", values="prediction")
            timeline["actual"] = rows.groupby("target_month").actual.first()
            now = {}
            for variant in ("lstm_multivariate", "lstm_univariate", "lstm_peer_ablation"):
                row = rows[rows.model == variant].sort_values("origin_month").iloc[-1]
                path = f"weights/{variant}/{row.candidate_id}/{h}/{code}_{row.origin_month}.pt"
                chk = torch.load(verified(path), map_location="cpu", weights_only=True)
                meta = chk["preprocess"]
                if (
                    meta["series_id"] != code
                    or meta["horizon_months"] != h
                    or chk["variant"] != variant
                    or meta["train_target_end_month"] > str(month)
                    or abs(predict_checkpoint(chk) - row.prediction) > 1e-6
                ):
                    raise ValueError("checkpoint mismatch")
                raw = window(prices, meta["channel_series_ids"], month)
                values = ((np.log(raw) - meta["center"]) / meta["scale"])[:, : chk["input_size"]]
                if variant == "lstm_peer_ablation":
                    values[:, 1:] = 0
                chk.update(predict_x=values[None].tolist(), origin_price=float(raw[-1, 0]))
                now[variant] = predict_checkpoint(chk)
                now["last_value"] = chk["origin_price"]
            history_table, train, sample = comparison_inputs(
                prices, history[IDENTITY].drop_duplicates(), month, h
            )
            for algorithm in ("arima", "xgboost"):
                params = comparison_params[f"{algorithm}_h{h}"]["parameters"]
                now[algorithm] = predict_one(history_table, train, sample, algorithm, params)[
                    "prediction"
                ]
            output.append(
                dict(
                    code=code,
                    horizon=h,
                    month=str(month),
                    target=str(month + h),
                    forecast=now,
                    metrics=json.loads(table.to_json(orient="records")),
                    history=json.loads(timeline.reset_index().to_json(orient="records")),
                )
            )
    if len(output) != 16:
        raise ValueError("expected 8 series and two horizons")
    summary = dict(
        as_of=as_of,
        month=str(month),
        version=batch.name,
        created=datetime.now(timezone.utc).isoformat(),
        mapping=mapping,
        monthly=output,
        evaluation=score_issued(folder / "issued", prices),
        exploration=explore(prices[[s["code"] for s in mapping if s["is_primary"]]]),
    )
    summary["input"] = signature.hexdigest()
    encoded = json.dumps(summary, ensure_ascii=False, allow_nan=False).encode()
    _atomic_write(
        folder / "issued" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json"), encoded
    )
    _atomic_write(folder / "current.json", encoded)
    print(json.dumps({"status": "published", "month": str(month), "rows": len(output)}))


if __name__ == "__main__":
    with file_lock(ROOT / "data/insights/build.lock"):
        build(ROOT / "data")
