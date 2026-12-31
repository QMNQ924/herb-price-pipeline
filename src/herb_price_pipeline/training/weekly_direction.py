"""Weekly directional price forecasts with a persistence fallback."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .dataset import TARGETS


HISTORY = 12
STEP = 0.01
THRESHOLD = 0.50
LEAVES = 15


def weekly_inputs(frame: pd.DataFrame, markets: tuple[str, ...]) -> tuple[pd.DataFrame, pd.Series]:
    """Use only observed weeks. Do not condition peer availability on future labels."""
    columns = ["series_id", "week_end", "herb", "market", "origin", "specification",
               "price_close", "price_min", "price_max", "price_mean", "weeks_since_last_price_change"]
    panel = frame[columns].sort_values(["series_id", "week_end"])
    keys = ["week_end", "herb", "origin", "specification"]
    if (not frame.index.is_unique or panel.duplicated(["series_id", "week_end"]).any()
            or panel.duplicated([*keys, "market"]).any()):
        raise ValueError("duplicate series/week or market for an identical product")
    if not panel.week_end.dt.dayofweek.eq(6).all():
        raise ValueError("week_end must be Sunday")
    # A missing calendar week breaks history, even if a further lookback is available.
    continuous = panel.groupby("series_id").week_end.diff().eq(pd.Timedelta(weeks=1))
    segment = (~continuous).cumsum()
    ready = panel.groupby(segment).cumcount().ge(HISTORY - 1)
    close = panel.price_close
    prices = close.groupby(segment)
    move = np.log(close / prices.shift())
    inputs = {
        "move": move, "within_week": np.log(close / panel.price_mean),
        "range": np.log(panel.price_max / panel.price_min),
        "age": panel.weeks_since_last_price_change, "log_price": np.log(close),
    }

    def rolling(values, length):
        return values.groupby(segment, sort=False).rolling(length, min_periods=1)

    for lag in (2, 4, 12):
        inputs[f"move_{lag}"] = np.log(close / prices.shift(lag))
        inputs[f"freq_{lag}"] = rolling(move.abs().gt(0), lag).sum().droplevel(0)
    for group, prefix in [(["week_end", "herb"], "herb"), (keys, "matched")]:
        by = [panel[k] for k in group]
        inputs[prefix + "_n"] = close.groupby(by).transform("size")
        # Only compare price levels for identical origins and specifications.
        if prefix == "matched":
            gap = np.log(close.groupby(by).transform("median") / close)
            inputs["gap"] = gap
            inputs["gap_change"] = gap - rolling(gap, HISTORY).median().droplevel(0)
        for name in ("move", "within_week", "move_2", "move_4", "move_12"):
            values = inputs[name].fillna(0)
            peers = values.groupby(by)
            key = f"{prefix}_{name}_"
            inputs[key + "mean"] = peers.transform("mean")
            inputs[key + "sign"] = np.sign(values).groupby(by).transform("mean")
            for stat in ("std", "max", "min"):
                inputs[key + stat] = peers.transform(stat)
    for market in markets:
        inputs[f"market_{market}"] = panel.market.eq(market).astype(int)
    return pd.DataFrame(inputs).reindex(frame.index), ready.reindex(frame.index)


def adjustment(down, up, threshold=THRESHOLD):
    down, up = np.asarray(down, dtype=float), np.asarray(up, dtype=float)
    if (down.shape != up.shape or down.ndim != 1 or not 0.5 <= threshold <= 1
            or not all(((a >= 0) & (a <= 1)).all() for a in (down, up))):
        raise ValueError("invalid directional probabilities or threshold")
    # Independent binary classifiers can disagree, so do not trade a conflict.
    return ((up >= threshold).astype(int) - (down >= threshold).astype(int)) * STEP


@dataclass(frozen=True)
class DirectionModel:
    horizon: int
    markets: tuple[str, ...]
    down: object
    up: object
    trained_through: pd.Timestamp
    train_n: int

    def forecast(self, rows: pd.DataFrame, features: pd.DataFrame) -> pd.DataFrame:
        if rows.week_end.le(self.trained_through).any():
            raise ValueError("prediction origins must follow the last training target")
        x = features.loc[rows.index]
        down, up = (m.predict_proba(x)[:, 1] for m in (self.down, self.up))
        result = rows[["series_id", "herb", "market", "origin", "specification",
                       "week_end", "price_close"]].copy()
        result["target_date"] = rows.week_end + pd.Timedelta(weeks=self.horizon)
        result["down_score"] = down
        result["up_score"] = up
        result["prediction"] = rows.price_close * (1 + adjustment(down, up))
        return result


def fit_direction(frame: pd.DataFrame, horizon: int) -> DirectionModel:
    from sklearn.ensemble import HistGradientBoostingClassifier

    target = f"target_price_{horizon}w"
    if target not in TARGETS:
        raise ValueError("only one- and four-week targets are supported")
    train = frame.loc[frame.split.eq("train")]
    markets = tuple(train.sort_values("series_id").market.unique())
    x, ready = weekly_inputs(train, markets)
    keep = ready & train[target].notna()
    y = np.sign(train.loc[keep, target] - train.loc[keep, "price_close"])
    if set(y) != {-1, 0, 1}:
        raise ValueError("training requires rising, flat and falling prices")
    cutoff = train.loc[keep, "week_end"].max() + pd.Timedelta(weeks=horizon)
    if cutoff > train.week_end.max():
        raise ValueError("training labels cross the training boundary")
    estimators = []
    for sign in (-1, 1):
        model = HistGradientBoostingClassifier(
            max_iter=125, learning_rate=0.05, max_leaf_nodes=LEAVES,
            l2_regularization=1, min_samples_leaf=30, early_stopping=False, random_state=11,
        )
        estimators.append(model.fit(x.loc[keep], y.eq(sign)))
    return DirectionModel(horizon, markets, *estimators, cutoff, len(y))
