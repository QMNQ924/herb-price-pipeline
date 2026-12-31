"""Daily refresh of the verified public catalogue. One serial client per source."""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from threading import Lock
import sqlite3
import sys
from urllib.robotparser import RobotFileParser
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from herb_price_pipeline.daily_market import LOCAL_TIMEZONE, database_lock
from herb_price_pipeline.multisource.client import PublicClient, StopCollection
from herb_price_pipeline.multisource.parsers import parse_km, parse_yt, with_id
from herb_price_pipeline.multisource.storage import _validate_price_request
from herb_price_pipeline.runtime_lock import file_lock
from herb_price_pipeline.storage import _atomic_write

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "data/live/market.sqlite3"
BASE = ROOT / "data/daily_sources"
EXPECTED = {"kmzyw": 762, "yt1998": 150}
IMPORT_LOCK = Lock()
# parse_yt excludes the two historical ambiguous observations entirely.
QUARANTINED = {
    "yt1998-dc7d44357d46c4ba7313": {"2024-10-17"},
    "yt1998-2e5a16441a7a4007aa35": {"2024-10-17"},
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    _atomic_write(
        path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    )


def catalogue():
    data = ROOT / "data"
    paths = [
        data / "multisource_expanded" / b
        for b in (
            "20261029T103239564536Z",
            "20261029T103239576341Z",
            "20261029T115649986356Z",
        )
    ]
    paths += [
        data / "chuanbeimu_multisource/kmzyw/20261029T172018809934Z",
        data / "chuanbeimu_multisource/yt1998/20261029T171951369283Z",
    ]
    with closing(sqlite3.connect(LIVE.as_uri() + "?mode=ro", uri=True)) as db:
        expected = {
            r[0]: r[1:]
            for r in db.execute("""
          SELECT s.series_code,d.code,h.name,m.name,r.name,sp.name,coalesce(s.source_unit,''),'daily'
          FROM price_series s JOIN data_source d ON s.source_id=d.id JOIN herb h ON h.id=s.herb_id
          JOIN market m ON m.id=s.market_id JOIN region r ON r.id=s.origin_region_id
          JOIN herb_specification sp ON sp.id=s.specification_id
          WHERE d.code IN ('kmzyw','yt1998') AND s.enabled=0
          UNION ALL SELECT s.series_code,d.code,h.name,'',r.name,sp.name,s.source_unit,'monthly'
          FROM source_monthly_series s JOIN data_source d ON s.source_id=d.id JOIN herb h ON h.id=s.herb_id
          JOIN region r ON r.id=s.origin_region_id JOIN herb_specification sp ON sp.id=s.specification_id""")
        }
    specs = {}
    for path in paths:
        manifest = json.loads((path / "manifest.json").read_text("utf-8"))
        requests = {v["raw_path"]: v for v in manifest["requests"]}
        for identity in manifest["series"]:
            code = identity["series_id"]
            entry = requests[identity["raw_path"]]
            _validate_price_request(entry, identity)
            check(
                with_id(identity)["series_id"] == code
                and expected[code]
                == tuple(
                    identity[k]
                    for k in (
                        "source",
                        "herb",
                        "market",
                        "origin",
                        "specification",
                        "unit",
                        "frequency",
                    )
                ),
                code,
            )
            check(
                entry["referer"] == identity["page_url"]
                and urlsplit(entry["referer"]).hostname
                == urlsplit(entry["url"]).hostname,
                code,
            )
            specs[code] = (identity, entry)
    check(
        specs.keys() == expected.keys()
        and Counter(v[0]["source"] for v in specs.values()) == EXPECTED,
        "catalogue mismatch",
    )
    return specs


def parse(identity, content, day):
    parser = parse_yt if identity["source"] == "yt1998" else parse_km
    rows, audit = parser(json.loads(content), identity, date(2020, 1, 1), day)
    conflicts = set(audit["conflict_dates"]) - QUARANTINED.get(
        identity["series_id"], set()
    )
    check(rows and not conflicts and not audit["invalid_rows"], "invalid price history")
    check(
        all(
            Decimal(r["price"]) < 10**8
            and Decimal(r["price"]).as_tuple().exponent >= -4
            for r in rows
        ),
        "price precision",
    )
    return rows


def fetch(client, identity, entry, day, folder):
    code = identity["series_id"]
    raw, receipt = folder / (code + ".json"), folder / (code + ".meta")
    if receipt.exists():
        meta = json.loads(receipt.read_text("utf-8"))
        body = raw.read_bytes()
        check(
            meta["sha256"] == sha(body)
            and meta["day"] == day.isoformat()
            and meta["size"] == len(body)
            and meta["path"] == raw.relative_to(ROOT).as_posix()
            and meta["params"] == entry["params"]
            and meta["url"] == entry["url"],
            "receipt mismatch",
        )
        rows = parse(identity, body, day)
    else:
        check(not raw.exists(), "missing receipt for existing raw evidence: " + code)
        response = client.fetch(
            entry["url"],
            entry["params"],
            encode_depth=entry["encode_uri_depth"],
            referer=entry["referer"],
        )
        body = response.content
        when = datetime.now(LOCAL_TIMEZONE)
        check(when.date() == day, "collection crossed midnight")
        rows = parse(identity, body, day)
        meta = dict(
            day=str(day),
            sha256=sha(body),
            size=len(body),
            url=entry["url"],
            params=entry["params"],
            fetched_at=when.astimezone(timezone.utc)
            .replace(tzinfo=None)
            .isoformat(" "),
            path=raw.relative_to(ROOT).as_posix(),
        )
        _atomic_write(raw, body)
        write(receipt, meta)
    return meta, rows


def batch_root(backfill):
    return BASE / "backfill" if backfill else BASE


def collect(source, specs, day, probe=False, *, backfill=False):
    folder = batch_root(backfill) / ("probe" if probe else "runs") / str(day) / source
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / "collection.json"
    if receipt.exists():
        previous = json.loads(receipt.read_text("utf-8"))
        check(not previous.get("stopped"), str(previous.get("errors")))
    result = dict(
        source=source, day=str(day), requested=EXPECTED[source], completed=0, errors={}
    )
    seen = set()
    with PublicClient() as client:
        host = "www.kmzyw.com.cn" if source == "kmzyw" else "www.yt1998.com"
        robot = None
        for code, (identity, entry) in specs.items():
            if identity["source"] != source or (
                probe and identity["frequency"] in seen
            ):
                continue
            seen.add(identity["frequency"])
            try:
                if not (folder / (code + ".meta")).exists():
                    if robot is None:
                        rules = client.fetch("https://" + host + "/robots.txt")
                        robot = RobotFileParser()
                        robot.parse(rules.text.lstrip("\ufeff").splitlines())
                    if not robot.can_fetch("Mozilla/5.0", entry["url"]):
                        raise StopCollection("robots exclusion")
                meta, rows = fetch(client, identity, entry, day, folder)
                result["completed"] += 1
                if probe:
                    print(
                        source,
                        identity["frequency"],
                        len(rows),
                        rows[-1]["quote_date"],
                        flush=True,
                    )
                if result["completed"] % 25 == 0:
                    write(folder / "progress.json", result)
            except StopCollection as exc:
                result["stopped"] = True
                result["errors"][code] = str(exc)
                break
            except Exception as exc:
                result["errors"][code] = str(exc)[:200]
                if isinstance(exc, ValueError):
                    result["stopped"] = True
                    break
                if robot is None or len(result["errors"]) >= 5:
                    break
    write(folder / "collection.json", result)
    check(
        not result["errors"]
        and result["completed"] == (len(seen) if probe else EXPECTED[source]),
        str(result)[:700],
    )
    return result


def setup_monthly(db):
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_monthly_updates'"
    ).fetchone():
        return
    sql = db.execute(
        "SELECT sql FROM sqlite_master WHERE name='market_quotes_all'"
    ).fetchone()[0]
    fields = "s.relative_path,s.sha256,s.fetched_at"
    check(
        sql.count(fields) == 1
        and sql.rstrip().endswith(
            "JOIN source_monthly_observation p USING(series_code)"
        ),
        "unexpected monthly view definition",
    )
    db.execute("""CREATE TABLE source_monthly_updates(
        id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES ingest_run(id),
        series_code TEXT NOT NULL, quote_month TEXT NOT NULL, old_price NUMERIC, price NUMERIC NOT NULL,
        partial_month INTEGER NOT NULL, relative_path TEXT NOT NULL, sha256 TEXT NOT NULL, fetched_at TEXT NOT NULL,
        FOREIGN KEY(series_code,quote_month) REFERENCES source_monthly_observation(series_code,quote_month),
        UNIQUE(series_code,quote_month,run_id))""")
    db.execute("DROP VIEW market_quotes_all")
    db.execute(
        sql.replace(
            fields,
            "coalesce(u.relative_path,s.relative_path),coalesce(u.sha256,s.sha256),coalesce(u.fetched_at,s.fetched_at)",
        )
        + """ LEFT JOIN source_monthly_updates u ON u.id=(SELECT id FROM source_monthly_updates v
            WHERE v.series_code=p.series_code AND v.quote_month=p.quote_month ORDER BY run_id DESC LIMIT 1)"""
    )


