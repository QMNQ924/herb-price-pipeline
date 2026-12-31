"""Supplement cross-site comparison only. Do not change live prediction series."""

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import time
from urllib.robotparser import RobotFileParser

import httpx

from scripts.update_source_quotes import BASE, LOCAL_TIMEZONE, ROOT, _atomic_write, check, sha, write
from herb_price_pipeline.client import ENDPOINT, FetchError, ZyctdClient
from herb_price_pipeline.config import load_series
from herb_price_pipeline.parser import parse_price_response

CONFIG = ROOT / "config/external/comparison_zyctd.json"
FOLDER = BASE / "comparison_zyctd"


def parse_snapshot(series, body: bytes, day: date, path: Path):
    payload = json.loads(body)
    info = payload["data"]["TodayPriceInfo"]
    check(info["MID"] == series.request.m_id and str(info["MBID"]) == series.request.tcm_id,
          "comparison price series ID mismatch")
    latest = date.fromisoformat(info["Date"])
    check(latest <= day, "future quote")
    # Allow the main catalogue to be one or more quote dates behind collection.
    start = day - timedelta(days=96)
    parsed = parse_price_response(
        payload, series, start.year, day.year, datetime.now(LOCAL_TIMEZONE), path, sha(body)
    )
    check(parsed.records and not parsed.conflict_count and not parsed.isolated_count,
          "invalid comparison history")
    quotes = {r.quote_date.isoformat(): float(r.price) for r in parsed.records if start <= r.quote_date <= latest}
    check(quotes and quotes.get(str(latest)) == float(info["DayPrice"]), "latest quote mismatch")
    return quotes


def collect(day, *, fetch=False):
    """Reuse a verified same-day response on retries and a single complete batch on replay."""
    active = FOLDER / "latest.json"
    if not fetch:
        if not active.exists():
            return []
        collected = date.fromisoformat(json.loads(active.read_text("utf-8"))["day"])
        check(collected <= day, "future comparison receipt")
        day = collected
    directory = FOLDER / str(day)
    catalog = load_series(CONFIG)
    years = list(range((day - timedelta(days=96)).year, day.year + 1))
    output = []
    checked = False
    with ZyctdClient() as client:
        for series in catalog:
            raw = directory / (series.series_id + ".json")
            meta = raw.with_suffix(".meta")
            if not meta.exists():
                check(fetch and not raw.exists(), "missing comparison receipt")
                if not checked:
                    robot = httpx.get("https://www.zyctd.com/robots.txt", timeout=18, trust_env=False)
                    rules = RobotFileParser()
                    rules.parse(robot.text.splitlines() if robot.status_code == 200 else [])
                    check(robot.status_code in (200, 404) and rules.can_fetch("*", ENDPOINT),
                          "comparison source unavailable")
                    checked = True
                time.sleep(3)
                body = client.fetch(series, years).raw_bytes
                now = datetime.now(LOCAL_TIMEZONE)
                check(now.date() == day, "comparison fetch crossed midnight")
                quotes = parse_snapshot(series, body, day, raw)
                _atomic_write(raw, body)
                write(meta, dict(fetched_at=now.isoformat(), url=ENDPOINT, sha256=sha(body),
                                 request=vars(series.request), years=years))
            else:
                receipt = json.loads(meta.read_text("utf-8"))
                body = raw.read_bytes()
                check(receipt["sha256"] == sha(body) and receipt["request"] == vars(series.request)
                      and receipt["years"] == years and receipt["url"] == ENDPOINT
                      and datetime.fromisoformat(receipt["fetched_at"]).astimezone(LOCAL_TIMEZONE).date() == day,
                      "comparison receipt mismatch")
                quotes = parse_snapshot(series, body, day, raw)
            for period, price in quotes.items():
                output.append(("zyctd", series.series_id, series.herb, series.market, series.origin,
                               series.specification, period, price, series.unit))
    if fetch:
        write(active, dict(day=str(day), series=len(catalog), quotes=len(output)))
    return output


def for_report(day, *, fetch):
    """A network outage must not suppress daily quotes from the other feeds."""
    if not fetch:
        return collect(day, fetch=False), None
    try:
        return collect(day, fetch=True), None
    except (FetchError, httpx.HTTPError) as exc:
        # Replay the previous batch only on its actual dates. Do not retry access controls.
        return collect(day, fetch=False), str(exc)[:300]
