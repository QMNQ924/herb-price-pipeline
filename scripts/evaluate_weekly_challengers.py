"""Replay archived weekly trials, then generate local, unissued forecasts."""

import argparse
from datetime import datetime, timezone
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
import sys

import pandas as pd
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from herb_price_pipeline.training import weekly_challengers as wc  # noqa: E402
from herb_price_pipeline.training.dataset import IDENTITIES, load_dataset, sha256  # noqa: E402
from herb_price_pipeline.training.weekly_direction import fit_direction  # noqa: E402

TRAINING = ROOT / "data/features/20261104T073631888000Z/weekly_features.csv"
REFERENCE = ROOT / "data/models/20261104T080245193771Z"
RECENT = ROOT / "data/features/20261229T173112061483Z/weekly_features.csv"


def load_reference(batch):
    manifest = json.loads((REFERENCE / "manifest.json").read_bytes())
    raw = (REFERENCE / "predictions.csv").read_bytes()
    if (manifest["feature_sha256"] != batch.csv_sha256
            or manifest["feature_manifest_sha256"] != batch.manifest_sha256
            or manifest["artifacts"]["predictions.csv"] != sha256(raw)):
        raise ValueError("weekly reference batch mismatch")
    return pd.read_csv(BytesIO(raw), parse_dates=["week_end", "target_date"]), sha256(raw)


def compare_reference(rows, reference):
    keys = [*IDENTITIES, "week_end", "target_date", "price_close", "actual"]
    stats = {}
    for name in ("naive", "lstm_price", "lstm_price_weather"):
        ref = reference[reference.model.eq(name)]
        paired = rows[keys].merge(ref, on=keys, validate="1:1")
        if len(rows) != len(paired) or len(ref) != len(paired):
            raise ValueError(f"weekly reference cohort differs for {name}")
        if name == "naive" and not paired.predicted.eq(paired.price_close).all():
            raise ValueError("invalid last quote reference")
        stats[name] = wc.score(paired.actual, paired.predicted, paired.price_close)
    return stats


def historical(batch, model):
    frame = batch.frame
    reference, digest = load_reference(batch)
    prices = wc.sunday_quotes(batch, ROOT)
    start = frame.loc[frame.split.eq("validation"), "week_end"].min()
    metrics, records = {}, []
    for horizon, raw in wc.predictions(frame, model, start).items():
        table = wc.attach_sundays(raw, prices)
        for split in ("validation", "test"):
            labels = frame[f"target_price_{horizon}w"]
            subset = table.loc[table.index.intersection(frame.index[frame.split.eq(split) & labels.notna()])].copy()
            exact = subset.origin_observed & subset.actual.notna()
            if not subset.loc[exact, "actual"].eq(labels.loc[subset.index[exact]]).all():
                raise ValueError("weekly target differs from exact closing price")
            subset["actual"] = labels.loc[subset.index]
            subset["exact_pair"] = exact
            key = f"{split}_{horizon}w"
            subset["period"] = key
            metrics[key] = {"archived": wc.compare(subset), "sunday_pairs": wc.compare(subset[exact])}
            if horizon == 1:
                metrics[key]["reference"] = compare_reference(subset, reference[reference.split.eq(split)])
            records.append(subset)
    return metrics, pd.concat(records, ignore_index=True), digest


def recent(batch, model):
    if batch.manifest.get("purpose") != "inference":
        raise ValueError("a separate inference batch is required")
    daily = wc.sunday_quotes(batch, ROOT)
    built = pd.Timestamp(batch.manifest["built_at"]).tz_convert("Asia/Shanghai").tz_localize(None)
    # Exclude the current, potentially incomplete local day and any future week labels.
    observed = daily.index.get_level_values("quote_date")
    cutoff = observed[observed < built.normalize()].max()
    if pd.isna(cutoff) or cutoff < pd.Timestamp("2026-11-01"):
        raise ValueError("no completed inference week in the extension")
    frame = batch.frame.loc[batch.frame.week_end.le(cutoff)]
    if frame.series_id.nunique() != batch.frame.series_id.nunique():
        raise ValueError("inference batch has series with no complete week")
    results, replay, future = {}, [], []
    for h, raw in wc.predictions(frame, model, pd.Timestamp("2026-01-01")).items():
        table = wc.attach_sundays(raw, daily)
        valid = table[table.origin_observed & table.target_date.le(cutoff) & table.actual.notna()].copy()
        valid["period"] = f"recent_{h}w"
        valid["exact_pair"] = True
        replay.append(valid)
        pending = table.loc[table.week_end.eq(cutoff) & table.origin_observed].drop(columns="actual")
        if pending.empty or len(pending) != frame.series_id.nunique():
            raise ValueError("incomplete coverage for the latest origin")
        future.append(pending)
        results[f"recent_{h}w"] = {
            "all_2026_origins": wc.compare(valid[valid.week_end.dt.year.eq(2026)]),
            "nov_dec_origins": wc.compare(valid[valid.week_end.between("2026-11-01", "2026-12-31")]),
            "missing_pairs": int(table.target_date.le(cutoff).sum()) - len(valid),
            "pending_n": len(pending), "pending_adjustments": int(pending.prediction.ne(pending.price_close).sum()),
            "target_date": str(pending.target_date.iloc[0].date()),
        }
    return results, pd.concat(replay, ignore_index=True), pd.concat(future, ignore_index=True)


