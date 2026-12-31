"""Score previously saved change watches and monthly trials, using complete dates only."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from herb_price_pipeline.training import monthly_peers as mp, weekly_change as watch  # noqa: E402
from herb_price_pipeline.training import weekly_challengers as wc  # noqa: E402
from herb_price_pipeline.training.dataset import load_dataset  # noqa: E402
from scripts.evaluate_monthly_peers import current_panel, digest, save, verified  # noqa: E402


def read_trial(folder):
    content = (folder / "report.json").read_bytes()
    report = json.loads(content)
    records = verified(folder / "pending.csv", report["artifacts"]["pending.csv"])
    if records.empty:
        raise ValueError("no unissued forecasts in selected batch")
    return records, report, sha256(content).hexdigest()


def score_watch(folder, dates, cutoff):
    rows, report, ref = read_trial(folder)
    if report["status"] != "local_change_screen_only":
        raise ValueError("unexpected watch report")
    created = pd.Timestamp(report["created_at"]).tz_convert("Asia/Shanghai").tz_localize(None).normalize()
    for key in ("week_end", "target_date"):
        rows[key] = pd.to_datetime(rows[key], format="%Y-%m-%d")
    if (not rows.week_end.dt.dayofweek.eq(6).all() or not rows.week_end.lt(created).all()
            or not rows.target_date.gt(created).all()
            or not (rows.target_date - rows.week_end).dt.days.eq(7).all()):
        raise ValueError("late watch or invalid horizon")
    expected = watch.rank_watch(rows, report["threshold"])
    if not expected.review_rank.equals(rows.review_rank) or not expected.alert.equals(rows.alert):
        raise ValueError("watch rank or threshold mismatch")
    rows["actual"] = wc.exact_price(rows, "target_date", dates).where(rows.target_date.lt(cutoff))
    rows["score_status"] = "observed"
    rows.loc[rows.actual.isna(), "score_status"] = "missing"
    rows.loc[rows.target_date.ge(cutoff), "score_status"] = "unexpired"
    return rows, dict(report_sha256=ref, counts=rows.score_status.value_counts().to_dict(),
                      results=watch.metrics(rows) if rows.actual.notna().any() else None)


def score_monthly(folder, batch, cutoff):
    rows, report, ref = read_trial(folder)
    if tuple(report["rule"]) != mp.FROZEN or not rows.created_at.eq(report["created_at"]).all():
        raise ValueError("unexpected monthly trial")
    for field in ("month", "target_month"):
        rows[field] = pd.PeriodIndex(rows[field], freq="M")
    last = cutoff.to_period("M") - 1
    panel = current_panel(batch, last)
    paired = mp.score_unissued(rows, panel, last)
    observed = paired[paired.score_status.eq("observed")]
    return paired, dict(report_sha256=ref, counts=paired.score_status.value_counts().to_dict(),
                        results=mp.summary(observed) if len(observed) else None)


def run(weekly, monthly, inference, output):
    batch = load_dataset(inference, allow_inference=True)
    built = pd.Timestamp(batch.manifest["built_at"])
    if batch.manifest.get("purpose") != "inference" or built > datetime.now(timezone.utc):
        raise ValueError("expected a captured inference batch")
    cutoff = built.tz_convert("Asia/Shanghai").tz_localize(None).normalize()
    alerts, watch_report = score_watch(weekly, wc.sunday_quotes(batch, ROOT), cutoff)
    pairs, monthly_report = score_monthly(monthly, batch, cutoff)
    output.mkdir(parents=True, exist_ok=False)
    alerts.to_csv(output / "watch.csv", index=False)
    pairs.to_csv(output / "monthly.csv", index=False)
    save(output / "scores.json", dict(inference_manifest=batch.manifest_sha256, cutoff_exclusive=str(cutoff.date()),
                                      watch=watch_report, monthly=monthly_report,
                                      artifacts={p.name: digest(p) for p in sorted(output.glob("*.csv"))}))
    print(output / "scores.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("weekly", "monthly", "inference", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    run(**vars(parser.parse_args()))
