"""Build the public market comparison and a separate sample of origin quotes."""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from html import unescape
from itertools import chain
import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
import time
from urllib.robotparser import RobotFileParser

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.update_source_quotes import (
    BASE,
    LIVE,
    LOCAL_TIMEZONE,
    _atomic_write,
    check,
    file_lock,
    sha,
    write,
)

ORIGIN_HOST = "https://www.cnhnb.com"
ORIGIN_HERBS = {
    "黄芪": "huangqi",
    "当归": "danggui",
    "党参": "dangshen",
    "甘草": "gancao",
    "天麻": "tianma",
    "茯苓": "fuling",
    "麦冬": "maidong",
    "白芍": "baishao",
}
MARKETS = {"亳州药市": "亳州市场", "玉林药市": "玉林市场", "安国药市": "安国市场", "荷花池药市": "荷花池市场"}
TEMPLATE = Path(__file__).with_suffix(".html")
WEEKLY_SAMPLE = (
    Path(__file__).resolve().parents[1] / "config/external/dingxi_weekly_sample.json"
)
REPORT = BASE / "comparison.html"
UNIT_CHECK = "2026-12-28"
UNIT_RECEIPTS = {
    "zyctd": ("元/公斤", "4019f4d576355f6b23be8c3da35550a89117f936b82f4b005925d1fcc6d923e9"),
    "yt1998": ("元/kg", "e123d9d4b45ad2e7124640472b9c3cccfca631480a1bb5168f33f5720eae79f8"),
}


def parse_origin(html, herb, day):
    title = re.search(r"<title>\s*([^<]+)</title>", html)
    check(
        title and title[1].startswith(herb + "最新产地行情"), "unexpected origin page"
    )
    items = re.findall(r'<li class="market-list-item"[^>]*>(.*?)</li>', html, re.S)
    check(
        items and len(items) == html.count('class="market-list-item"'),
        "missing origin rows",
    )
    seen = set()
    rows = []
    for item in items:
        spans = re.findall(
            r'<span class="(time|product|place|price)"[^>]*>([^<]*)</span>', item
        )
        fields = {name: unescape(text.strip()) for name, text in spans}
        check(
            len(spans) == len(fields) == 4 and fields["product"] == herb,
            "origin identity",
        )
        period, place = fields["time"], fields["place"]
        quoted = date.fromisoformat(period)
        check(quoted <= day and quoted.isoformat() == period, "invalid origin date")
        check(place and (period, place) not in seen, "ambiguous origin quote")
        seen.add((period, place))
        match = re.fullmatch(r"(\d{1,7}(?:\.\d{1,4})?)元/斤", fields["price"])
        check(match and Decimal(match[1]) > 0, "origin price or unit")
        rows.append(
            dict(date=period, product=herb, place=place, price=match[1], unit="元/斤")
        )
    return rows


def origin_batch(day, folder, *, fetch=False):
    """Require the complete set of pilot pages. Save the actual publication dates."""
    rows = []
    robots = None
    with httpx.Client(timeout=25, trust_env=False) as client:
        for herb, slug in ORIGIN_HERBS.items():
            url = f"{ORIGIN_HOST}/hangqing/{slug}/"
            page, receipt = folder / (slug + ".html"), folder / (slug + ".json")
            if receipt.exists():
                info = json.loads(receipt.read_text("utf-8"))
                raw = page.read_bytes()
                collected = datetime.fromisoformat(info["fetched_at"])
                check(
                    info["url"] == url
                    and info["herb"] == herb
                    and info["sha256"] == sha(raw)
                    and collected.astimezone(LOCAL_TIMEZONE).date() == day,
                    "origin receipt mismatch",
                )
                parsed = parse_origin(raw.decode("utf-8"), herb, day)
            else:
                check(fetch, "missing origin receipt")
                if robots is None:
                    rules = client.get(ORIGIN_HOST + "/robots.txt").raise_for_status()
                    check(
                        "user-agent" in rules.text.lower(),
                        "unexpected origin robots response",
                    )
                    robots = RobotFileParser()
                    robots.parse(rules.text.lstrip("\ufeff").splitlines())
                check(robots.can_fetch("*", url), "origin excluded by robots")
                time.sleep(max(15, robots.crawl_delay("*") or 0))
                raw = client.get(url).raise_for_status().content
                collected = datetime.now(LOCAL_TIMEZONE)
                check(collected.date() == day, "origin collection crossed midnight")
                parsed = parse_origin(raw.decode("utf-8"), herb, day)
                _atomic_write(page, raw)
                write(
                    receipt,
                    dict(
                        herb=herb,
                        url=url,
                        fetched_at=collected.isoformat(),
                        sha256=sha(raw),
                    ),
                )
            rows.extend(dict(row, url=url) for row in parsed)
    return rows


