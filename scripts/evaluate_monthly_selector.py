"""Replay a frozen monthly calendar and save local, unissued future candidates."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from herb_price_pipeline.training import monthly_selector as ms  # noqa: E402


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_calendar(folder):
    manifest = (folder / "manifest.json").read_bytes()
    data = (folder / "calendar.csv").read_bytes()
    if sha256(data).hexdigest() != json.loads(manifest)["sha256"]["calendar.csv"]:
        raise ValueError("calendar digest mismatch")
    calendar = pd.read_csv(BytesIO(data), keep_default_na=False, float_precision="round_trip")
    if calendar.series_id.nunique() != 8 or calendar.herb.nunique() != 8:
        raise ValueError("expected the frozen eight distinct herb series")
    return calendar, dict(calendar=sha256(data).hexdigest(), manifest=sha256(manifest).hexdigest())


def audit_reference(folder, archive, chosen, classic):
    """Match refitted predictions to the two older sealed study outputs."""
    meta = json.loads((folder / "manifest.json").read_bytes())
    old = (archive / "manifest.json").read_bytes()
    if sha256(old).hexdigest() != meta["classic_hash"]:
        raise ValueError("reference batch mismatch")

    def read(path, hashes):
        data = path.read_bytes()
        if sha256(data).hexdigest() != hashes[path.name]:
            raise ValueError(f"reference digest mismatch for {path.name}")
        return pd.read_csv(BytesIO(data))

    archived = read(archive / "predictions.csv", json.loads(old)["artifacts_sha256"])
    archived = archived[archived.model == "arima"]
    if set(archived.candidate_id) != {"arima_110"}:
        raise ValueError("unexpected reference model")
    extension = read(folder / "validation_predictions.csv", meta["sha256"])
    forecasts = read(folder / "predictions.csv", meta["sha256"])
    rename = {"horizon_months": "horizon", "origin_price": "baseline"}
    validation = pd.concat([archived[archived.split == "validation"],
                            extension[extension.candidate_id == "arima_110"]]).rename(columns=rename)
    test = pd.concat([archived[archived.split == "test"].rename(columns=rename),
                      forecasts[forecasts.model == "frozen_arima"].rename(columns={
                          "code": "series_id", "origin": "origin_month", "target": "target_month",
                          "h": "horizon", "base": "baseline"})])
    keys = ["series_id", "origin_month", "target_month", "horizon"]
    for fresh, frozen in [(chosen, validation), (classic, test)]:
        joined = fresh.merge(frozen, how="outer", on=keys, validate="1:1")
        for name in ("baseline", "actual"):
            if not np.allclose(joined[name + "_x"], joined[name + "_y"], rtol=0, atol=ms.TOLERANCE):
                raise ValueError(f"reference {name} differs")
    delta = (joined.prediction_x - joined.prediction_y).abs()
    if not np.isfinite(delta).all() or delta.max() > ms.TOLERANCE:
        raise ValueError("ARIMA replay differs from archived predictions")
    return validation, dict(classic_manifest_sha256=meta["classic_hash"],
                            matched_rows=len(joined), max_prediction_difference=float(delta.max()))


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def save(path, frame):
    frame.to_csv(path, index=False, encoding="utf-8-sig", float_format="%.17g")


def read_daily(feature):
    manifest = feature.read_bytes()
    entry, = [e for e in json.loads(manifest)["inputs"] if e["role"] == "price_csv"
              and e["run_id"] == "20261229T172241613068Z"]
    path = (ROOT / entry["path"]).resolve()
    if entry["path_base"] != "project_root" or not path.is_relative_to(ROOT / "data/processed"):
        raise ValueError("invalid daily evidence path")
    data = path.read_bytes()
    if sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("daily digest mismatch")
    return pd.read_csv(BytesIO(data), keep_default_na=False), dict(
        run_id=entry["run_id"], prices=entry["sha256"], feature_manifest=sha256(manifest).hexdigest())


def run(folder, archive, feature, out):
    folder, out = Path(folder).resolve(), Path(out).resolve()
    if out.is_relative_to(folder) or out.is_relative_to(archive.resolve()):
        raise ValueError("output must stay outside the input archive")
    calendar, source_hashes = read_calendar(folder)
    code = [Path(__file__), Path(ms.__file__)]
    code += [code[-1].with_name(name) for name in ("monthly_baseline.py", "monthly_models.py")]
    code_hashes = {p.name: digest(p) for p in code}
    validation_calendar = calendar[calendar.month <= "2025-12"].copy()
    choices, scores, chosen = ms.select(validation_calendar)
    daily, daily_hashes = read_daily(feature)
    early = ms.daily_closes(validation_calendar[validation_calendar.month >= "2025-01"], daily)
    validation_close = ms.with_close(chosen, early)
    daily_choices, daily_scores = ms.select_close(validation_close)
    out.mkdir(parents=True, exist_ok=False)
    write(out / "choices.json", choices)
    write(out / "choices_close.json", daily_choices)
    save(out / "validation_scores.csv", scores)
    save(out / "validation_scores_close.csv", daily_scores)
    decisions = [out / "choices.json", out / "choices_close.json"]
    lock = [digest(path) for path in decisions]

    replay = ms.replay(calendar, choices)
    # The previous monthly study's fixed reference. It cannot change the choices above.
    reference = {h: ("arima_110", 1.) for h in ms.HORIZONS}
    classic = ms.replay(calendar, reference)
    pairs = ["series_id", "origin_month", "target_month", "horizon", "baseline", "actual"]
    if not replay[pairs].equals(classic[pairs]) or len(replay) != 216 or len(chosen) != 240:
        raise ValueError("monthly replay coverage mismatch")
    if [digest(path) for path in decisions] != lock:
        raise ValueError("model selection changed after validation")
    prior_validation, audit = audit_reference(folder, archive, chosen, classic)

    replay["reference_arima"] = classic.prediction
    closes = ms.daily_closes(calendar[calendar.month >= "2025-01"], daily)
    close_fit = ms.predict_close(validation_close, daily_choices)
    close_eval = ms.predict_close(ms.with_close(replay, closes), daily_choices)
    save(out / "closing_evidence.csv", closes)
    save(out / "validation_close.csv", close_fit)
    save(out / "replay_close.csv", close_eval)
    save(out / "validation_selected.csv", chosen)
    save(out / "replay.csv", replay)
    summary, by_series = [], []
    for period, frame in (("validation_2025", chosen), ("replay_2026", replay),
                          ("reference_2025", prior_validation), ("reference_2026", classic),
                          ("close_validation_2025", close_fit), ("close_replay_2026", close_eval)):
        benchmark = "month_end_quote" if period.startswith("close_") else "monthly_mean"
        for horizon, part in [("all", frame), *frame.groupby("horizon")]:
            summary.append(dict(period=period, horizon=horizon, benchmark=benchmark, **ms.metrics(part)))
            for sid, group in part.groupby("series_id"):
                by_series.append(dict(period=period, horizon=horizon, series_id=sid, benchmark=benchmark,
                                      herb=group.herb.iloc[0], **ms.metrics(group)))
    save(out / "by_series.csv", pd.DataFrame(by_series))
    save(out / "metrics.csv", pd.DataFrame(summary))

    now = datetime.now(timezone(timedelta(hours=8)))
    future = ms.pending(calendar, choices, now.date())
    if not future.empty:
        if not (future.target_month > now.strftime("%Y-%m")).all():
            raise ValueError("late forecast")
        future = future.assign(generated_at=now.isoformat(), status="local_unscored")
        save(out / "unscored.csv", future)
        save(out / "unscored_close.csv", ms.predict_close(ms.with_close(future, closes), daily_choices))
    if (source_hashes != read_calendar(folder)[1] or code_hashes != {p.name: digest(p) for p in code}
            or daily_hashes != read_daily(feature)[1]):
        raise ValueError("input or source changed during evaluation")
    manifest = dict(created_at=now.isoformat(), calendar_end="2026-11",
                    input_sha256=source_hashes, code_sha256=code_hashes, reference_audit=audit,
                    runtime={k: version(k) for k in ("numpy", "pandas", "scipy", "statsmodels")},
                    validation_end="2025-12", criterion="2025 pooled MAE per horizon, then lower weight and name",
                    annual_partitions="both origin and target inside the same year",
                    protocol="expanding refit through origin, incomplete prices kept missing",
                    baseline="last complete monthly mean or exact closing quote, as indicated by benchmark",
                    momentum="base + weight * (base - previous)",
                    close_grid=ms.CLOSE_GRID, close_choices=daily_choices, daily_sha256=daily_hashes,
                    daily_months=len(closes), days=int(closes.days.sum()), max_mean_diff=float(closes.mean_diff.max()),
                    close_correction="closing price + factor * (closing price - price 14 days earlier or monthly mean)",
                    change_definition="absolute target minus the indicated benchmark exceeds tolerance",
                    reference="previous ARIMA(1,1,0) at every horizon", choices=choices,
                    grid=ms.GRID, arima_orders=ms.ORDERS, price_unit="unknown", tolerance=ms.TOLERANCE,
                    retrospective=True, previously_examined_2026=True, unscored_count=len(future),
                    summary=summary, artifacts_sha256={p.name: digest(p) for p in sorted(out.iterdir())})
    write(out / "manifest.json", manifest)
    print(json.dumps(dict(output=str(out), choices=choices, unscored=len(future), summary=summary),
                     ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar-dir", type=Path, default=ROOT / "data/monthly_validation/20261226-baselines")
    parser.add_argument("--reference-dir", type=Path, default=ROOT / "data/monthly_lstm/20261110-verified")
    parser.add_argument("--feature-manifest", type=Path,
                        default=ROOT / "data/features/20261229T173112061483Z/manifest.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.calendar_dir, args.reference_dir, args.feature_manifest, args.output)
