"""Load audited October market snapshots into the local SQLite database. Default: in-memory trial."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from herb_price_pipeline.daily_market import database_configuration, database_lock
from herb_price_pipeline.database.dimension_codes import generated_dimension_code
from herb_price_pipeline.runtime_lock import file_lock

DATA = ROOT / "data"
LIVE = DATA / "live/market.sqlite3"
AUDIT = DATA / "multisource_expansion_audits/20261029T115859762534Z"
RUN = "archive-20261029-multisource-31"
COUNTS = {("kmzyw", "daily"): 235033, ("yt1998", "daily"): 160052, ("kmzyw", "monthly"): 4130}
FILES = {
    AUDIT / "expanded_prices.csv": "3cbf36586debf7b6c863da1b27a99567c3e04beb358eefeefcea9de92080889b",
    DATA / "chuanbeimu_multisource/kmzyw/20261029T172018809934Z/prices.csv":
        "3acd2375cfb88e0c787191be73674fd3f5f6e48fc683b1f50a54ee0d40848751",
    DATA / "chuanbeimu_multisource/yt1998/20261029T171951369283Z/prices.csv":
        "bf1601f27b8544628b5ea1b786b147bf15ad7da67d7d38aa2053197d41e1ae5f",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_inputs():
    metadata = json.loads((AUDIT / "expanded_prices.metadata.json").read_text("utf-8"))
    dirs = {}
    for batch, item in metadata["source_batches"].items():
        folder = DATA / "multisource_expanded" / batch
        require(digest(folder / "manifest.json") == item["manifest_sha256"], batch)
        dirs[batch] = folder
    for f in FILES:
        if f.name == "prices.csv":
            dirs[f.parent.name] = f.parent
    manifests = {b: json.loads((d / "manifest.json").read_text("utf-8")) for b, d in dirs.items()}
    values = defaultdict(list)
    info = {}
    counts = Counter()
    for path, expected in FILES.items():
        require(digest(path) == expected, path)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for r in csv.DictReader(stream):
                sid, source, freq = r["series_id"], r["source"], r["frequency"]
                batch = r.get("input_batch", path.parent.name)
                day, price = r.pop("quote_date"), r.pop("price")
                require(info.setdefault(sid, (r, batch)) == (r, batch), sid)
                require(Decimal(0) < Decimal(price) < 10**8 and Decimal(price).as_tuple().exponent >= -4, price)
                require(date.fromisoformat(day).isoformat() == day and day <= "2026-10-29", day)
                require(freq == "daily" or day.endswith("-01"), day)
                values[sid].append((day, price))
                counts[source, freq] += 1
    require(counts == COUNTS and len(info) == 912, counts)
    for sid, (r, batch) in info.items():
        raw = (dirs[batch] / r["raw_path"]).resolve()
        require(raw.is_relative_to(dirs[batch].resolve()) and raw.suffix == ".json", raw)
        require(manifests[batch]["artifacts"][r["raw_path"]] == r["raw_sha256"] == digest(raw), raw)
        require((r["unit"], r["unit_status"]) == (("元/千克", "known") if r["source"] == "kmzyw"
                                                 else ("", "unknown")), sid)
        require(bool(r["market"]) == (r["frequency"] == "daily"), sid)
        require(r["quote_type"] == ("market_quote" if r["market"] else "source_monthly_quote"), sid)
        require(r["availability_status"] == "unknown" and not r["known_from"], sid)
        r["path"] = raw.relative_to(ROOT).as_posix()
        r["size"] = raw.stat().st_size
        values[sid].sort()
        require(len({d for d, _ in values[sid]}) == len(values[sid]), sid)
    return info, values


# Source-supplied monthly prices have no market. Never impute a daily quote or invent a market.
SCHEMA = [
    """CREATE TABLE source_monthly_series(
        series_code TEXT PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES ingest_run(id),
        source_id INTEGER NOT NULL REFERENCES data_source(id), herb_id INTEGER NOT NULL REFERENCES herb(id),
        origin_region_id INTEGER NOT NULL REFERENCES region(id),
        specification_id INTEGER NOT NULL REFERENCES herb_specification(id),
        source_unit TEXT NOT NULL, input_batch TEXT NOT NULL, relative_path TEXT NOT NULL,
        sha256 TEXT NOT NULL, fetched_at TEXT NOT NULL,
        UNIQUE(source_id,herb_id,origin_region_id,specification_id))""",
    """CREATE TABLE source_monthly_observation(
        series_code TEXT NOT NULL REFERENCES source_monthly_series(series_code),
        quote_month TEXT NOT NULL CHECK(length(quote_month)=7),
        source_price NUMERIC NOT NULL CHECK(source_price>0),
        partial_month INTEGER NOT NULL CHECK(partial_month IN (0,1)),
        PRIMARY KEY(series_code,quote_month)) WITHOUT ROWID""",
    """CREATE VIEW market_quotes_all AS
       SELECT d.code source, s.series_code, h.name herb, m.name market, r.name origin,
              sp.name specification, 'daily' frequency, p.quote_date period, p.source_price price,
              p.source_unit unit, p.unit_status, NULL partial_month, s.enabled live,
              a.relative_path raw_path, a.sha256 raw_sha256, a.fetched_at
       FROM price_series s JOIN data_source d ON s.source_id=d.id JOIN herb h ON h.id=s.herb_id
       JOIN region r ON r.id=s.origin_region_id JOIN herb_specification sp ON sp.id=s.specification_id
       JOIN market m ON m.id=s.market_id JOIN price_observation p ON p.series_id=s.id
       LEFT JOIN raw_artifact a ON a.id=p.raw_artifact_id
       UNION ALL
       SELECT d.code,s.series_code,h.name,NULL,r.name,sp.name,'monthly',p.quote_month,p.source_price,
              s.source_unit,'verified',p.partial_month,0,s.relative_path,s.sha256,s.fetched_at
       FROM source_monthly_series s JOIN data_source d ON s.source_id=d.id JOIN herb h ON h.id=s.herb_id
       JOIN region r ON r.id=s.origin_region_id JOIN herb_specification sp ON sp.id=s.specification_id
       JOIN source_monthly_observation p USING(series_code)""",
]


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(" ")


def insert(db, table, **row):
    return db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                      tuple(row.values())).lastrowid


def populate(db, info, values):
    stamp = now()
    ts = dict(created_at=stamp, updated_at=stamp)
    for sql in SCHEMA:
        db.execute(sql)
    run = insert(db, "ingest_run", run_code=RUN, task_type="import", started_at=stamp, status="running",
                 requested_series_count=len(info), success_count=0, failed_count=0, skipped_count=0,
                 inserted_observation_count=0, revised_observation_count=0)
    sources = {code: insert(db, "data_source", code=code, name=name, enabled=1, **ts)
               for code, name in (("kmzyw", "康美中药网"), ("yt1998", "药通网"))}

    def dimension(table, name):
        found = db.execute(f"SELECT id FROM {table} WHERE name=?", (name,)).fetchall()
        require(len(found) <= 1, name)
        if found:
            return found[0][0]
        extra = {"level": "source"} if table == "region" else {"enabled": 1}
        code = "chuanbeimu" if table == "herb" and name == "川贝母" else generated_dimension_code(table, name)
        return insert(db, table, code=code, name=name, **extra, **ts)

    for sid, (r, batch) in sorted(info.items()):
        herb = dimension("herb", r["herb"])
        region = dimension("region", r["origin"])
        spec = db.execute("SELECT id FROM herb_specification WHERE herb_id=? AND name=?",
                          (herb, r["specification"])).fetchone()
        spec_id = spec[0] if spec else insert(db, "herb_specification", herb_id=herb, name=r["specification"], **ts)
        cols = dict(series_code=sid, source_id=sources[r["source"]], herb_id=herb, origin_region_id=region,
                    specification_id=spec_id, source_unit=r["unit"] or None)
        fetched = datetime.fromisoformat(r["fetched_at"]).astimezone(timezone.utc).replace(tzinfo=None).isoformat(" ")
        raw = dict(run_id=run, relative_path=r["path"], sha256=r["raw_sha256"], fetched_at=fetched)
        rows = values[sid]
        if r["frequency"] == "monthly":
            insert(db, "source_monthly_series", **cols, **raw, input_batch=batch)
            db.executemany("INSERT INTO source_monthly_observation VALUES (?,?,?,?)",
                           [(sid, d[:7], p, int(d[:7] == "2026-10")) for d, p in rows])
            continue
        status = "verified" if r["unit"] else "unknown"
        params = dict(frequency="daily", input_batch=batch, quote_type=r["quote_type"],
                      availability_status="unknown", archive=True)
        # enabled=1 is reserved for the live daily collector and frozen prediction catalog.
        series = insert(db, "price_series", **cols, market_id=dimension("market", r["market"]), enabled=0,
                        source_params=json.dumps(params), unit_status=status, **ts)
        artifact = insert(db, "raw_artifact", **raw, file_size=r["size"], content_type="application/json",
                          series_id=series)
        db.executemany("""INSERT INTO price_observation
            (series_id,quote_date,source_price,source_unit,unit_status,raw_artifact_id,
             first_seen_at,last_seen_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            [(series, d, p, cols["source_unit"], status, artifact, fetched, fetched, stamp, stamp) for d,p in rows])
        dates = [date.fromisoformat(d) for d, _ in rows]
        gaps = [(b-a).days-1 for a, b in zip(dates, dates[1:])]
        prices = [Decimal(p) for _, p in rows]
        insert(db, "series_quality", run_id=run, series_id=series, record_count=len(rows),
               first_date=rows[0][0], last_date=rows[-1][0], missing_day_count=sum(gaps),
               longest_gap_days=max(gaps, default=0), duplicate_count=0, conflict_count=0, isolated_count=0,
               distinct_price_count=len(set(prices)), price_change_count=sum(a != b for a,b in zip(prices, prices[1:])))
    db.execute("""UPDATE ingest_run SET finished_at=?,status='success',success_count=?,
                  inserted_observation_count=? WHERE id=?""", (now(), len(info), sum(COUNTS.values()), run))