def update_origins(day, *, fetch=False):
    """Stop on the first error and retain the last complete, dated sample."""
    root = BASE / "origin"
    current = root / "latest.json"
    folder = root / day.isoformat()
    last = json.loads(current.read_text("utf-8")) if current.exists() else {}
    failure = folder / "failed.json"
    if failure.exists():
        return last, json.loads(failure.read_text("utf-8"))["error"]
    if last.get("day") == str(day) or not fetch:
        return last, None
    try:
        rows = origin_batch(day, folder, fetch=True)
        sample = dict(day=str(day), rows=rows)
        write(folder / "quotes.json", sample)
        write(current, sample)
        return sample, None
    except (OSError, ValueError, httpx.HTTPError, KeyError) as exc:
        error = str(exc)[:250]
        write(failure, dict(day=str(day), error=error))
        return last, error


def unit_evidence():
    """Load operator-reviewed price units, scoped to exact provider series IDs."""
    evidence = {}
    for source, (expected, digest) in UNIT_RECEIPTS.items():
        path = BASE / "units" / source / UNIT_CHECK / "verified.json"
        raw = path.read_bytes()
        check(sha(raw) == digest, f"unit evidence changed: {source}")
        verified = json.loads(raw)
        check(verified and all(code.startswith(source + "-") and unit == expected
                               for code, unit in verified.items()), "unit evidence mismatch")
        evidence.update(verified)
    return evidence


def matching_key(source, herb, market, origin, spec):
    market = MARKETS.get(market, market)
    # KM's selector uses drug_site=成都荷花池 for its 成都市场 tab.
    if source == "kmzyw" and market == "成都市场":
        market = "荷花池市场"
    if origin == "内蒙":
        origin = "内蒙古"
    if herb == "牡丹皮" and spec == "抽芯90%":
        spec = "抽芯率90%"
    return herb, market, origin, spec


def market_groups(db, *, units=None, extras=(), baskets=None):
    """Keep original dates and specs. Never pool grades in a price spread."""
    units = units or {}
    eligible = """(source IN ('kmzyw','yt1998') OR (source='zyctd' AND live=1))
                  AND frequency='daily'"""
    start, end = db.execute(
        f"SELECT date(max(period),'-89 days'), max(period) FROM market_quotes_all WHERE {eligible}"
    ).fetchone()
    if not end:
        return []
    records = db.execute(f"""
        SELECT source,series_code,herb,market,origin,specification,period,price,unit
        FROM market_quotes_all WHERE {eligible} AND period BETWEEN ? AND ?
        ORDER BY period,series_code
    """, (start, end))
    groups = {}
    codes = {}
    origins = {}
    for source, code, herb, market, origin, spec, period, price, raw_unit in chain(records, extras):
        if not start <= period <= end:
            continue
        key = matching_key(source, herb, market, origin, spec)
        if not all(key):
            continue
        verified = units.get(code)
        check(verified in (None, "元/千克", "元/公斤", "元/kg"), "unexpected verified unit")
        if verified:
            check(raw_unit in (None, "", "元/kg", "元/公斤", "元/千克"), "unit conflict")
        unit = "元/千克" if verified or raw_unit in ("元/千克", "元/kg", "元/公斤") else raw_unit or None
        if key not in groups:
            groups[key] = dict(herb=key[0], market=key[1], origin=key[2], spec=key[3],
                               units={}, quotes={})
        group = groups[key]
        identity = (code, raw_unit, market, origin, spec)
        quotes = group["quotes"].setdefault(period, {})
        check(codes.setdefault((key, source), identity) == identity and source not in quotes,
              "ambiguous market quote")
        group["units"][source] = unit
        quotes[source] = price
        if baskets is not None and key[1] == "亳州市场":
            offers = origins.setdefault(key[:3], {})
            if source not in offers:
                offers[source] = {}
            if spec not in offers[source]:
                offers[source][spec] = dict(source=source, spec=spec, unit=unit, quotes={})
            offers[source][spec]["quotes"][period] = price
    if baskets is not None:
        for (herb, market, origin), sites in sorted(origins.items()):
            if len(sites) != 3:
                continue
            common = set.intersection(*[
                {day for offer in options.values() for day in offer["quotes"]}
                for options in sites.values()
            ])
            if common:
                baskets.append(dict(herb=herb, market=market, origin=origin,
                                    offers=[offer for site in sites.values() for offer in site.values()]))
    return [g for g in groups.values() if any(len(row) >= 2 for row in g["quotes"].values())]


