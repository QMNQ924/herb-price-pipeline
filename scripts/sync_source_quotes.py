"""Publish only the two external quote catalogues, with an atomic read-only SQLite snapshot."""

from contextlib import closing
from pathlib import Path
import argparse
import gzip
import hashlib
import inspect
import json
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from herb_price_pipeline.runtime_lock import file_lock
from herb_price_pipeline.storage import _atomic_write

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/daily_sources"
LIVE = ROOT / "data/live/market.sqlite3"
TARGET = BASE / "public.sqlite3"


def build(database, output):
    with closing(sqlite3.connect(output, uri=True)) as out:
        out.execute(
            "ATTACH DATABASE ? AS market", (database.resolve().as_uri() + "?mode=ro",)
        )
        out.executescript("""
        BEGIN;
        CREATE TABLE catalog(id INTEGER PRIMARY KEY, code TEXT UNIQUE, source TEXT, herb TEXT, market TEXT,
                             origin TEXT, specification TEXT, frequency TEXT, unit TEXT);
        CREATE TABLE quotes(id INTEGER NOT NULL REFERENCES catalog(id), period TEXT NOT NULL,
                            price NUMERIC NOT NULL CHECK(price>0), partial INTEGER, PRIMARY KEY(id,period)) WITHOUT ROWID;
        INSERT INTO catalog(code,source,herb,market,origin,specification,frequency,unit)
        SELECT DISTINCT series_code,source,herb,market,origin,specification,frequency,unit
        FROM market.market_quotes_all WHERE source IN ('kmzyw','yt1998') ORDER BY series_code;
        INSERT INTO quotes SELECT c.id,q.period,q.price,q.partial_month FROM market.market_quotes_all q
          JOIN catalog c ON c.code=q.series_code WHERE q.source IN ('kmzyw','yt1998');
        CREATE TABLE batches(source TEXT PRIMARY KEY, version TEXT NOT NULL);
        INSERT INTO batches
        SELECT s.source, coalesce(max(
            substr(r.run_code, length(s.source)+9, 10)
            || CASE WHEN r.run_code LIKE '%-backfill' THEN '-0' ELSE '-1' END
        ), '0000-00-00-0')
        FROM (SELECT DISTINCT source FROM catalog) s LEFT JOIN market.ingest_run r
        ON r.status='success' AND r.run_code LIKE 'source-' || s.source || '-%'
        GROUP BY s.source;
        COMMIT;
        """)
        out.execute("DETACH DATABASE market")
        rows = out.execute("""SELECT source,frequency,count(distinct id),count(*),max(period)
            FROM catalog JOIN quotes USING(id) GROUP BY source,frequency ORDER BY source,frequency""").fetchall()
        if [r[:3] for r in rows] != [
            ("kmzyw", "daily", 644),
            ("kmzyw", "monthly", 118),
            ("yt1998", "daily", 150),
        ]:
            raise ValueError("incomplete source catalogue")
        if any(r[3] < minimum for r, minimum in zip(rows, (235033, 4130, 160052))):
            raise ValueError("incomplete archive")
        if (
            out.execute("pragma integrity_check").fetchall() != [("ok",)]
            or out.execute("pragma foreign_key_check").fetchone()
        ):
            raise ValueError("invalid snapshot")
        return rows


def guard_replacement(db):
    if db.execute("""SELECT 1 FROM old.quotes q JOIN old.catalog c USING(id)
        LEFT JOIN main.catalog t ON t.code=c.code
        LEFT JOIN main.quotes p ON p.id=t.id AND p.period=q.period WHERE p.id IS NULL LIMIT 1""").fetchone():
        raise ValueError("would drop published observations")
    if db.execute("""SELECT 1 FROM old.quotes q JOIN old.catalog c USING(id)
        JOIN main.catalog t ON t.code=c.code JOIN main.quotes p ON p.id=t.id AND p.period=q.period
        WHERE q.partial=0 AND p.partial IS NOT 0 LIMIT 1""").fetchone():
        raise ValueError("would revert finalized months")
    if db.execute(
        "SELECT 1 FROM old.sqlite_master WHERE type='table' AND name='batches'"
    ).fetchone():
        if db.execute("""SELECT 1 FROM old.batches b LEFT JOIN main.batches n USING(source)
            WHERE n.version IS NULL OR n.version < b.version LIMIT 1""").fetchone():
            raise ValueError("older source batch")


