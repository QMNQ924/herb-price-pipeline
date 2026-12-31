"""Verify daily units directly on public ZYCTD market pages. No database writes."""

import argparse
import hashlib
import html
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://m.zyctd.com"
AGENT = "HerbPricePipeline/1.0"
CHINA = timezone(timedelta(hours=8))


def targets():
    url = (ROOT / "data/live/market.sqlite3").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(url, uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT d.code AS source, s.enabled, s.series_code AS series_id,
                   h.name AS herb, m.name AS market, r.name AS origin,
                   hs.name AS specification, s.source_params
            FROM price_series s JOIN data_source d ON s.source_id=d.id
            JOIN herb h ON h.id=s.herb_id JOIN market m ON m.id=s.market_id
            JOIN region r ON r.id=s.origin_region_id
            JOIN herb_specification hs ON hs.id=s.specification_id
        """).fetchall()
    series = {}
    peers = set()
    for row in rows:
        if row["source"] in {"kmzyw", "yt1998"}:
            peers.add((row["herb"], row["market"], row["origin"], row["specification"]))
        elif row["source"] == "zyctd" and row["enabled"]:
            item = dict(row)
            item["request"] = json.loads(item.pop("source_params"))
            series[item["series_id"]] = item
    config = ROOT / "config/external/comparison_zyctd.json"
    for item in json.loads(config.read_text(encoding="utf-8"))["series"]:
        code = item["series_id"]
        if code in series:
            raise ValueError(f"duplicate series: {code}")
        series[code] = item

    def priority(item):
        market = item["market"].replace("荷花池药市", "成都市场").replace("药市", "市场")
        matched = (item["herb"], market, item["origin"], item["specification"]) in peers
        return not matched, market != "亳州市场", item["series_id"]

    return sorted(series.values(), key=priority)


def page_url(item):
    ids = item["request"]
    if ids["productId"] != 7 or not re.fullmatch(r"zyctd-[a-z0-9-]+", item["series_id"]):
        raise ValueError("unrecognized market series")
    params = {key: int(ids[key]) for key in ("areaId", "mId", "mbsId")}
    params.update(priceType="day", mbid=int(ids["tcmId"]))
    return f"{HOST}/jiage/xq{params['mbid']}.html?" + urlencode(params)


def extract(item, body):
    """Require unique active controls and the main quote, ignoring marketplace offers."""
    text = body.decode("utf-8-sig")
    url = urlsplit(page_url(item))
    expected = sorted(parse_qsl(url.query, keep_blank_values=True))

    def one(pattern, label):
        matches = re.findall(pattern, text)
        if len(matches) != 1:
            raise ValueError(f"{label}: expected 1 match, got {len(matches)}")
        return matches[0]

    params = json.loads(one(r"window\.urlParams\s*=\s*JSON\.parse\('([^']+)'\)", "urlParams"))
    if any(str(params.get(k)) != v for k, v in expected):
        raise ValueError(f"urlParams mismatch: {params}")
    if one(r'<a class="filter-name active"[^>]*>([^<]*)</a>', "type") != "市场":
        raise ValueError("not a market quote")
    for control, label in [
        ("area-name", item["market"]),
        ("spec-name", f"{item['specification']} {item['origin']}"),
        ("time-type", "日"),
    ]:
        prefix = (rf'<li class="{control} active">\s*<a' if control != "time-type"
                  else r'<a class="time-type active"')
        href, value = one(prefix + r' href="([^"]+)">([^<]*)</a>', control)
        link = urlsplit(html.unescape(href))
        wanted = expected if control != "area-name" else [("areaId", str(params["areaId"]))]
        if (link.path != url.path or link.netloc or sorted(parse_qsl(link.query, keep_blank_values=True)) != wanted
                or " ".join(html.unescape(value).split()) != label):
            raise ValueError(f"{control} mismatch: {href} {value}, expected {label}")
    herb, price, unit, day = one(
        r'<div class="c-detail-price"[^>]*>\s*<div class="title">\s*<h1 class="left">\s*'
        r'【([^<]+?)最新价格\s*(?:&nbsp;)?\s*<span class="price-num">([\d.]+)</span>\s*'
        r'<span class="price-unit">([^<]+)</span>】\s*</h1>\s*'
        r'<div class="right">([\d-]+)</div>', "main price")
    if herb != item["herb"] or unit != "元/公斤" or not re.fullmatch(r"\d+(?:\.\d+)?", price):
        raise ValueError(f"unexpected quote: {herb} {price} {unit}")
    return dict(unit=unit, price=price, quote_date=date.fromisoformat(day).isoformat())


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def collect(folder, items, offline):
    manifest = folder / "manifest.json"
    entries = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    verified = {}
    rules = RobotFileParser()
    interval = 2
    with httpx.Client(timeout=httpx.Timeout(25, read=60), trust_env=False, follow_redirects=False) as client:
        def fetch(key, url):
            path = folder / ("robots.txt" if key == "robots" else key + ".html")
            if key in entries:
                entry = entries[key]
                content = path.read_bytes()
                if (entry["url"] != url or entry["file"] != path.name
                        or entry["sha256"] != hashlib.sha256(content).hexdigest()):
                    raise RuntimeError(f"evidence mismatch: {key}")
            else:
                if offline:
                    raise RuntimeError(f"missing evidence: {key}")
                if key != "robots":
                    if not rules.can_fetch(AGENT, url):
                        raise RuntimeError(f"robots excluded {url}")
                    time.sleep(interval)
                request = httpx.Request("GET", url, headers={"User-Agent": AGENT})
                response = client.send(request)
                content = response.content
                entry = entries[key] = dict(
                    url=url, status=response.status_code, fetched_at=datetime.now(CHINA).isoformat(),
                    file=path.name, sha256=hashlib.sha256(content).hexdigest())
                path.write_bytes(content)
                save_json(manifest, entries)
            status = entry["status"]
            if status != 200 and not (key == "robots" and status in {404, 410}):
                raise RuntimeError(f"stopped at HTTP {status}: {key}")
            if re.search(r"<title[^>]*>[^<]*(?:验证|安全检查|登录)|访问过于频繁|请完成以下验证|请输入验证码|请先登录",
                         content.decode("utf-8", errors="replace")):
                raise RuntimeError(f"access challenge: {key}")
            return content

        robots = fetch("robots", HOST + "/robots.txt")
        if entries["robots"]["status"] == 200:
            robots_text = robots.decode("utf-8-sig")
            if "<html" in robots_text.lower():
                raise RuntimeError("unexpected robots page")
            rules.parse(robots_text.splitlines())
            rate = rules.request_rate(AGENT)
            interval = max(interval, rules.crawl_delay(AGENT) or 0,
                           rate.seconds / rate.requests if rate and rate.requests else 0)
        else:
            rules.allow_all = True
        for i, item in enumerate(items, 1):
            code = item["series_id"]
            url = page_url(item)
            cached = code in entries
            body = fetch(code, url)
            if b"window.urlParams" not in body:
                raise RuntimeError(f"unexpected response, stopped: {code}")
            record = entries[code]
            identity = {k: item[k] for k in ("herb", "market", "origin", "specification", "request")}
            if offline and record.get("identity") != identity:
                raise RuntimeError(f"series identity changed: {code}")
            record["identity"] = identity
            try:
                quote = extract(item, body)
            except ValueError as error:
                record.pop("quote", None)
                record["error"] = str(error)
                print(code, str(error), flush=True)
            else:
                if offline and (record.get("quote") != quote or "error" in record):
                    raise RuntimeError(f"quote differs from evidence: {code}")
                record.pop("error", None)
                record["quote"] = quote
                verified[code] = quote["unit"]
            if not offline and not cached:
                save_json(manifest, entries)
                save_json(folder / "verified.json", verified)
            if i % 10 == 0 or i == len(items):
                print(f"{i}/{len(items)} checked, {len(verified)} verified", flush=True)
    if offline:
        if json.loads((folder / "verified.json").read_text(encoding="utf-8")) != verified:
            raise RuntimeError("verified.json differs from the replayed evidence")
    else:
        save_json(manifest, entries)
        save_json(folder / "verified.json", verified)
    return len(verified) == len(items)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=date.fromisoformat, help="offline verification of an existing evidence set")
    args = parser.parse_args()
    day = args.replay or datetime.now(CHINA).date()
    directory = ROOT / "data/daily_sources/units/zyctd" / day.isoformat()
    if not args.replay:
        directory.mkdir(parents=True, exist_ok=True)
    return 0 if collect(directory, targets(), bool(args.replay)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
