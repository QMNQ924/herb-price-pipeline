"""Replay the frozen monthly comparison with exact month-end quotes."""
from __future__ import annotations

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
from herb_price_pipeline.training import monthly_peers as mp  # noqa: E402

EARLY = ROOT / "data/features/20261104T073631888000Z/manifest.json"
LATE = ROOT / "data/features/20261229T173112061483Z/manifest.json"
CALENDAR = ROOT / "data/monthly_validation/20261226-baselines"
END = "2026-11"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verified(path, expected):
    content = path.read_bytes()
    if sha256(content).hexdigest() != expected:
        raise ValueError(f"input digest mismatch for {path.name}")
    return pd.read_csv(BytesIO(content), keep_default_na=False, float_precision="round_trip")


def read_daily():
    pieces = []
    for source, start, end in [(EARLY, "2020-01-01", "2024-12-31"), (LATE, "2025-01-01", "2026-11-30")]:
        manifest = json.loads(source.read_bytes())
        for item in manifest["inputs"]:
            if item["role"] != "price_csv":
                continue
            path = (ROOT / item["path"]).resolve()
            if item["path_base"] != "project_root" or not path.is_relative_to(ROOT / "data/processed"):
                raise ValueError("unexpected daily evidence path")
            prices = verified(path, item["sha256"])
            pieces.append(prices.loc[prices.quote_date.between(start, end), mp.IDENTITY + ["quote_date", "price"]])
    return pd.concat(pieces, ignore_index=True)


def audit(panel, calendar):
    core = calendar.loc[calendar.complete_month.eq(True)].copy()
    core["month"] = pd.PeriodIndex(core.month, freq="M")
    key = [*mp.IDENTITY, "month"]
    current = panel[panel.series_id.isin(core.series_id)]
    checked = core.merge(current, on=key, how="outer", validate="1:1")
    error = (checked.price_mean_x - checked.price_mean_y).abs()
    if not np.isfinite(error).all() or error.max() > mp.TOLERANCE or core.series_id.nunique() != 8:
        raise ValueError("monthly panel differs from the frozen calendar")
    return dict(months=len(core), max_mean_difference=float(error.max()))