def render(groups, sample, now, *, baskets=None):
    check(groups, "no matching market quotes")
    payload = dict(
        generated=now.strftime("%Y-%m-%d %H:%M"),
        groups=groups,
        baskets=baskets or [],
        unitVerifiedOn=UNIT_CHECK,
        origins=sample.get("rows", []),
        originCollected=sample.get("day"),
        weekly=json.loads(WEEKLY_SAMPLE.read_text("utf-8")),
    )
    encoded = json.dumps(
        payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    template = TEMPLATE.read_text("utf-8")
    check(template.count("__SOURCE_DATA__") == 1, "invalid report template")
    return template.replace("__SOURCE_DATA__", encoded.replace("<", "\\u003c")).encode(
        "utf-8"
    )


# Both Nginx and the API mount the directory read-only. Verify both consumers
# while holding the publisher lock and restore the last report if either fails.
REMOTE_REPORT = """
import fcntl, gzip, hashlib, json, os, sys, tempfile
from pathlib import Path
from urllib.request import urlopen

data = gzip.decompress(sys.stdin.buffer.read())
digest = hashlib.sha256(data).hexdigest()
if digest != sys.argv[1]:
    raise ValueError('report checksum mismatch')
expected = json.loads(data.split(b'<script type="application/json" id="source-data">',1)[1].split(b'</script>',1)[0])
base = Path('/opt/herb-price-pipeline')
lock = open(base / 'source-reports.lock', 'a')
fcntl.flock(lock, fcntl.LOCK_EX)
root = base / 'source-reports'
root.mkdir(exist_ok=True)
target = root / 'comparison.html'
old = target.read_bytes() if target.is_file() else None

def replace(content):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
        f.write(content)
        tmp = Path(f.name)
    os.chmod(str(tmp), 0o644)
    os.replace(str(tmp), str(target))

replace(data)
try:
    with urlopen('http://127.0.0.1/source-reports/comparison.html', timeout=15) as reply:
        if hashlib.sha256(reply.read()).hexdigest() != digest:
            raise ValueError('static report mismatch')
    with urlopen('http://127.0.0.1/api/v1/sources/comparison', timeout=15) as reply:
        if json.load(reply) != expected:
            raise ValueError('market API data mismatch')
except Exception:
    if old is not None:
        replace(old)
    else:
        target.unlink()
    raise
print(json.dumps(dict(sha256=digest, path='/source-reports/comparison.html', api_verified=True)))
"""


def run(host=None, *, fetch=False):
    from scripts.comparison_extras import for_report
    from herb_price_pipeline.api.source_quotes import ComparisonData, ReportParser

    with file_lock(BASE / "comparison.lock"):
        day = datetime.now(LOCAL_TIMEZONE).date()
        sample, error = update_origins(day, fetch=fetch)
        extras, extra_error = for_report(day, fetch=fetch)
        baskets = []
        with closing(
            sqlite3.connect(LIVE.as_uri() + "?mode=ro", uri=True, timeout=60)
        ) as db:
            groups = market_groups(db, units=unit_evidence(), extras=extras, baskets=baskets)
        now = datetime.now(LOCAL_TIMEZONE)
        data = render(groups, sample, now, baskets=baskets)
        # Never replace a working report with data the public API would reject.
        parser = ReportParser()
        parser.feed(data.decode("utf-8"))
        parser.close()
        check(parser.payload and not parser.reading, "incomplete report")
        ComparisonData.model_validate_json(parser.payload)
        _atomic_write(REPORT, data)
        receipt = dict(
            generated=now.isoformat(),
            sha256=sha(data),
            groups=len(groups),
            origin_baskets=len(baskets),
            unit_verified_on=UNIT_CHECK,
            three_sources=sum(any(len(row) == 3 for row in g["quotes"].values()) for g in groups),
            origin_rows=len(sample.get("rows", [])),
            origin_collected=sample.get("day"),
            origin_error=error,
            extra_error=extra_error,
        )
        if host:
            from scripts.sync_source_quotes import send_public_data

            receipt["remote"] = send_public_data(host, REMOTE_REPORT, data)
        write(BASE / "comparison.json", receipt)
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", help="publish the public comparison via pinned SSH")
    parser.add_argument(
        "--fetch-origin", action="store_true", help="refresh origin pages and supplementary market prices"
    )
    args = parser.parse_args()
    result = run(args.host, fetch=args.fetch_origin)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(2 if result["origin_error"] or result["extra_error"] else 0)
