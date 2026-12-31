"""Verify Bozhou daily series units against YT1998's public current price table.

Run once per local day as needed. --replay YYYY-MM-DD validates a saved batch
offline. No price series, history, or server state is changed.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys
from urllib.robotparser import RobotFileParser

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.update_source_quotes import (
    BASE,
    LOCAL_TIMEZONE,
    catalogue,
    check,
    sha,
    write,
)
from herb_price_pipeline.multisource.client import PublicClient, StopCollection
from herb_price_pipeline.storage import _atomic_write

ROOT = BASE / "units" / "yt1998"
SITE = "https://www.yt1998.com"
PAGE = SITE + "/priceInfo.html"
API = SITE + "/price/nowDayPriceQ!getPriceList.do"
FIELDS = ("ycnam", "market", "chandi", "guige")


def targets():
    result = defaultdict(dict)
    for code, (identity, request) in catalogue().items():
        if identity["source"] != "yt1998":
            continue
        p = request["params"]
        name = p["ycnam"]  # The source name for 牛膝 is 怀牛膝.
        key = tuple(p[field] for field in FIELDS)
        check(
            identity["frequency"] == "daily"
            and identity["market"] == "亳州市场"
            and p["market"] == "1"
            and key not in result[name],
            code,
        )
        result[name][key] = code
    return result


def price_params(name):
    return dict(
        ycnam=name,
        market="1",
        leibie="",
        istoday="0",
        spices="",
        tea="",
        logo_flg="",
        jcpz_flg="",
        paramName="",
        paramValue="",
        pageIndex="0",
        pageSize="20",
    )


def match(body, expected, day):
    payload = json.loads(body)
    check(payload.get("state") == "ok", "unexpected response status")
    rows = payload["data"]
    check(
        isinstance(rows, list) and int(payload["total"]) == len(rows) <= 20,
        "incomplete or paginated price table",
    )
    found = defaultdict(list)
    for row in rows:
        key = tuple(row[field] for field in FIELDS)
        if key in expected:
            found[key].append(row)
    verified, excluded = {}, {}
    for key, code in expected.items():
        hits = found[key]
        if len(hits) != 1:
            excluded[code] = "missing" if not hits else "ambiguous"
            continue
        row = hits[0]
        try:
            price = Decimal(str(row.get("pri")))
            valid = price.is_finite() and price > 0
        except InvalidOperation:
            valid = False
        if (
            not valid
            or row.get("shichang") != "亳州"
            or row.get("dtm") != day.isoformat()
            or row.get("jgdw") != "元/kg"
        ):
            excluded[code] = "check market, price, date, or unit"
            continue
        verified[code] = row["jgdw"]
    return verified, excluded


def evidence(folder, day, client, name, params):
    filename = sha(name.encode())[:20] + ".json"
    path = folder / "raw" / filename
    receipt = path.with_suffix(".meta")
    request = dict(
        method="POST", url=API, referer=PAGE, params=params, raw_path="raw/" + filename
    )
    if receipt.exists():
        meta = json.loads(receipt.read_text("utf-8"))
        body = path.read_bytes()
        check(
            all(meta.get(k) == v for k, v in request.items())
            and meta["sha256"] == sha(body)
            and meta["http_status"] == 200
            and datetime.fromisoformat(meta["fetched_at"])
            .astimezone(LOCAL_TIMEZONE)
            .date()
            == day,
            "receipt mismatch: " + name,
        )
    else:
        check(client is not None and not path.exists(), "missing receipt: " + name)
        response = client.fetch(API, params, referer=PAGE)
        when = datetime.now(LOCAL_TIMEZONE)
        check(
            when.date() == day and response.status_code == 200,
            "invalid collection day or status",
        )
        body = response.content
        meta = dict(
            **request,
            sha256=sha(body),
            fetched_at=when.isoformat(),
            http_status=response.status_code,
        )
        _atomic_write(path, body)
        write(receipt, meta)
    return body, meta


def verify(day, client=None):
    groups = targets()
    folder = ROOT / day.isoformat()
    check(not (folder / "stopped.json").exists(), "collection previously stopped")
    verified, excluded, receipts = {}, {}, []
    if client is not None:
        rules = client.fetch(SITE + "/robots.txt")
        robot = RobotFileParser()
        robot.parse(rules.text.lstrip("\ufeff").splitlines())
        if not robot.can_fetch("Mozilla/5.0", API):
            raise StopCollection("robots exclusion")
    for i, (name, group) in enumerate(sorted(groups.items()), 1):
        body, receipt = evidence(folder, day, client, name, price_params(name))
        receipts.append(receipt)
        ok, bad = match(body, group, day)
        verified.update(ok)
        excluded.update(bad)
        if client is not None:
            print(f"{i}/{len(groups)} {name} {len(ok)}/{len(group)}", flush=True)
    manifest = dict(
        day=str(day), requests=receipts, verified=len(verified), excluded=excluded
    )
    for file, obj in (
        ("manifest.json", manifest),
        ("verified.json", dict(sorted(verified.items()))),
    ):
        path = folder / file
        if client is None or path.exists():
            check(
                json.loads(path.read_text("utf-8")) == obj, "result mismatch: " + file
            )
        else:
            write(path, obj)
    print(day, len(groups), Counter(verified.values()), "excluded:", len(excluded))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=date.fromisoformat, metavar="YYYY-MM-DD")
    args = parser.parse_args()
    if args.replay:
        verify(args.replay)
    else:
        today = datetime.now(LOCAL_TIMEZONE).date()
        if (ROOT / str(today) / "verified.json").exists():
            verify(today)
        else:
            try:
                with PublicClient() as public_client:
                    verify(today, public_client)
            except StopCollection as exc:
                write(ROOT / str(today) / "stopped.json", {"error": str(exc)})
                raise
