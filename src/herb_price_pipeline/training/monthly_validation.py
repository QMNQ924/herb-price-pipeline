"""Paired rolling and fixed-fit calendar comparisons; no interpolation or re-dating."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import monthly_fusion as mf, monthly_hurdle as mh

KEY = ["code", "origin", "target", "h"]
CUTOFF = "2025-12"
BJ = timezone(timedelta(hours=8))


def frozen_masks(rows, h):
    return mh.masks(rows, CUTOFF, h)


def validate(rows, *, future=False):
    if rows.empty or rows.duplicated(KEY + ["model"]).any():
        raise ValueError("missing or duplicate forecast")
    fields = ["base", "prediction"] + ([] if future else ["actual"])
    if not (np.isfinite(rows[fields]) & (rows[fields] > 0)).all().all():
        raise ValueError("invalid price")
    if rows[KEY + ["model", "group", "herb"]].isna().any().any() or not rows.h.isin([1, 2, 3]).all():
        raise ValueError("invalid forecast key")
    if rows[["code", "group", "herb"]].drop_duplicates().code.duplicated().any():
        raise ValueError("different series identity")
    for (origin, h), part in rows.groupby(["origin", "h"]):
        if not part.target.eq(str(pd.Period(origin, "M") + h)).all():
            raise ValueError("shifted forecast")
    for _, g in rows.groupby("group"):
        counts = g.groupby(KEY).model.nunique()
        if not counts.eq(g.model.nunique()).all():
            raise ValueError("unpaired forecasts")
    for month, col in [("origin", "base")] + ([] if future else [("target", "actual")]):
        prices = rows.groupby(["code", month])[col]
        if (prices.max() - prices.min() > 1e-7).any():
            raise ValueError("inconsistent " + col)


def common_targets(rows):
    validate(rows)
    if set(rows.h) != {1, 2, 3}:
        raise ValueError("missing horizon")
    keep = rows.groupby(["code", "target"]).h.transform("nunique") == 3
    common = rows[keep].copy()
    if common.empty or common.code.nunique() != rows.code.nunique():
        raise ValueError("missing common target prices")
    return common


def summarize(rows, extra=()):
    validate(rows)
    result = []
    keys = ["group", "h", *extra]
    for value, block in rows.groupby(keys):
        ref = block[block.model == "last_value"]
        baseline = mf.metrics(ref)
        for model, g in block.groupby("model"):
            stats = mf.metrics(g)
            result.append(dict(zip(keys, value), model=model, **stats,
                               delta_mape=stats["mape"]-baseline["mape"],
                               delta_da=stats["da"]-baseline["da"],
                               target_start=g.target.min(), target_end=g.target.max()))
    return pd.DataFrame(result)


def follow_up(issued, complete, today):
    validate(issued, future=True)
    local = []
    for stamp, origin, target in issued[["issued", "origin", "target"]].itertuples(index=False, name=None):
        t = datetime.fromisoformat(stamp)
        if t.tzinfo is None or not origin < t.astimezone(BJ).strftime("%Y-%m") < target:
            raise ValueError("invalid publication time")
        local.append(t.astimezone(BJ).isoformat())
    return mf.score_issued(issued.assign(issued=local), complete, today)