def verify(db, info, values):
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "integrity")
    require(not db.execute("PRAGMA foreign_key_check").fetchone(), "foreign keys")
    counts = Counter()
    seen = Counter()
    for src, sid, herb, market, origin, spec, freq, period, price, unit, status, partial, live, raw, sha, fetched in db.execute(
            """SELECT * FROM market_quotes_all WHERE source IN ('kmzyw','yt1998')
               ORDER BY series_code,period"""):
        r = info[sid][0]
        day, expected = values[sid][seen[sid]]
        require((src, herb, market or "", origin, spec, freq, unit or "", raw, sha, live) ==
                (r["source"], r["herb"], r["market"], r["origin"], r["specification"], r["frequency"],
                 r["unit"], r["path"], r["raw_sha256"], 0), sid)
        require(period == (day if freq == "daily" else day[:7]) and Decimal(str(price)) == Decimal(expected), sid)
        require(partial == (int(period == "2026-10") if freq == "monthly" else None), sid)
        require(status == ("verified" if unit else "unknown"), sid)
        counts[src, freq] += 1
        seen[sid] += 1
    require(counts == COUNTS and seen == {k:len(v) for k,v in values.items()}, counts)
    print("Verified", sum(counts.values()), "quotes across", len(seen), "series", counts, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    info, values = read_inputs()
    print("Validated manifests, raw hashes and input identities", flush=True)
    with file_lock(DATA / "daily_market/pipeline.lock"), database_lock(LIVE):
        before = database_configuration(LIVE)
        mode = "rw" if args.apply else "ro"
        with closing(sqlite3.connect(LIVE.as_uri() + "?mode=" + mode, uri=True, timeout=30)) as live:
            if live.execute("SELECT 1 FROM ingest_run WHERE run_code=?", (RUN,)).fetchone():
                verify(live, info, values)
                print("Already loaded. No changes.")
                return
            if args.apply:
                directory = ROOT / "backups" / ("before-" + RUN + "-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
                directory.mkdir(parents=True)
                backup = directory / LIVE.name
                with closing(sqlite3.connect(backup)) as snapshot:
                    live.backup(snapshot)
                    require(snapshot.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "backup")
                print("Backup:", backup, flush=True)
                db = live
            else:
                db = sqlite3.connect(":memory:")
                live.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA cache_size=-262144")
            db.execute("PRAGMA cache_spill=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            with db:
                db.execute("BEGIN IMMEDIATE")
                old = db.execute("SELECT count(*) FROM price_observation").fetchone()[0]
                populate(db, info, values)
                verify(db, info, values)
                require(db.execute("SELECT count(*) FROM market_quotes_all").fetchone()[0] == old + sum(COUNTS.values()), "total")
                require(db.execute("SELECT count(*) FROM price_series WHERE enabled=1").fetchone()[0] == len(before["series"]), "catalog")
            print("Committed" if args.apply else "In-memory trial only", old, "->", old + sum(COUNTS.values()))
            if not args.apply:
                db.close()
        require(database_configuration(LIVE) == before, "daily configuration changed")


if __name__ == "__main__":
    main()
