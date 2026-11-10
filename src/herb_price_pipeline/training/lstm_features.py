"""Causal feature blocks for the offline weekly LSTM experiment."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .dataset import sha256


SLOW = ["production_area_mu", "context_production_area_mu", "production_tonne",
        "context_fresh_production_sales_tonne", "production_yield_kg_per_mu",
        "active_policy_count", "policy_insurance_support", "context_policy_count",
        "context_policy_has_explicit_subsidy", "policy_subsidy_yuan_per_mu_max"]


def harvest_features(frame, records):
    result = pd.DataFrame(index=frame.index, columns=["in_harvest_window", "weeks_to_harvest_window"], dtype=float)
    used = set()
    for record in records:
        key = tuple(record[c] for c in ("herb", "origin", "area_id"))
        if key in used or not record["source_url"].startswith("https://"):
            raise ValueError(f"invalid harvest evidence for {key}")
        used.add(key)
        start, end = (pd.to_datetime(f"2000-{record[c]}") for c in ("start", "end"))
        if end < start or any(d.month == 2 and d.day == 29 for d in (start, end)):
            raise ValueError("harvest window must use ordinary dates in one calendar year")
        match = (frame.herb.eq(key[0]) & frame.origin.eq(key[1]) & frame.production_area_id.eq(key[2])
                 & frame.week_end.ge(pd.Timestamp(record["known_from"])))
        dates = frame.loc[match, "week_end"]
        if dates.empty:
            continue
        year = dates.dt.year.to_numpy()
        first = pd.to_datetime({"year": year, "month": start.month, "day": start.day}).to_numpy(dtype="datetime64[D]")
        last = pd.to_datetime({"year": year, "month": end.month, "day": end.day}).to_numpy(dtype="datetime64[D]")
        next_first = pd.to_datetime({"year": year + 1, "month": start.month, "day": start.day}).to_numpy(dtype="datetime64[D]")
        day = dates.to_numpy(dtype="datetime64[D]")
        inside = (first <= day) & (day <= last)
        remaining = (np.where(day > last, next_first, first) - day).astype(int)
        result.loc[match, "in_harvest_window"] = inside.astype(float)
        result.loc[match, "weeks_to_harvest_window"] = np.where(inside, 0, np.ceil(remaining / 7))
    return result


def weather_features(daily):
    daily = daily.sort_values(["area_id", "weather_date"]).copy()
    consecutive = (np.diff(daily.weather_date.to_numpy(dtype="datetime64[D]"),
                           prepend=np.datetime64("NaT", "D")) == np.timedelta64(1, "D"))
    same_area = daily.area_id.eq(daily.area_id.shift())
    segment = (~(same_area & consecutive)).cumsum()
    daily["freeze"] = daily.temperature_min_c.lt(0).astype(float).where(daily.temperature_min_c.notna())
    rolling = daily.groupby(segment, sort=False)
    daily["precipitation_sum_28d"] = rolling.precipitation_mm.rolling(28).sum().droplevel(0)
    daily["freeze_days_7d"] = rolling.freeze.rolling(7).sum().droplevel(0)
    return daily.set_index(["area_id", "weather_date"])[["precipitation_sum_28d", "freeze_days_7d"]]


def extended_blocks(frame, data, harvest_path):
    project = Path(__file__).resolve().parents[3]
    weather_record, = (item for item in data.manifest["inputs"] if item["role"] == "weather_csv")
    path = project / weather_record["path"]
    payload = path.read_bytes()
    if sha256(payload) != weather_record["sha256"]:
        raise ValueError("daily weather hash does not match the feature manifest")
    from io import BytesIO
    daily = pd.read_csv(BytesIO(payload), parse_dates=["weather_date"],
                        usecols=["area_id", "weather_date", "precipitation_mm", "temperature_min_c"])
    weather = weather_features(daily)
    keys = pd.MultiIndex.from_frame(frame[["production_area_id", "week_end"]])
    weather = weather.reindex(keys).set_axis(frame.index)
    weather = weather.join(frame[["trailing_dry_day_count", "precipitation_mm_anomaly_climatology"]])
    harvest_bytes = harvest_path.read_bytes()
    harvest = harvest_features(frame, json.loads(harvest_bytes))
    price = pd.DataFrame(index=frame.index)
    for weeks in (1, 4, 8):
        price[f"log_return_{weeks}w"] = np.log(frame.price_close / frame[f"price_lag_{weeks}w"])
    price["relative_volatility_4w"] = frame.price_rolling_std_4w / frame.price_rolling_mean_4w
    price["weeks_since_last_price_change"] = frame.weeks_since_last_price_change
    angle = 2 * np.pi * (frame.week_end.dt.isocalendar().week.astype(float) - 1) / 52.1775
    price["week_sin"] = np.sin(angle)
    price["week_cos"] = np.cos(angle)
    return {"price_calendar": price, "weather_derived": weather, "harvest": harvest,
            "capacity_policy": frame[SLOW]}, {"harvest_path": str(harvest_path.resolve()),
            "harvest_sha256": sha256(harvest_bytes), "daily_weather_sha256": weather_record["sha256"],
            "unavailable": {"supply_arrival_tonne": "available reports are from Minxian, outside the four modeled markets",
                            "supply_traded_tonne": "available reports are from Minxian, outside the four modeled markets",
                            "inventory_tonne": "no verified comparable time series"}}


def identity_features(frame, train_positions):
    encoded = []
    categories = {}
    for column in ("herb", "market", "specification"):
        categories[column] = sorted(frame[column].iloc[train_positions].unique().tolist())
        indices = pd.Categorical(frame[column], categories=categories[column]).codes
        matrix = np.zeros((len(frame), len(categories[column])), dtype=np.float32)
        observed = indices >= 0
        matrix[np.flatnonzero(observed), indices[observed]] = 1
        encoded.append(matrix)
    return np.concatenate(encoded, axis=1), categories