def compare_period(rows):
    result = mp.summary(rows)
    result["by_horizon"] = {str(h): mp.summary(group) for h, group in rows.groupby("horizon")}
    errors = (rows.actual - rows.baseline).abs() - (rows.actual - rows.prediction).abs()
    group = errors.groupby(rows.month).agg(["sum", "size"]).sort_index()
    n = len(group)
    # Block all series and overlapping 1/2/3-month labels at an origin together.
    rng = np.random.default_rng(312)
    starts = rng.integers(n, size=(10000, (n + 2) // 3, 1))
    indices = ((starts + np.arange(3)) % n).reshape(len(starts), -1)[:, :n]
    simulations = group["sum"].to_numpy()[indices].sum(axis=1) / group["size"].to_numpy()[indices].sum(axis=1)
    result["block_mae_gain_interval"] = np.quantile(simulations, [.025, .975]).tolist()
    result["by_herb_saved"] = {k: float(v) for k, v in errors.groupby(rows.herb).sum().items()}
    result["sensitivity"] = mp.summary(rows, "sensitivity")
    return result


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def current_panel(batch, last):
    daily = []
    for item in batch.manifest["inputs"]:
        if item["role"] == "price_csv":
            path = (ROOT / item["path"]).resolve()
            if item["path_base"] != "project_root" or not path.is_relative_to(ROOT / "data/processed"):
                raise ValueError("unexpected daily evidence path")
            daily.append(verified(path, item["sha256"]))
    if not daily:
        raise ValueError("missing daily quotes")
    return mp.build_panel(pd.concat(daily, ignore_index=True), str(last))


def issue_local(inference, out):
    """Use the latest completed month from a new snapshot without model selection."""
    from herb_price_pipeline.training.dataset import load_dataset

    batch = load_dataset(inference, allow_inference=True)
    now = datetime.now(timezone(timedelta(hours=8)))
    built = pd.Timestamp(batch.manifest["built_at"])
    if batch.manifest.get("purpose") != "inference" or built > now:
        raise ValueError("expected a captured inference batch")
    last = pd.Period(built.tz_convert("Asia/Shanghai").date(), freq="M") - 1
    model = mp.forecast(current_panel(batch, last))
    meta = json.loads((CALENDAR / "manifest.json").read_bytes())
    calendar = verified(CALENDAR / "calendar.csv", meta["sha256"]["calendar.csv"])
    identities = calendar[mp.IDENTITY].drop_duplicates()
    current = model[model.month.eq(last)][mp.IDENTITY]
    if len(current.merge(identities, validate="1:1")) != len(identities) or len(identities) != 8:
        raise ValueError("missing or changed core series in the closing month")
    future = mp.pending_rows(model, identities.series_id, last, now)
    if future.empty:
        raise ValueError("no future targets for this archived origin")
    out.mkdir(parents=True, exist_ok=False)
    future.to_csv(out / "pending.csv", index=False)
    save(out / "report.json", dict(created_at=now.isoformat(), purpose="unissued_local_candidates",
                                    rule=mp.FROZEN, pending_n=len(future), inference_manifest=batch.manifest_sha256,
                                    model_sha256=digest(Path(mp.__file__)),
                                    artifacts={"pending.csv": digest(out / "pending.csv")}))
    print(out / "report.json")


def run(out):
    sources = [EARLY, LATE, CALENDAR / "manifest.json", Path(__file__), Path(mp.__file__)]
    hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in sources}
    calendar = verified(CALENDAR / "calendar.csv", json.loads(sources[2].read_bytes())["sha256"]["calendar.csv"])
    daily = read_daily()
    focus = calendar.series_id.unique()
    development = mp.build_panel(daily, "2025-12")
    ranking = mp.rank_development(development, focus)
    rule = tuple(ranking.iloc[0, :4])
    if rule != mp.FROZEN or ranking.worst.iloc[0] <= 0:
        raise ValueError("development cohort did not reproduce the frozen rule")
    out.mkdir(exist_ok=False, parents=True)
    ranking.to_csv(out / "development.csv", index=False)
    save(out / "selection.json", {"cutoff": "2025-12", "rule": rule, "sensitivity": mp.ALTERNATIVE,
                                  "ranking": digest(out / "development.csv"), "inputs": hashes})
    sealed = digest(out / "selection.json")

    panel = mp.build_panel(daily, END)
    calibration = audit(panel, calendar)
    model = mp.forecast(panel)
    history = mp.paired(model)
    history["core"] = history.series_id.isin(focus)
    if [int((history.core & history.month.dt.year.eq(y)).sum()) for y in (2025, 2026)] != [240, 216]:
        raise ValueError("monthly comparison cohort changed")
    old = mp.forecast(development)
    pd.testing.assert_frame_equal(old.reset_index(drop=True),
                                  model[model.month.dt.year.le(2025)].reset_index(drop=True), check_exact=True)
    history.to_csv(out / "replay.csv", index=False)
    periods = {}
    for y, part in history.groupby(history.month.dt.year):
        core = part[part.core]
        periods[str(y)] = dict(core=compare_period(core), others=mp.summary(part[~part.core]), all=mp.summary(part))
    continuous = mp.paired(model, same_year=False)
    continuous = continuous[continuous.series_id.isin(focus)]
    target_year = {str(y): mp.summary(part) for y, part in continuous.groupby(continuous.target_month.dt.year)}
    now = datetime.now(timezone(timedelta(hours=8)))
    last = pd.Period(END, freq="M")
    future = mp.pending_rows(model, focus, last, now)
    if not future.empty:
        future.to_csv(out / "pending.csv", index=False)
    if hashes != {p.relative_to(ROOT).as_posix(): digest(p) for p in sources} or digest(out / "selection.json") != sealed:
        raise ValueError("inputs changed during replay")
    report = dict(created_at=now.isoformat(), source_periods=["2020-01/2024-12", "2025-01/2026-11"],
                  purpose="local_retrospective", versions={k: version(k) for k in ("numpy", "pandas")},
                  audit=calibration, rule=rule, comparison="same-year origin and target",
                  by_year=periods, including_cross_year_by_target=target_year,
                  pending_n=len(future), rows=len(history), input_hashes=hashes,
                  artifacts={p.name: digest(p) for p in sorted(out.iterdir())})
    save(out / "report.json", report)
    print(out / "report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--inference", type=Path, help="issue local candidates from a later validated snapshot only")
    args = parser.parse_args()
    if args.inference:
        issue_local(args.inference, args.output)
    else:
        run(args.output)
