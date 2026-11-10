"""Issue the same-day Anguo persistence baseline and score exact seven-day targets."""

import csv
import hashlib
import json
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from tempfile import TemporaryDirectory

from collect_anguo_quote_snapshots import CONFIG, DATA, MARKET_TZ, PILOT_MARKET, ROOT
from herb_price_pipeline.config import load_series
from herb_price_pipeline.storage import _atomic_write


HORIZON = timedelta(days=7)


def encode(payload):
    return (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def publish_once(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".issue-", dir=path.parent) as scratch:
        candidate = path.__class__(scratch) / path.name
        candidate.write_bytes(encode(payload))
        try:
            os.link(candidate, path)
        except FileExistsError:
            return False
    return True


def observed_days(now):
    configs = {item.series_id: item for item in load_series(CONFIG) if item.market == PILOT_MARKET}
    days = {}
    for path in sorted((DATA / "processed").glob("*/snapshot.csv")):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != len(configs) or {row["series_id"] for row in rows} != configs.keys() or any(
            row["status"] != "success" for row in rows
        ):
            continue
        instants = [datetime.fromisoformat(row["observed_at"]) for row in rows]
        if any(instant.utcoffset() is None for instant in instants):
            raise ValueError(f"missing observation timezone in {path}")
        if max(instants) > now:
            raise ValueError(f"future observation in {path}")
        local_dates = {instant.astimezone(MARKET_TZ).date() for instant in instants}
        if len(local_dates) != 1:
            continue
        day = local_dates.pop()
        rank = (max(instants), path.parent.name)
        if day in days and days[day][0] <= rank:
            continue
        verified = {}
        for row in rows:
            key = row["series_id"]
            config = configs[key]
            raw = (ROOT / row["raw_path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row["raw_sha256"]:
                raise ValueError(f"raw hash mismatch for {key} in {path}")
            quote = json.loads(raw, parse_float=Decimal)["data"]["TodayPriceInfo"]
            price = Decimal(row["source_display_price"])
            if (row["observation_date_local"] != day.isoformat() or not price.is_finite() or price <= 0
                    or price != Decimal(str(quote["DayPrice"])) or row["source_display_date"] != quote["Date"]
                    or (quote["MName"], quote["MArea"], " ".join(quote["MSpec"].split()))
                    != (config.herb, config.market, f"{config.specification} {config.origin}")):
                raise ValueError(f"invalid quote for {key} in {path}")
            verified[key] = {"price": format(price, "f"), "observed_at": row["observed_at"],
                             "source_display_date": row["source_display_date"], "raw_sha256": row["raw_sha256"],
                             "run_id": path.parent.name, "herb": config.herb, "origin": config.origin,
                             "specification": config.specification}
        days[day] = (rank, verified)
    return {day: record[1] for day, record in days.items()}


def evaluate(prediction, days, today):
    target = date.fromisoformat(prediction["target_date"])
    observation = days.get(target, {}).get(prediction["series_id"])
    if observation is None:
        status = "pending" if target >= today else "missing_target_day"
        return {**prediction, "status": status, "actual": None, "absolute_error": None}
    actual = Decimal(observation["price"])
    error = abs(actual - Decimal(prediction["prediction"]))
    return {**prediction, "status": "scored", "actual": str(actual), "absolute_error": str(error),
            "target_observed_at": observation["observed_at"], "target_run_id": observation.get("run_id"),
            "target_source_display_date": observation.get("source_display_date")}


def main():
    now = datetime.now(timezone.utc)
    today = now.astimezone(MARKET_TZ).date()
    days = observed_days(now)
    output = DATA / "reports" / "prospective"
    issued = output / "issued"
    path = issued / f"{today.isoformat()}.json"
    created = False
    if today in days:
        predictions = [{"series_id": key, "origin_date": today.isoformat(),
                        "target_date": (today + HORIZON).isoformat(), "prediction": quote["price"],
                        "source": quote} for key, quote in sorted(days[today].items())]
        created = publish_once(path, {"issued_at": now.isoformat(), "method": "persistence", "predictions": predictions})

    rows = []
    for batch in sorted(issued.glob("*.json")):
        payload = json.loads(batch.read_bytes())
        instant = datetime.fromisoformat(payload["issued_at"])
        for row in payload["predictions"]:
            origin = date.fromisoformat(row["origin_date"])
            if (instant > now or instant.astimezone(MARKET_TZ).date() != origin
                    or datetime.fromisoformat(row["source"]["observed_at"]) > instant
                    or date.fromisoformat(row["target_date"]) != origin + HORIZON):
                raise ValueError(f"invalid forecast timing in {batch}")
            rows.append(evaluate({**row, "issued_at": payload["issued_at"]}, days, today))
    errors = [Decimal(row["absolute_error"]) for row in rows if row["status"] == "scored"]
    summary = {"horizon_days": HORIZON.days, "created_today": created,
               "issued_total": len(rows), "scored": len(errors),
               "pending": sum(row["status"] == "pending" for row in rows),
               "missing_target_day": sum(row["status"] == "missing_target_day" for row in rows),
               "mae": str(sum(errors) / len(errors)) if errors else None, "predictions": rows}
    report = _atomic_write(output / "evaluation.json", encode(summary))
    print(report)
    print({key: value for key, value in summary.items() if key != "predictions"})


if __name__ == "__main__":
    main()
