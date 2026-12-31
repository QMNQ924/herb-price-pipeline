"""Price corrections at month end using contemporaneous market evidence."""

from __future__ import annotations

from itertools import product

import numpy as np
import pandas as pd

from .monthly_baseline import IDENTITY, TOLERANCE
from .monthly_models import _identity, _positive, _require


FROZEN = ("herb", "last14", 0.5, "gap")
ALTERNATIVE = ("matched", "last14", 0.5, "move")
HORIZONS = (1, 2, 3)
PEERS = ["month", "herb", "origin", "specification"]


def build_panel(daily: pd.DataFrame, through: str) -> pd.DataFrame:
    """Use full, observed calendar months only. Never carry prices through holes."""
    _require(daily, IDENTITY + ["quote_date", "price"], "daily quotes")
    last = pd.Period(through, freq="M")
    dates = pd.to_datetime(daily.quote_date, format="%Y-%m-%d", errors="raise")
    if dates.dt.tz is not None or not dates.dt.normalize().eq(dates).all():
        raise ValueError("expected unzoned daily observations")
    rows = daily[IDENTITY + ["price"]].assign(date=dates)
    rows = rows.loc[dates.le(last.end_time)].copy()
    if rows.empty or rows.duplicated(["series_id", "date"]).any():
        raise ValueError("empty or duplicate daily observations")
    _identity(rows, "monthly peers")
    if (not rows.source.eq("zyctd").all() or not rows.unit_status.eq("unknown").all()
            or not rows.unit.eq("").all()):
        raise ValueError("unexpected quote source or unit contract")
    for name in ["herb", "market", "origin", "specification"]:
        if rows[name].isna().any() or rows[name].eq("").any():
            raise ValueError(f"missing {name}")
    rows["price"] = pd.to_numeric(rows.price, errors="raise").astype(float)
    _positive(rows.price, "daily price")
    rows = rows.sort_values(["series_id", "date"])
    rows["month"] = rows.date.dt.to_period("M")
    groups = rows.groupby(["series_id", "month"], sort=False)
    monthly = groups.price.agg(baseline="last", price_mean="mean", days="size").reset_index()
    monthly = monthly[monthly.days.eq(monthly.month.dt.days_in_month)].copy()
    if monthly.empty:
        raise ValueError("no complete months")
    identity = rows[IDENTITY].drop_duplicates()
    monthly = monthly.merge(identity, on="series_id", validate="m:1")
    if monthly.duplicated([*PEERS, "market"]).any():
        raise ValueError("duplicate market on matched monthly panel")
    monthly["closing_date"] = monthly.month.dt.to_timestamp("M")
    index = rows.set_index(["series_id", "date"]).price
    for days in (7, 14):
        keys = pd.MultiIndex.from_arrays([monthly.series_id, monthly.closing_date - pd.Timedelta(days, "D")])
        monthly[f"last{days}"] = np.log(monthly.baseline / index.reindex(keys).to_numpy())
    return monthly


def _lookup(panel, column, lag):
    keys = pd.MultiIndex.from_arrays([panel.series_id, panel.month - lag])
    values = panel.set_index(["series_id", "month"])[column]
    return pd.Series(values.reindex(keys).to_numpy(), index=panel.index)


def signals(panel):
    """Peer moves may cross specifications only as relative returns, never as prices."""
    matched = panel.groupby(PEERS)
    data = pd.DataFrame(index=panel.index)
    data["market_count"] = matched.market.transform("size")
    data["matched_price"] = matched.baseline.transform("median")
    local = {
        "last7": panel.last7, "last14": panel.last14,
        "within": np.log(panel.baseline / panel.price_mean),
        **{f"prior{n}": np.log(panel.baseline / _lookup(panel, "baseline", n)) for n in (1, 2, 3)},
    }
    for name, movement in local.items():
        data[name] = movement
        for group, columns in (("herb", ["month", "herb"]), ("matched", PEERS)):
            by = [panel[key] for key in columns]
            data[f"{group}_{name}_move"] = movement.groupby(by).transform("median")
            data[f"{group}_{name}_vote"] = np.sign(movement).groupby(by).transform("mean")
    return data


def correction(panel, evidence, rule=FROZEN):
    group, name, limit, mode = rule
    vote = evidence[f"{group}_{name}_vote"]
    move = evidence[f"{group}_{name}_move"]
    use = (vote.abs().ge(limit) & evidence.market_count.ge(2) & (move * vote).gt(0))
    if mode == "gap":
        use &= ((evidence.matched_price - panel.baseline) * vote).gt(0)
    elif mode == "local":
        use &= (evidence[name] * vote).gt(0)
    elif mode == "lag":
        use &= ((move - evidence[name]) * vote).gt(0)
    elif mode == "consensus":
        use &= (evidence.matched_prior1_move * evidence.herb_last14_move).gt(0)
    elif mode != "move":
        raise ValueError("unknown price correction")
    return panel.baseline * move.where(use, 0.0).clip(-0.12, 0.12) * 0.25


def forecast(panel):
    """Compute values for every valid origin before inspecting the target calendar."""
    evidence = signals(panel)
    result = panel.copy()
    result["prediction"] = panel.baseline + correction(panel, evidence)
    result["sensitivity"] = panel.baseline + correction(panel, evidence, ALTERNATIVE)
    result["move"] = evidence.herb_last14_move
    result["vote"] = evidence.herb_last14_vote
    result["matched_price"] = evidence.matched_price
    result["market_count"] = evidence.market_count
    return result