def evaluate_pending(folder, inference, output):
    rows = wc.read_pending(folder)
    batch = load_dataset(inference, allow_inference=True)
    if batch.manifest.get("purpose") != "inference":
        raise ValueError("use a new inference snapshot to score pending forecasts")
    built = pd.Timestamp(batch.manifest["built_at"]).tz_convert("Asia/Shanghai").tz_localize(None)
    stats, paired = wc.forward_scores(rows, wc.sunday_quotes(batch, ROOT), built)
    output.mkdir(parents=True, exist_ok=False)
    paired.to_csv(output / "paired.csv", index=False, lineterminator="\n")
    result = {"scores": stats, "inference_manifest": batch.manifest_sha256,
              "candidate_report": sha256((folder / "report.json").read_bytes()),
              "paired_sha256": sha256((output / "paired.csv").read_bytes())}
    (output / "scores.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(output / "scores.json")


def run(inference, output):
    if output.exists():
        raise FileExistsError("use a new output directory")
    training = load_dataset(TRAINING)
    batch = load_dataset(inference, allow_inference=True)
    identities = pd.concat([b.frame[list(IDENTITIES)] for b in (training, batch)]).drop_duplicates()
    if identities.series_id.duplicated().any():
        raise ValueError("inference and training identities differ")
    with threadpool_limits(limits=2):
        model = fit_direction(training.frame, 1)
        archive, historical_rows, reference_sha = historical(training, model)
        latest, latest_rows, pending = recent(batch, model)
    created = datetime.now(timezone.utc)
    today = pd.Timestamp(created).tz_convert("Asia/Shanghai").tz_localize(None).normalize()
    if not pending.week_end.lt(today).all() or pd.Timestamp(batch.manifest["built_at"]) > created:
        raise ValueError("forecast origin or batch creation is in the future")
    # Rerunning an old snapshot must never turn an elapsed date into a future trial.
    pending = pending[pending.target_date.gt(today)]
    for h in (1, 4):
        info = latest[f"recent_{h}w"]
        if pd.Timestamp(info["target_date"]) <= today:
            info.update(pending_n=0, pending_adjustments=0)
    report = {
        "status": "local_research_only", "created_at": created.isoformat(),
        "training_csv": training.csv_sha256, "training_manifest": training.manifest_sha256,
        "reference_predictions": reference_sha,
        "inference_csv": batch.csv_sha256, "inference_manifest": batch.manifest_sha256,
        "trained_through": str(model.trained_through.date()), "training_count": model.train_n,
        "versions": {k: version(k) for k in ("numpy", "pandas", "scikit-learn")},
        "historical": archive, "recent": latest,
    }
    sources = [Path(__file__), *(Path(wc.__file__).with_name(n + ".py") for n in
              ("weekly_challengers", "weekly_direction", "weekly_follow", "dataset", "metrics"))]
    report["code_sha256"] = {p.name: sha256(p.read_bytes()) for p in sources}
    output.mkdir(parents=True, exist_ok=False)
    for name, data in [("historical", historical_rows), ("recent", latest_rows), ("pending", pending)]:
        data.to_csv(output / f"{name}.csv", index=False, lineterminator="\n")
    report["artifacts"] = {p.name: sha256(p.read_bytes()) for p in sorted(output.glob("*.csv"))}
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(output / "report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inference", type=Path, default=RECENT)
    parser.add_argument("--score-existing", type=Path, help="score an earlier output without refitting")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.score_existing:
        evaluate_pending(args.score_existing, args.inference, args.output)
    else:
        run(args.inference, args.output)
