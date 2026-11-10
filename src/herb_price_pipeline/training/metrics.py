from __future__ import annotations

import numpy as np
import pandas as pd


def score(actual, prediction, current) -> dict:
    """Price-unit errors; sMAPE and baseline improvement are percentages."""
    y, p, now = (np.asarray(values, dtype=float) for values in (actual, prediction, current))
    if any(a.ndim != 1 for a in (y, p, now)) or not (len(y) == len(p) == len(now)):
        raise ValueError("metric inputs must be equally sized one-dimensional arrays")
    if not all(np.isfinite(a).all() for a in (y, p, now)):
        raise ValueError("metric inputs must be finite")
    result = dict(n=len(y), mae=None, rmse=None, smape_pct=None,
                  changed_n=0, changed_mae=None, naive_mae=None, mae_improvement_pct=None)
    if not len(y):
        return result
    error = np.abs(y - p)
    denominator = np.abs(y) + np.abs(p)
    smape = np.divide(200 * error, denominator, out=np.zeros_like(error), where=denominator != 0)
    changed = y != now
    naive_mae = float(np.abs(y - now).mean())
    mae = float(error.mean())
    result.update(mae=mae, rmse=float(np.sqrt(np.mean(error ** 2))), smape_pct=float(smape.mean()),
                  changed_n=int(changed.sum()), changed_mae=float(error[changed].mean()) if changed.any() else None,
                  naive_mae=naive_mae, mae_improvement_pct=100 * (1 - mae / naive_mae) if naive_mae else None)
    return result


def evaluate(frame: pd.DataFrame, prediction, target: str) -> dict:
    rows = frame.copy()
    rows["prediction"] = np.asarray(prediction, dtype=float)
    rows["origin_quarter"] = rows.week_end.dt.to_period("Q").astype(str)
    def summarize(part):
        return score(part[target], part.prediction, part.price_close)
    report = {"overall": summarize(rows)}
    for column, label in (("herb", "by_herb"), ("market", "by_market"), ("series_id", "by_series"),
                          ("origin_quarter", "by_origin_quarter")):
        report[label] = {str(key): summarize(part) for key, part in rows.groupby(column, sort=True)}
    return report