def paired(panel, *, same_year=True):
    """The estimand is a target month's mean, the baseline is the last daily quote."""
    output = []
    for horizon in HORIZONS:
        actual = _lookup(panel, "price_mean", -horizon)
        target = panel.month + horizon
        valid = actual.notna()
        if same_year:
            valid &= panel.month.dt.year.eq(target.dt.year)
        part = panel.loc[valid].copy()
        part["actual"] = actual.loc[valid]
        part["target_month"] = target.loc[valid]
        part["horizon"] = horizon
        output.append(part)
    return pd.concat(output).sort_values(["month", "series_id", "horizon"])


def pending_rows(model, focus, last, created):
    """Use only genuinely future months. Decline a partial origin cohort."""
    current = pd.Period(created.date(), freq="M")
    pending = model[model.month.eq(last) & model.series_id.isin(focus)]
    if (len(pending) != len(focus) or pending.series_id.duplicated().any()
            or last >= current or not pending.closing_date.eq(last.to_timestamp("M")).all()):
        raise ValueError("no complete forecast origin")
    future = [pending.assign(horizon=h, target_month=last + h, status="unissued", created_at=created.isoformat())
              for h in HORIZONS if last + h > current]
    return pd.concat(future, ignore_index=True) if future else pd.DataFrame()


def score_unissued(rows, panel, observed_through):
    """A later calendar supplies outcomes only. Never recompute the origin price or signal."""
    keys = [*IDENTITY, "target_month"]
    if (rows.duplicated(keys + ["month"]).any() or not rows.horizon.isin(HORIZONS).all()
            or not rows.status.eq("unissued").all()):
        raise ValueError("invalid monthly candidates")
    for h, part in rows.groupby("horizon"):
        if not (part.month + h).eq(part.target_month).all():
            raise ValueError("invalid target month")
    created = pd.to_datetime(rows.created_at, utc=True).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    if not (rows.month.lt(created.dt.to_period("M")) & rows.target_month.gt(created.dt.to_period("M"))).all():
        raise ValueError("invalid candidate issue date")
    actuals = panel[panel.month.le(observed_through)][[*IDENTITY, "month", "price_mean"]].rename(
        columns={"month": "target_month", "price_mean": "actual"})
    result = rows.merge(actuals, on=keys, how="left", validate="m:1")
    result["score_status"] = np.select(
        [result.target_month.gt(observed_through), result.actual.isna()], ["unexpired", "missing"], "observed")
    return result


def rank_development(panel, focus):
    """Rank by worst MAE reduction over historical and validation cohorts."""
    if panel.month.max() > pd.Period("2025-12", "M"):
        raise ValueError("model selection limited to 2020-2025")
    evidence = signals(panel)
    pairs = paired(panel)
    now = pairs.baseline.to_numpy()
    actual = pairs.actual.to_numpy()
    base = np.abs(actual - now)
    year = pairs.month.dt.year.to_numpy()
    keys = [pairs.series_id.isin(focus).to_numpy(), year]
    by_year = pd.Series(base).groupby(keys).sum()
    if (len(by_year) != 12 or by_year.le(0).any() or set(year) != set(range(2020, 2026))):
        raise ValueError("expected six years of usable errors for both cohorts")
    options = product(("matched", "herb"), ("last7", "last14", "within", "prior1", "prior2", "prior3"),
                      (0.5, 0.75, 1.0), ("move", "local", "gap", "lag", "consensus"))
    ranking = []
    for rule in options:
        delta = correction(panel, evidence, rule).reindex(pairs.index).to_numpy()
        gains = pd.Series(base - np.abs(actual - now - delta)).groupby(keys).sum()
        rates = (100 * gains / by_year).unstack()
        scores = [float(rates.loc[k, :2024].mean()) for k in (True, False)]
        scores.extend(float(rates.loc[k, 2025]) for k in (True, False))
        ranking.append((*rule, *scores, min(scores)))
    return pd.DataFrame(ranking, columns=[
        "group", "movement", "threshold", "mode", "history_focus", "history_others",
        "validation_focus", "validation_others", "worst",
    ]).sort_values("worst", ascending=False, kind="stable")


def summary(rows, prediction="prediction"):
    actual, baseline, pred = rows.actual, rows.baseline, rows[prediction]
    if rows.empty or not np.isfinite(rows[["actual", "baseline", prediction]]).all().all():
        raise ValueError("expected complete paired observations")
    base = (actual - baseline).abs()
    error = (actual - pred).abs()
    gain = base - error
    changed, adjusted = base.gt(TOLERANCE), (pred - baseline).abs().gt(TOLERANCE)
    by_month = gain.groupby(rows.month).sum()
    by_herb = gain.groupby(rows.herb).sum()
    return dict(n=len(rows), series=int(rows.series_id.nunique()), baseline_mae=float(base.mean()),
                mae=float(error.mean()), reduction_pct=float(100 * gain.sum() / base.sum()) if base.sum() else None,
                changed=int(changed.sum()), changed_mae=float(error[changed].mean()) if changed.any() else None,
                baseline_changed_mae=float(base[changed].mean()) if changed.any() else None,
                flat_mae=float(error[~changed].mean()) if (~changed).any() else None,
                adjusted=int(adjusted.sum()), wins=int(gain.gt(TOLERANCE).sum()),
                losses=int(gain.lt(-TOLERANCE).sum()), adjusted_origins=int(rows.month[adjusted].nunique()),
                saved=float(gain.sum()), without_best_origin=float(gain.sum() - by_month.max()),
                without_best_herb=float(gain.sum() - by_herb.max()))