def check_extension(code, previous, rows, day):
    """The normalized rows are sorted and unique. Only require newly covered periods."""
    monthly = len(previous) == 7
    width = len(previous)
    latest = rows[-1]["quote_date"][:width]
    check(latest >= previous, "coverage regressed: " + code)
    yesterday = (day - timedelta(days=1)).isoformat()[:width]
    check(latest >= yesterday, f"stale history: {code} through {latest}")
    if monthly:
        expected = (
            (int(latest[:4]) - int(previous[:4])) * 12
            + int(latest[5:])
            - int(previous[5:])
        )
    else:
        expected = (date.fromisoformat(latest) - date.fromisoformat(previous)).days
    added = sum(row["quote_date"][:width] > previous for row in rows)
    check(
        added == expected,
        f"missing {expected - added} periods: {code} after {previous}",
    )


def apply_series(db, run, code, meta, rows, day, result):
    when = meta["fetched_at"]
    identity = db.execute(
        """SELECT id,source_unit,unit_status FROM price_series
                             WHERE series_code=? AND enabled=0""",
        (code,),
    ).fetchone()
    if not identity:
        old = {
            d: (Decimal(str(p)), part)
            for d, p, part in db.execute(
                "SELECT quote_month,source_price,partial_month FROM source_monthly_observation WHERE series_code=?",
                (code,),
            )
        }
        check(old, "missing monthly history: " + code)
        check_extension(code, max(old), rows, day)
        for row in rows:
            month, price = row["quote_date"][:7], row["price"]
            partial = int(month == day.isoformat()[:7])
            previous = old.get(month)
            if previous == (Decimal(price), partial):
                continue
            db.execute(
                """INSERT INTO source_monthly_observation VALUES(?,?,?,?)
                ON CONFLICT(series_code,quote_month) DO UPDATE SET
                source_price=excluded.source_price,partial_month=excluded.partial_month""",
                (code, month, price, partial),
            )
            db.execute(
                """INSERT INTO source_monthly_updates(run_id,series_code,quote_month,old_price,
                price,partial_month,relative_path,sha256,fetched_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    run,
                    code,
                    month,
                    str(previous[0]) if previous else None,
                    price,
                    partial,
                    meta["path"],
                    meta["sha256"],
                    when,
                ),
            )
            result[
                "inserted"
                if not previous
                else "revised"
                if Decimal(price) != previous[0]
                else "finalized"
            ] += 1
        return
    sid, unit, status = identity
    old = {
        d: (oid, Decimal(str(p)))
        for d, oid, p in db.execute(
            "SELECT quote_date,id,source_price FROM price_observation WHERE series_id=?",
            (sid,),
        )
    }
    check(old, "missing daily history: " + code)
    check_extension(code, max(old), rows, day)
    artifact = db.execute(
        """INSERT INTO raw_artifact(run_id,series_id,relative_path,sha256,file_size,
        fetched_at,content_type) VALUES(?,?,?,?,?,?,'application/json')""",
        (run, sid, meta["path"], meta["sha256"], meta["size"], when),
    ).lastrowid
    additions = []
    for row in rows:
        d, price = row["quote_date"], row["price"]
        if d not in old:
            additions.append(
                (sid, d, price, unit, status, artifact, when, when, when, when)
            )
        elif old[d][1] != Decimal(price):
            oid, prior = old[d]
            db.execute(
                """INSERT INTO price_revision(observation_id,discovered_run_id,old_source_price,
                new_source_price,old_source_unit,new_source_unit,discovered_at) VALUES(?,?,?,?,?,?,?)""",
                (oid, run, str(prior), price, unit, unit, when),
            )
            db.execute(
                """UPDATE price_observation SET source_price=?,raw_artifact_id=?,
                updated_at=?,last_seen_at=? WHERE id=?""",
                (price, artifact, when, when, oid),
            )
            result["revised"] += 1
    db.executemany(
        """INSERT INTO price_observation(series_id,quote_date,source_price,source_unit,unit_status,
        raw_artifact_id,first_seen_at,last_seen_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        additions,
    )
    result["inserted"] += len(additions)


def ingest(db, source, day, records, *, backfill=False):
    daily_code = f"source-{source}-{day}"
    run_code = daily_code + "-backfill" if backfill else daily_code
    existing = db.execute(
        """SELECT status,success_count,inserted_observation_count,revised_observation_count
        FROM ingest_run WHERE run_code=?""",
        (run_code,),
    ).fetchone()
    if existing:
        check(
            existing[0] == "success" and existing[1] == len(records),
            "previous import incomplete",
        )
        return dict(
            status="already_complete", inserted=existing[2], revised=existing[3]
        )
    check(
        not db.execute(
            """SELECT 1 FROM ingest_run WHERE run_code LIKE ?
               AND (substr(run_code,1,length(?)) > ? OR (? AND run_code=?))""",
            ("source-" + source + "-%", daily_code, daily_code, backfill, daily_code),
        ).fetchone(),
        "newer batch already present",
    )
    result = Counter(inserted=0, revised=0, finalized=0)
    setup_monthly(db)
    run = db.execute(
        """INSERT INTO ingest_run(run_code,task_type,status,started_at,requested_series_count,
        success_count,failed_count,skipped_count,inserted_observation_count,revised_observation_count)
        VALUES(?,'import','running',datetime('now'),?,0,0,0,0,0)""",
        (run_code, len(records)),
    ).lastrowid
    for code, (meta, rows) in records.items():
        apply_series(db, run, code, meta, rows, day, result)
    db.execute(
        """UPDATE ingest_run SET status='success',success_count=?,inserted_observation_count=?,
        revised_observation_count=?,finished_at=datetime('now') WHERE id=?""",
        (len(records), result["inserted"], result["revised"], run),
    )
    return dict(result, status="success")


def refresh(source, specs, day, backfill=False):
    result = collect(source, specs, day, backfill=backfill)
    folder = batch_root(backfill) / "runs" / str(day) / source
    records = {}
    for code, (identity, entry) in specs.items():
        if identity["source"] == source:
            check((folder / (code + ".meta")).exists(), "missing receipt")
            records[code] = fetch(None, identity, entry, day, folder)
    check(
        len(records) == EXPECTED[source] and datetime.now(LOCAL_TIMEZONE).date() == day,
        "incomplete or expired batch",
    )
    result["latest_by_frequency"] = {}
    for code, (_, rows) in records.items():
        freq = specs[code][0]["frequency"]
        latest = rows[-1]["quote_date"][: 7 if freq == "monthly" else 10]
        dates = result["latest_by_frequency"].setdefault(freq, {})
        dates[latest] = dates.get(latest, 0) + 1
    with (
        IMPORT_LOCK,
        database_lock(LIVE),
        closing(
            sqlite3.connect(LIVE.as_uri() + "?mode=rw", uri=True, timeout=60)
        ) as db,
    ):
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA cache_size=-131072")
        with db:
            db.execute("BEGIN IMMEDIATE")
            result["import"] = ingest(db, source, day, records, backfill=backfill)
    write(folder / "result.json", result)
    return result


def published(day, host, backfill=False):
    receipt = batch_root(backfill) / "latest.json"
    snapshot = BASE / "public.sqlite3"
    if not host or not receipt.exists() or not snapshot.exists():
        return False
    report = json.loads(receipt.read_text("utf-8"))
    publication = report.get("snapshot", {})
    remote = publication.get("remote", {})
    return (
        report.get("day") == str(day)
        and report.get("host") == host
        and report.get("errors") == {}
        and all(
            report["sources"].get(s, {}).get("completed") == n
            for s, n in EXPECTED.items()
        )
        and remote.get("mode") == "apply"
        and remote.get("sha256")
        == publication.get("sha256")
        == sha(snapshot.read_bytes())
    )


def refresh_comparison(host):
    from scripts import source_comparison

    try:
        result = source_comparison.run(host, fetch=True)
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result["origin_error"] or result.get("extra_error") else 0
    except Exception as exc:
        write(
            BASE / "comparison_error.json",
            {
                "at": datetime.now(LOCAL_TIMEZONE).isoformat(),
                "error": str(exc)[:400],
            },
        )
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--probe",
        action="store_true",
        help="one request per frequency, no live database writes",
    )
    parser.add_argument(
        "--host", help="publish verified quotes via the existing pinned SSH connection"
    )
    parser.add_argument(
        "--backfill", action="store_true", help="use a separate catch-up batch"
    )
    parser.add_argument(
        "--scheduled", action="store_true", help="isolate missed runs before 18:00"
    )
    args = parser.parse_args()
    if args.probe and (args.host or args.backfill or args.scheduled):
        parser.error("probes cannot publish or import")
    now = datetime.now(LOCAL_TIMEZONE)
    day = now.date()
    backfill = args.backfill or (args.scheduled and now.hour < 18)
    result = dict(
        day=str(day), host=args.host, backfill=backfill, sources={}, errors={}
    )
    with file_lock(BASE / "daily.lock"):
        if published(day, args.host, backfill):
            print("Verified same-day publication already complete")
            return refresh_comparison(args.host) if args.scheduled else 0
        specs = catalogue()
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = {
                s: (
                    pool.submit(collect, s, specs, day, True)
                    if args.probe
                    else pool.submit(refresh, s, specs, day, backfill)
                )
                for s in EXPECTED
            }
            for s, future in tasks.items():
                try:
                    result["sources"][s] = future.result()
                except Exception as exc:
                    result["errors"][s] = str(exc)[:900]
        if not args.probe:
            if result["sources"]:
                from scripts.sync_source_quotes import publish

                try:
                    result["snapshot"] = publish(args.host, bool(args.host))
                except Exception as exc:
                    result["errors"]["publish"] = str(exc)[:300]
            write(batch_root(backfill) / "latest.json", result)
    print(json.dumps(result, ensure_ascii=False))
    if args.scheduled and "snapshot" in result:
        if refresh_comparison(args.host):
            return 2
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
