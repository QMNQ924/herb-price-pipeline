"""Collect or replay the Anguo pilot and its three Maidong peer quotes."""

import argparse
import csv
import hashlib
import io
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from herb_price_pipeline.client import ZyctdClient
from herb_price_pipeline.config import load_series
from herb_price_pipeline.runner import run_collection
from herb_price_pipeline.storage import _atomic_write, _validate_run_id


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/external/anguo_quote_snapshot_series.json"
DATA = ROOT / "data/external/raw/anguo_quote_snapshots"
MARKET_TZ = timezone(timedelta(hours=8))
PILOT_MARKET = "安国药市"


def summarize(run_id):
    _validate_run_id(run_id)
    directory = DATA / "processed" / run_id
    report = json.loads((DATA / "reports" / run_id / "quality.json").read_bytes())
    configs = {series.series_id: series for series in load_series(CONFIG)}
    pilot = {key for key, series in configs.items() if series.market == PILOT_MARKET}
    collected = {record["series_id"] for record in report["series"]}
    if collected != configs.keys() and collected != pilot:
        raise ValueError("collection report does not match the Anguo pilot")
    with (directory / "prices.csv").open(encoding="utf-8-sig", newline="") as stream:
        latest = {}
        for row in csv.DictReader(stream):
            key = row["series_id"]
            if key not in latest or row["quote_date"] > latest[key]["quote_date"]:
                latest[key] = row

    columns = ["series_id", "herb", "market", "origin", "specification", "status",
               "observed_at", "observation_date_local", "source_display_date", "source_display_price",
               "latest_chart_date", "latest_chart_price", "unit_status", "raw_path", "raw_sha256"]
    streams = {"snapshot.csv": io.StringIO(newline="")}
    if collected - pilot:
        streams["maidong_peer_snapshot.csv"] = io.StringIO(newline="")
    writers = {name: csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
               for name, stream in streams.items()}
    for writer in writers.values():
        writer.writeheader()
    issues = []
    for entry in report["series"]:
        key = entry["series_id"]
        series = configs[key]
        writer = writers["snapshot.csv" if key in pilot else "maidong_peer_snapshot.csv"]
        identity = dict(series_id=key, herb=series.herb, market=series.market, origin=series.origin,
                        specification=series.specification, status=entry["status"])
        if entry["status"] != "success" or key not in latest:
            status = entry["status"] if entry["status"] != "success" else "missing_chart"
            writer.writerow({**identity, "status": status})
            issues.append(key)
            continue

        row = latest[key]
        payload = (ROOT / row["raw_path"]).read_bytes()
        if hashlib.sha256(payload).hexdigest() != row["raw_sha256"]:
            raise ValueError(f"raw hash mismatch for {key}")
        displayed = json.loads(payload, parse_float=Decimal)["data"]["TodayPriceInfo"]
        observed = datetime.fromisoformat(row["fetched_at"])
        if observed.utcoffset() is None:
            raise ValueError(f"missing observation timezone for {key}")
        local_date = observed.astimezone(MARKET_TZ).date()
        display_date = date.fromisoformat(displayed["Date"])
        price = Decimal(str(displayed["DayPrice"]))
        if (displayed["MName"], displayed["MArea"], " ".join(displayed["MSpec"].split())) != (
            series.herb, series.market, f"{series.specification} {series.origin}"
        ):
            raise ValueError(f"displayed identity mismatch for {key}")
        if (not price.is_finite() or price <= 0 or display_date > local_date
                or date.fromisoformat(row["quote_date"]) > local_date):
            raise ValueError(f"invalid displayed price or date for {key}")
        writer.writerow({**identity, "observed_at": row["fetched_at"], "observation_date_local": local_date,
                         "source_display_date": display_date, "source_display_price": format(price, "f"),
                         "latest_chart_date": row["quote_date"], "latest_chart_price": row["price"],
                         "unit_status": row["unit_status"], "raw_path": row["raw_path"],
                         "raw_sha256": row["raw_sha256"]})
    for name, stream in streams.items():
        snapshot = _atomic_write(directory / name, stream.getvalue().encode("utf-8-sig"))
        print(snapshot, flush=True)
    return int(bool(issues))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summarize", metavar="RUN_ID", help="replay an existing collection without network requests")
    args = parser.parse_args()
    if args.summarize:
        return summarize(args.summarize)
    year = datetime.now(MARKET_TZ).year
    with ZyctdClient() as client:
        result = run_collection(CONFIG, DATA, year, year, None, client)
    return max(summarize(result.run_id), result.exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
