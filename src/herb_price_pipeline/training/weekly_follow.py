"""Four-week price forecasts for a panel of comparable weekly market quotes."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

import numpy as np
import pandas as pd


def follow_four(frame: pd.DataFrame) -> pd.DataFrame:
    """Predict every row of an audited weekly panel, without consuming labels.

    Pass all markets before any history, split or target-availability filtering.
    Eligibility means the trend rule fired. A market already leading the move
    can be eligible and still receive its current price.
    """
    group = ["week_end", "herb", "origin", "specification"]
    panel = frame[[*group, "market", "series_id", "price_close"]].reset_index(drop=True)
    if panel.duplicated([*group, "market"]).any():
        raise ValueError("duplicate market within a weekly quote group")
    if panel.duplicated(["series_id", "week_end"]).any():
        raise ValueError("duplicate series/week")
    current = panel.price_close.to_numpy(dtype=float)
    if not np.isfinite(current).all() or (current <= 0).any():
        raise ValueError("prices must be finite and positive")

    # Match by calendar week, never by a neighboring row across a missing week.
    dates = panel.week_end.to_numpy(dtype="datetime64[D]")
    codes, _ = pd.factorize(panel.series_id)
    lookup = pd.MultiIndex.from_arrays([codes, dates])
    history = []
    for weeks in (4, 3, 2, 1):
        prior = pd.MultiIndex.from_arrays([codes, dates - np.timedelta64(7 * weeks, "D")])
        positions = lookup.get_indexer(prior)
        history.append(np.where(positions >= 0, current[positions], np.nan))

    panel["trend"] = np.sign(current - history[0])
    peers = panel.groupby(group, sort=False, observed=True)
    net = peers.trend.transform("sum").to_numpy()
    direction = np.sign(net)
    local = np.sign(np.diff(np.column_stack([*history, current]), axis=1)).sum(axis=1)
    eligible = ((peers.market.transform("size").to_numpy() == 4)
                & (np.abs(net) == 4) & (local * direction >= 2))

    leader = np.where(direction > 0, peers.price_close.transform("max"), peers.price_close.transform("min"))
    step = np.minimum(0.4 * np.abs(leader - current), 0.04 * current)
    prediction = current.copy()
    prediction[eligible] = [
        float(Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        for value in current[eligible] + direction[eligible] * step[eligible]
    ]
    return pd.DataFrame({"prediction": prediction, "eligible": eligible}, index=frame.index)
