"""A monthly change classifier followed by a conditional log-return model."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from .monthly_fusion import train_mask

EPS = 1e-8


def activity(price):
    if not np.all(np.diff(price.index.asi8) == 1):
        raise ValueError("calendar gaps must be explicit")
    records = []
    for i in range(11, len(price)):
        w = price.iloc[i - 11 : i + 1].to_numpy(float)
        if not np.isfinite(w).all() or (w <= 0).any():
            continue
        change = np.abs(np.diff(w)) > EPS
        move = np.abs(np.diff(np.log(w)))
        quiet = 11 - np.flatnonzero(change)[-1] - 1 if change.any() else 11
        records.append(
            dict(
                month=price.index[i],
                quiet=quiet,
                last_changed=int(change[-1]),
                rate3=change[-3:].mean(),
                rate6=change[-6:].mean(),
                rate11=change.mean(),
                last_abs=move[-1],
                avg_abs=move.mean(),
            )
        )
    cols = ["quiet", "last_changed", "rate3", "rate6", "rate11", "last_abs", "avg_abs"]
    return (
        pd.DataFrame(records, columns=["month", *cols])
        .set_index("month")
        .reindex(price.index)
    )


def masks(frame, origin, h):
    train = train_mask(frame, origin, h)
    moved = train & ((frame.actual - frame.base).abs() > EPS)
    return train, moved


def classify(x, y, test, balanced=False):
    scale = StandardScaler().fit(x)
    model = LogisticRegression(
        C=1.0, max_iter=1000, class_weight="balanced" if balanced else None
    ).fit(scale.transform(x), y.astype(int))
    params = dict(
        center=scale.mean_,
        scale=scale.scale_,
        coef=model.coef_[0],
        intercept=model.intercept_[0],
    )
    return model.predict_proba(scale.transform(test))[:, 1], params


def apply_gate(params, test):
    z = (test - params["center"]) / params["scale"]
    return 1 / (1 + np.exp(-(z @ params["coef"] + params["intercept"])))


def combine(base, p, conditional):
    if not (
        np.isfinite([p, base, conditional]).all()
        and ((p >= 0) & (p <= 1)).all()
        and (base > 0).all()
        and (conditional > 0).all()
    ):
        raise ValueError("invalid probability or price")
    return dict(
        hard=np.where(p >= 0.5, conditional, base), soft=base + p * (conditional - base)
    )


def detection(truth, prob):
    pred = prob >= 0.5
    tp, tn = int((pred & truth).sum()), int((~pred & ~truth).sum())
    fp, fn = int((pred & ~truth).sum()), int((~pred & truth).sum())
    return dict(
        tp=tp,
        tn=tn,
        fp=fp,
        fn=fn,
        precision=tp / (tp + fp) if tp + fp else np.nan,
        recall=tp / (tp + fn) if tp + fn else np.nan,
        specificity=tn / (tn + fp) if tn + fp else np.nan,
        f1=2 * tp / (2 * tp + fp + fn) if tp + fp + fn else np.nan,
        brier=np.mean((prob - truth.astype(float)) ** 2),
    )


def daily_features(quotes):
    q = quotes.sort_values(["code", "date"]).copy()
    q["date"] = pd.to_datetime(q.date, format="%Y-%m-%d")
    if (
        q.duplicated(["code", "date"]).any()
        or not (q.price > 0).all()
        or not np.isfinite(q.price).all()
    ):
        raise ValueError("invalid quotes")
    q["origin"] = q.date.dt.strftime("%Y-%m")
    g = q.groupby("code")
    consecutive = g.date.diff().dt.days.eq(1)
    fresh = (~consecutive) | (g.price.diff().abs() > EPS)
    q["quiet_days"] = q.groupby(fresh.cumsum()).cumcount().clip(upper=180)
    q["step"] = (consecutive & (g.price.diff().abs() > EPS)).astype(int)
    t = (
        q.groupby(["code", "origin"])
        .agg(
            n=("price", "size"),
            month_price=("price", "mean"),
            last=("price", "last"),
            quiet_days=("quiet_days", "last"),
            steps=("step", "sum"),
            last_day=("date", "last"),
        )
        .reset_index()
    )
    t = t[t.n == t.last_day.dt.days_in_month].copy()
    t["last_gap"] = np.abs(np.log(t["last"] / t.month_price))
    t["off_mean"] = (np.abs(t["last"] - t.month_price) > EPS).astype(int)
    return t.drop(columns=["last_day", "last", "n"])


AREA_KINDS = [
    "county_mu",
    "province_mu",
    "typical_mu",
    "lower_bound_mu",
    "park_lower_bound_mu",
    "standing_mu",
]
SCOPES = ["national", "province", "county"]


def events_at(events, herb, origin, area, months):
    if events.duplicated(["doc", "herb", "origin", "scope", "area"]).any():
        raise ValueError("duplicate event")
    out = pd.DataFrame(
        0, index=months, columns=[f"{k}_{m}m" for k in SCOPES for m in (3, 12)]
    )
    for row in events[events.herb == herb].itertuples():
        if row.scope not in SCOPES or (row.scope == "national") != (row.origin == "*"):
            raise ValueError("unknown scope")
        if row.scope != "national" and row.origin != origin:
            continue
        if row.scope == "county" and (not area or row.area != area):
            continue
        known = pd.Period(max(row.published, row.known), freq="M")
        for window in (3, 12):
            out.loc[
                (months >= known) & (months < known + window), f"{row.scope}_{window}m"
            ] += 1
    return out


def area_at(records, herb, origin, area, months):
    out = pd.DataFrame(np.nan, index=months, columns=AREA_KINDS)
    subset = records[(records.herb == herb) & (records.origin == origin)].sort_values(
        ["period_end", "known"]
    )
    for row in subset.itertuples():
        if row.kind not in AREA_KINDS or not np.isfinite(row.value) or row.value <= 0:
            raise ValueError("invalid area")
        if row.kind != "province_mu" and (not area or row.area != area):
            continue
        start = pd.Period(max(row.published, row.known, row.period_end), freq="M")
        limit = pd.Period(row.period_end, freq="M") + 24
        out.loc[(months >= start) & (months < limit), row.kind] = row.value
    return out


def weather_months(q):
    q = q.copy()
    q["date"] = pd.to_datetime(q.weather_date)
    if q.duplicated(["area_id", "date"]).any():
        raise ValueError("duplicate weather")
    fields = [
        "temperature_min_c",
        "temperature_mean_c",
        "temperature_max_c",
        "precipitation_mm",
        "relative_humidity_pct",
        "wind_speed_m_s",
    ]
    q = q.dropna(subset=fields).copy()
    if not (
        np.isfinite(q[fields].values).all()
        and (q.temperature_min_c <= q.temperature_mean_c).all()
        and (q.temperature_mean_c <= q.temperature_max_c).all()
        and q.relative_humidity_pct.between(0, 100).all()
        and (q.wind_speed_m_s >= 0).all()
        and q.precipitation_mm.between(0, 2000).all()
    ):
        raise ValueError("invalid daily weather")
    q["month"] = q.date.dt.to_period("M")
    q["frost"] = q.temperature_min_c < 0
    q["hot"] = q.temperature_max_c >= 35
    q["wet"] = q.precipitation_mm >= 1
    q["range"] = q.temperature_max_c - q.temperature_min_c
    result = (
        q.groupby(["area_id", "month"])
        .agg(
            days=("date", "size"),
            temp=("temperature_mean_c", "mean"),
            rain=("precipitation_mm", "sum"),
            max_rain=("precipitation_mm", "max"),
            frost_days=("frost", "sum"),
            hot_days=("hot", "sum"),
            wet_days=("wet", "sum"),
            humidity=("relative_humidity_pct", "mean"),
            wind=("wind_speed_m_s", "mean"),
            daily_range=("range", "mean"),
        )
        .reset_index()
    )
    return result[result.days == result.month.dt.days_in_month].copy()
