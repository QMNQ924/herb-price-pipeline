"""Replay one-week change alerts, then save an independent local review queue."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
if __name__ == "__main__":
    for variable in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[variable] = "2"

import pandas as pd  # noqa: E402
from threadpoolctl import threadpool_limits  # noqa: E402

from herb_price_pipeline.training import weekly_change as watch, weekly_challengers as wc  # noqa: E402
from herb_price_pipeline.training.dataset import IDENTITIES, load_dataset, sha256  # noqa: E402
from scripts.evaluate_weekly_challengers import (  # noqa: E402
    RECENT, TRAINING, compare_reference, load_reference,
)


def summarize(rows, frequency):
    by_period = rows.groupby(rows.week_end.dt.to_period(frequency), sort=True)
    return {"overall": watch.metrics(rows),
            "segments": {str(period): watch.metrics(group) for period, group in by_period}}


def archived(batch, model):
    reference, digest = load_reference(batch)
    daily = wc.sunday_quotes(batch, ROOT)
    frame = batch.frame
    # All observable candidates are scored before looking up any outcome.
    scores = model.predict(frame, pd.Timestamp("2025-01-01"))
    val = frame.split.eq("validation") & frame.target_price_1w.notna()
    calibration = scores.loc[scores.index.intersection(frame.index[val])].copy()
    calibration["actual"] = frame.target_price_1w.loc[calibration.index]
    threshold = watch.choose_threshold(calibration)
    table = wc.attach_sundays(watch.rank_watch(scores, threshold), daily)
    results, replays = {}, []
    for split, name in [("validation", "validation_2025"), ("test", "retrospective_2026")]:
        period = frame[frame.split.eq(split)]
        # Exclude the holdout boundary week, preserving unpaired ranks within each week.
        subset = table[table.index.isin(period.index) & table.target_date.le(period.week_end.max())].copy()
        labels = frame.target_price_1w.loc[subset.index]
        exact = subset.origin_observed & subset.actual.notna() & labels.notna()
        if not subset.loc[exact, "actual"].eq(labels.loc[exact]).all():
            raise ValueError("Sunday and archived labels differ")
        subset["actual"] = labels
        subset["exact_pair"] = exact
        subset["period"] = name
        observed = subset[subset.actual.notna()]
        compare_reference(observed, reference[reference.split.eq(split)])
        results[name] = summarize(subset, "Q")
        results[name]["sunday_pairs"] = watch.metrics(subset[exact])
        replays.append(subset)
    return threshold, results, replays, digest


def extension(batch, model, threshold, created):
    if batch.manifest.get("purpose") != "inference":
        raise ValueError("new origins require a separate inference batch")
    daily = wc.sunday_quotes(batch, ROOT)
    built = pd.Timestamp(batch.manifest["built_at"])
    if built > created:
        raise ValueError("feature batch is in the future")
    day = built.tz_convert("Asia/Shanghai").tz_localize(None).normalize()
    observed = daily.index.get_level_values("quote_date")
    cutoff = observed[observed < day].max()
    if pd.isna(cutoff) or cutoff < pd.Timestamp("2026-11-01"):
        raise ValueError("no new completed origin week")
    frame = batch.frame[batch.frame.week_end.le(cutoff)]
    candidates = model.predict(frame, pd.Timestamp("2026-11-01"))
    origins = wc.exact_price(candidates, "week_end", daily)
    if (origins.notna() & origins.ne(candidates.price_close)).any():
        raise ValueError("origin differs from exact Sunday close")
    table = watch.rank_watch(candidates.loc[origins.notna()], threshold)
    # Neither the threshold nor the weekly review order uses the label.
    history = table[table.week_end.le("2026-12-31") & table.target_date.le(cutoff)].copy()
    history["period"] = "nov_dec_2026"
    history["actual"] = wc.exact_price(history, "target_date", daily)
    history["origin_observed"] = True
    history["exact_pair"] = history.actual.notna()
    results = summarize(history, "M")
    results["unavailable_origins"] = int((origins.isna() & candidates.week_end.le("2026-12-31")).sum())

    latest = table[table.week_end.eq(cutoff)].sort_values("review_rank").copy()
    if latest.empty or len(latest) != batch.frame.series_id.nunique():
        raise ValueError("latest complete week does not cover every current series")
    today = pd.Timestamp(created).tz_convert("Asia/Shanghai").tz_localize(None).normalize()
    latest = latest[latest.target_date.gt(today)].copy()
    latest["period"] = "pending"
    latest["threshold"] = threshold
    return results, history, latest


def run(inference, output):
    if output.exists():
        raise FileExistsError("choose a new output path to preserve previously saved alerts")
    training = load_dataset(TRAINING)
    recent = load_dataset(inference, allow_inference=True)
    identities = pd.concat([b.frame[list(IDENTITIES)] for b in (training, recent)]).drop_duplicates()
    if identities.series_id.duplicated().any():
        raise ValueError("series identity changed across batches")
    with threadpool_limits(limits=2):
        model = watch.fit_change(training.frame)
        threshold, results, replays, digest = archived(training, model)
        created = datetime.now(timezone.utc)
        extension_result, history, pending = extension(recent, model, threshold, created)
    results["nov_dec_2026"] = extension_result
    replay = pd.concat([*replays, history], ignore_index=True).sort_values(["week_end", "review_rank"])
    if replay.duplicated(["series_id", "week_end"]).any():
        raise ValueError("overlap between replay batches")
    replay["threshold"] = threshold
    replay["changed"] = replay.actual.ne(replay.price_close).where(replay.actual.notna())
    report = {
        "status": "local_change_screen_only", "created_at": created.isoformat(),
        "training_csv": training.csv_sha256, "training_manifest": training.manifest_sha256,
        "reference_predictions": digest, "inference_csv": recent.csv_sha256,
        "inference_manifest": recent.manifest_sha256,
        "trained_through": str(model.trained_through.date()), "training_count": model.train_n,
        "parameters": watch.PARAMETERS, "threshold": threshold,
        "threshold_selection": "maximum 2025 validation F1, preferring higher thresholds on ties",
        "score": "sum of up and down model scores, uncalibrated, no price adjustment",
        "direction": {"1": "up", "-1": "down", "0": "tied"},
        "top_k": "independent of alerts, ranked within each week, ties by series_id",
        "pending": {"n": len(pending), "alerts": int(pending.alert.sum()),
                    "origin": str(pending.week_end.iloc[0].date()) if len(pending) else None,
                    "target": str(pending.target_date.iloc[0].date()) if len(pending) else None},
        "versions": {k: version(k) for k in ("numpy", "pandas", "scikit-learn")},
        "periods": results,
    }
    sources = [Path(__file__), ROOT / "scripts/evaluate_weekly_challengers.py",
               *(Path(wc.__file__).with_name(f"{name}.py") for name in
                 ("weekly_change", "weekly_challengers", "weekly_direction", "dataset"))]
    report["code_sha256"] = {p.name: sha256(p.read_bytes()) for p in sources}
    output.mkdir(parents=True, exist_ok=False)
    for name, table in [("replay", replay), ("pending", pending)]:
        table.to_csv(output / f"{name}.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    report["artifacts"] = {p.name: sha256(p.read_bytes()) for p in sorted(output.glob("*.csv"))}
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(output / "report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inference", type=Path, default=RECENT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.inference, args.output)