def verify_api(db, read):
    from decimal import Decimal

    verified = []
    for source, frequency in (
        ("kmzyw", "daily"),
        ("kmzyw", "monthly"),
        ("yt1998", "daily"),
    ):
        code, period, price, partial = db.execute(
            """
            SELECT c.code,q.period,q.price,q.partial FROM catalog c JOIN quotes q USING(id)
            WHERE c.source=? AND c.frequency=? ORDER BY q.period DESC,c.code LIMIT 1
        """,
            (source, frequency),
        ).fetchone()
        response = read(f"{source}/quotes/{code}")
        point = response["points"][-1]
        if (
            response["source"] != source
            or response["code"] != code
            or response["frequency"] != frequency
            or point["date"] != period
            or bool(partial) != point["partial"]
            or Decimal(point["price"]) != Decimal(str(price))
        ):
            raise ValueError("public API differs from published snapshot: " + code)
        verified.append(
            dict(source=source, frequency=frequency, code=code, period=period)
        )
    return verified


REMOTE = (
    inspect.getsource(guard_replacement)
    + inspect.getsource(verify_api)
    + """
import fcntl, gzip, hashlib, json, os, shutil, sqlite3, sys, tempfile
from pathlib import Path
from urllib.request import urlopen

def read_api(path):
    with urlopen('http://127.0.0.1/api/v1/sources/' + path, timeout=15) as response:
        return json.load(response)

root=Path('/opt/herb-price-pipeline/source-quotes')
root.mkdir(exist_ok=True, parents=True)
current=root/'public.sqlite3'
lock=open(str(root/'publish.lock'),'a')
fcntl.flock(lock, fcntl.LOCK_EX)
with tempfile.NamedTemporaryFile(dir=str(root),delete=False) as out:
    tmp=Path(out.name)
    with gzip.GzipFile(fileobj=sys.stdin.buffer,mode='rb') as unpacked:
        shutil.copyfileobj(unpacked,out)
try:
    if hashlib.sha256(tmp.read_bytes()).hexdigest()!=sys.argv[1]:
        raise ValueError('snapshot checksum mismatch')
    db=sqlite3.connect(str(tmp))
    if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
        raise ValueError('integrity check failed')
    n=db.execute('select count(*) from quotes').fetchone()[0]
    if n<399215 or db.execute('select count(*) from catalog').fetchone()[0]!=912:
        raise ValueError('incomplete snapshot')
    if current.exists():
        db.execute('ATTACH DATABASE ? AS old',(str(current),))
        guard_replacement(db)
    db.close()
    result=dict(rows=n,sha256=sys.argv[1],mode=sys.argv[2])
    if sys.argv[2]=='apply':
        if current.exists() and hashlib.sha256(current.read_bytes()).hexdigest()!=sys.argv[1]:
            shutil.copyfile(str(current),str(root/'previous.sqlite3'))
        os.chmod(str(tmp),0o644)
        os.replace(str(tmp),str(current))
        db=sqlite3.connect(str(current))
        result['api']=verify_api(db, read_api)
        db.close()
    print(json.dumps(result))
finally:
    if tmp.exists():
        tmp.unlink()
"""
)


def send_public_data(host, script, data, *args):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_@.-]*", host):
        raise ValueError("invalid SSH destination")
    digest = hashlib.sha256(data).hexdigest()
    command = shlex.join(["python3", "-c", script, digest, *args])
    process = subprocess.run(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=15",
            host,
            command,
        ],
        input=gzip.compress(data, compresslevel=4),
        stdout=subprocess.PIPE,
        timeout=180,
        check=True,
    )
    reply = json.loads(process.stdout.decode().splitlines()[-1])
    if reply.get("sha256") != digest:
        raise ValueError("server checksum mismatch")
    return reply


def publish(host=None, apply=False):
    BASE.mkdir(parents=True, exist_ok=True)
    with (
        file_lock(BASE / "publish.lock"),
        tempfile.TemporaryDirectory(dir=BASE) as folder,
    ):
        snapshot = Path(folder) / "quotes.sqlite3"
        stats = build(LIVE, snapshot)
        data = snapshot.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        _atomic_write(TARGET, data)
        result = dict(sha256=digest, summary=stats)
        if host:
            mode = "apply" if apply else "preview"
            reply = send_public_data(host, REMOTE, data, mode)
            if (
                reply.get("rows") != sum(x[3] for x in stats)
                or reply.get("mode") != mode
            ):
                raise ValueError("server receipt mismatch")
            result["remote"] = reply
            _atomic_write(
                BASE / ("server_" + mode + ".json"),
                json.dumps(result, indent=2).encode(),
            )
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply and not args.host:
        parser.error("--apply requires --host")
    print(json.dumps(publish(args.host, args.apply)))
