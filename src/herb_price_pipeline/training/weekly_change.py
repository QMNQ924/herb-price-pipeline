"""One-week change screening. The watch never adjusts or issues a price."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .dataset import IDENTITIES
from .weekly_direction import weekly_inputs


TRAIN_END = pd.Timestamp("2024-12-29")
PARAMETERS = dict(max_iter=100, learning_rate=0.055, max_leaf_nodes=15,
                  min_samples_leaf=40, l2_regularization=3, early_stopping=False, random_state=11)


def change_inputs(frame: pd.DataFrame, markets: tuple[str, ...]):
    """Use historical moves, including those with no observed next-week label."""
    x, ready = weekly_inputs(frame, markets)
    ordered = frame.sort_values(["series_id", "week_end"])
    consecutive = ordered.groupby("series_id").week_end.diff().eq(pd.Timedelta(weeks=1))
    segments = (~consecutive).cumsum()
    moves = x.loc[ordered.index, "move"]
    changed = moves.ne(0) & moves.notna()
    for window in (4, 12, 26):
        past = changed.groupby(segments, sort=False).rolling(window, min_periods=1)
        x[f"movement_rate_{window}"] = past.mean().droplevel(0)
    for field, keys in [
        ("product", ["week_end", "herb", "origin", "specification"]),
        ("herb", ["week_end", "herb"]),
        ("market", ["week_end", "market"]),
    ]:
        by = [ordered[key] for key in keys]
        x[field + "_moving_share"] = changed.groupby(by).transform("mean")
        x[field + "_mean_abs_move"] = moves.abs().groupby(by).transform("mean")
    return x, ready


@dataclass(frozen=True)
class ChangeModel:
    markets: tuple[str, ...]
    estimator: object
    trained_through: pd.Timestamp
    train_n: int

    def predict(self, frame: pd.DataFrame, since: pd.Timestamp) -> pd.DataFrame:
        if since <= self.trained_through:
            raise ValueError("prediction origins overlap training labels")
        x, ready = change_inputs(frame, self.markets)
        rows = frame.loc[ready & frame.week_end.ge(since)]
        columns = [*IDENTITIES, "week_end", "price_close"]
        result = rows[columns].copy()
        result["target_date"] = rows.week_end + pd.Timedelta(weeks=1)
        down, _, up = self.estimator.predict_proba(x.loc[rows.index]).T
        result["down_score"] = down
        result["up_score"] = up
        result["change_score"] = np.clip(down + up, 0, 1)
        result["direction"] = np.sign(up - down).astype(int)
        result["prior_changed"] = x.loc[rows.index, "move"].ne(0)
        return result


def fit_change(frame: pd.DataFrame) -> ChangeModel:
    from sklearn.ensemble import HistGradientBoostingClassifier

    train = frame[frame.split.eq("train")]
    if train.empty or train.week_end.max() > TRAIN_END:
        raise ValueError("invalid training boundary")
    markets = tuple(sorted(train.market.unique()))
    x, ready = change_inputs(train, markets)
    rows = train[ready & train.target_price_1w.notna()]
    through = rows.week_end.max() + pd.Timedelta(weeks=1)
    if through > min(TRAIN_END, train.week_end.max()):
        raise ValueError("target crosses the training boundary")
    y = np.sign(rows.target_price_1w - rows.price_close)
    if set(y) != {-1, 0, 1}:
        raise ValueError("expected down, flat and up classes")
    model = HistGradientBoostingClassifier(**PARAMETERS).fit(x.loc[rows.index], y)
    return ChangeModel(markets, model, through, len(rows))


def choose_threshold(validation: pd.DataFrame) -> float:
    """Maximize alert F1 in 2025. Break ties toward fewer alerts."""
    from sklearn.metrics import precision_recall_curve

    if (validation.empty or validation.actual.isna().any()
            or not validation.week_end.dt.year.eq(2025).all()
            or not validation.target_date.dt.year.eq(2025).all()):
        raise ValueError("threshold requires observed validation pairs in 2025")
    changed = validation.actual.ne(validation.price_close)
    if changed.nunique() != 2:
        raise ValueError("validation requires both classes")
    p, r, thresholds = precision_recall_curve(changed, validation.change_score)
    f1 = np.divide(2 * p * r, p + r, out=np.zeros_like(p), where=(p + r) > 0)[:-1]
    return float(thresholds[np.flatnonzero(f1 == f1.max())[-1]])


def rank_watch(rows: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Rank all observable candidates before attaching any outcome."""
    if (not 0 <= threshold <= 1 or not rows.change_score.between(0, 1).all()
            or not rows.index.is_unique or rows.duplicated(["series_id", "week_end"]).any()):
        raise ValueError("invalid or ambiguous alert scores")
    table = rows.copy()
    order = table.sort_values(["week_end", "change_score", "series_id"], ascending=[True, False, True])
    table["review_rank"] = order.groupby("week_end").cumcount() + 1
    table["alert"] = table.change_score.ge(threshold)
    return table


def _ratio(n, d):
    return float(n / d) if d else None


def _counts(changed, selected):
    tp = int((changed & selected).sum())
    fp = int((~changed & selected).sum())
    fn = int((changed & ~selected).sum())
    tn = len(changed) - tp - fp - fn
    return dict(tp=tp, fp=fp, fn=fn, tn=tn, flagged=tp + fp,
                precision=_ratio(tp, tp + fp), recall=_ratio(tp, tp + fn),
                f1=_ratio(2 * tp, 2 * tp + fp + fn), false_positive_rate=_ratio(fp, fp + tn))


def metrics(rows: pd.DataFrame, top_k=(5, 10, 20)) -> dict:
    """Score observed outcomes only, preserving original weekly review ranks."""
    from sklearn.metrics import auc, average_precision_score, precision_recall_curve

    valid = rows.actual.notna()
    known = rows.loc[valid]
    sign = np.sign(known.actual - known.price_close)
    changed = sign.ne(0)
    correct = changed & sign.eq(known.direction)
    hit = changed & known.alert
    result = {
        "n": len(known), "unscored": int((~valid).sum()), "weeks": int(rows.week_end.nunique()),
        "changes": int(changed.sum()), "prevalence": _ratio(changed.sum(), len(known)),
        "alerts": _counts(changed, known.alert),
        "prior_change_baseline": _counts(changed, known.prior_changed),
        "always_alert": _counts(changed, pd.Series(True, index=known.index)),
        "direction": {
            "up": int(sign.gt(0).sum()), "down": int(sign.lt(0).sum()),
            "correct_when_alert_and_changed": int((correct & hit).sum()),
            "accuracy_when_alert_and_changed": _ratio((correct & hit).sum(), hit.sum()),
            "accuracy_on_changed": _ratio(correct.sum(), changed.sum()),
            "correct_and_changed_per_alert": _ratio((correct & hit).sum(), known.alert.sum()),
        },
        "top_k": {}, "average_precision": None, "pr_auc_trapezoid": None,
    }
    if changed.any():
        p, r, _ = precision_recall_curve(changed, known.change_score)
        result["pr_auc_trapezoid"] = float(auc(r, p))
        result["average_precision"] = float(average_precision_score(changed, known.change_score))
    for k in top_k:
        result["top_k"][str(k)] = {
            **_counts(changed, known.review_rank.le(k)),
            "unscored": int((~valid & rows.review_rank.le(k)).sum()),
        }
    return result
