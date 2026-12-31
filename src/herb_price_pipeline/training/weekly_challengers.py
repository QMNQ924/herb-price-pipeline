"""Local weekly challengers, with exact-date scoring independent of issuance."""

from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .dataset import Dataset, IDENTITIES, sha256
from .metrics import score
from .weekly_direction import DirectionModel, weekly_inputs
from .weekly_follow import follow_four


def sunday_quotes(batch: Dataset, root: Path) -> pd.Series:
    """Index the observed closing dates. A W-SUN label alone does not prove a Sunday quote."""
    quotes = []
    for item in batch.manifest["inputs"]:
        if item["role"] != "price_csv":
            continue
        path = (root / item["path"]).resolve()
        if item["path_base"] != "project_root" or not path.is_relative_to(root.resolve()):
            raise ValueError("unexpected quote path")
        raw = path.read_bytes()
        if sha256(raw) != item["sha256"]:
            raise ValueError("daily price hash mismatch")
        chunk = pd.read_csv(BytesIO(raw), usecols=[*IDENTITIES, "source", "unit", "unit_status", "quote_date", "price"],
                            parse_dates=["quote_date"], keep_default_na=False)
        if (not chunk.source.eq("zyctd").all() or not chunk.unit.eq("").all()
                or not chunk.unit_status.eq("unknown").all()):
            raise ValueError("unexpected price source or unit contract")
        quotes.append(chunk[chunk.quote_date.dt.dayofweek.eq(6)])
    sunday = pd.concat(quotes, ignore_index=True)
    if sunday.duplicated(["series_id", "quote_date"]).any():
        raise ValueError("ambiguous Sunday quote")
    identities = pd.concat([sunday[list(IDENTITIES)], batch.frame[list(IDENTITIES)]]).drop_duplicates()
    if identities.series_id.duplicated().any():
        raise ValueError("inconsistent quote identity")
    return sunday.set_index([*IDENTITIES, "quote_date"]).price


def exact_price(rows: pd.DataFrame, date_column: str, prices: pd.Series) -> pd.Series:
    keys = pd.MultiIndex.from_frame(rows[[*IDENTITIES, date_column]])
    return pd.Series(prices.reindex(keys).to_numpy(), index=rows.index)


def predictions(frame: pd.DataFrame, model: DirectionModel, since: pd.Timestamp):
    """Return predictions before attaching any available labels."""
    if model.horizon != 1:
        raise ValueError("directional model must be trained for one week")
    inputs, ready = weekly_inputs(frame, model.markets)
    rows = frame.loc[ready & frame.week_end.ge(since)]
    one = model.forecast(rows, inputs)
    one["model"] = "direction_1w"
    four = rows[[*IDENTITIES, "week_end", "price_close"]].copy()
    four["target_date"] = four.week_end + pd.Timedelta(weeks=4)
    four["prediction"] = follow_four(frame).loc[rows.index, "prediction"]
    four["model"] = "follow_4w"
    return {1: one, 4: four}


def attach_sundays(rows, prices):
    data = rows.copy()
    current = exact_price(data, "week_end", prices)
    if (current.notna() & current.ne(data.price_close)).any():
        raise ValueError("weekly close differs from observed origin price")
    data["origin_observed"] = current.notna()
    data["actual"] = exact_price(data, "target_date", prices)
    return data


def read_pending(folder: Path) -> pd.DataFrame:
    """Verify sealed local candidates before looking at a later price snapshot."""
    report = json.loads((folder / "report.json").read_bytes())
    raw = (folder / "pending.csv").read_bytes()
    if sha256(raw) != report["artifacts"]["pending.csv"]:
        raise ValueError("pending forecast digest mismatch")
    rows = pd.read_csv(BytesIO(raw), parse_dates=["week_end", "target_date"], float_precision="round_trip")
    issued = pd.Timestamp(report["created_at"]).tz_convert("Asia/Shanghai").tz_localize(None)
    horizons = rows.model.map({"direction_1w": 7, "follow_4w": 28})
    if (rows.empty or rows.duplicated(["series_id", "model", "week_end"]).any()
            or not rows.week_end.dt.dayofweek.eq(6).all()
            or not (rows.target_date - rows.week_end).eq(pd.to_timedelta(horizons, unit="D")).all()
            or not rows.week_end.lt(issued.normalize()).all()
            or not rows.target_date.gt(issued.normalize()).all()
            or not np.isfinite(rows[["price_close", "prediction"]]).all().all()
            or not (rows[["price_close", "prediction"]] > 0).all().all()):
        raise ValueError("invalid or late local candidate")
    return rows


def forward_scores(rows, prices, as_of: pd.Timestamp):
    """Keep the original origin price, even if a later snapshot revises history."""
    table = rows.copy()
    observed = exact_price(rows, "target_date", prices)
    table["actual"] = observed.where(rows.target_date.lt(as_of.normalize()))
    stats = {}
    for name, part in table.groupby("model"):
        matured = part.target_date.lt(as_of.normalize())
        stats[name] = {
            "unexpired": int((~matured).sum()), "missing": int((matured & part.actual.isna()).sum()),
            "observed": compare(part[part.actual.notna()]),
        }
    return stats, table


def compare(rows: pd.DataFrame) -> dict:
    """Keep flat observations and whole weeks together, including in the bootstrap."""
    actual, current, pred = rows.actual, rows.price_close, rows.prediction
    if rows.duplicated(["series_id", "week_end"]).any():
        raise ValueError("expected paired forecasts for a single horizon")
    delta = (actual - current).abs() - (actual - pred).abs()
    result = {
        "last_quote": score(actual, current, current),
        "challenger": score(actual, pred, current),
        "last_quote_exact": int(actual.eq(current).sum()),
        "challenger_exact": int(actual.eq(pred).sum()),
        "direction_correct": int(np.sign(pred - current).eq(np.sign(actual - current)).sum()),
        "changed_direction_correct": int(((pred - current) * (actual - current)).gt(0).sum()),
        "adjusted": int(pred.ne(current).sum()),
        "wins": int(delta.gt(0).sum()), "losses": int(delta.lt(0).sum()),
        "flat_total_error": float(delta[actual.eq(current)].abs().sum()),
    }
    if rows.empty:
        return result
    weekly = delta.groupby(rows.week_end).agg(["sum", "size"]).sort_index()
    result.update(
        first_origin=str(rows.week_end.min().date()), last_origin=str(rows.week_end.max().date()),
        last_target=str(rows.target_date.max().date()),
        weeks=int(len(weekly)), adjusted_weeks=int(rows.loc[pred.ne(current), "week_end"].nunique()),
        total_error_saved=float(delta.sum()),
        saved_without_best_week=float(delta.sum() - weekly["sum"].max()),
        saved_without_best_herb=float(delta.sum() - delta.groupby(rows.herb).sum().max()),
    )
    # Descriptive interval only. All markets in an origin week share one sampled index.
    n = len(weekly)
    rng = np.random.default_rng(121)
    starts = rng.integers(n, size=(10000, (n + 3) // 4, 1))
    indices = ((starts + np.arange(4)) % n).reshape(len(starts), -1)[:, :n]
    gain = weekly["sum"].to_numpy()[indices].sum(axis=1)
    count = weekly["size"].to_numpy()[indices].sum(axis=1)
    result["mae_gain_block_interval"] = np.quantile(gain / count, [0.025, 0.975]).tolist()
    return result
