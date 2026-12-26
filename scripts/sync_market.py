"""Publish verified daily batches by series code. The receiver runs in the deployed API image."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from herb_price_pipeline.config import load_series
from herb_price_pipeline.database import importer
from herb_price_pipeline.database.models import IngestRun, PriceObservation, PriceSeries
from herb_price_pipeline.database.session import create_database_engine, create_session_factory
from herb_price_pipeline.database.settings import DatabaseSettings

ROOT = Path(__file__).resolve().parents[1]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package(root, collection, folder):
    ids = collection["price_run_ids"]
    require(
        collection["exit_code"] == 0
        and collection["status"] in ("success", "already_complete")
        and collection["requested_series"] == collection["completed_series"] > 0
        and ids
        and len(set(ids)) == len(ids),
        "collection incomplete",
    )
    folder.mkdir(parents=True, exist_ok=True)
    attempts = {item["run_id"]: item for item in collection["attempts"]}
    for rid in ids:
        require(re.fullmatch(r"\d{8}T\d{12}Z", rid), "invalid run id")
        item = attempts[rid]
        require(item["stage"] == "imported", "local import incomplete")
        sub = folder / rid
        sub.mkdir()
        for key, name in [
            ("config_path", "config.json"),
            ("csv_path", "prices.csv"),
            ("report_path", "quality.json"),
        ]:
            source = Path(item[key]).resolve()
            require(
                source.is_relative_to(root.resolve()) and digest(source) == item["artifact_sha256"][key],
                "collection artifact changed",
            )
            shutil.copyfile(source, sub / name)
        with (sub / "prices.csv").open(encoding="utf-8-sig", newline="") as f:
            paths = {(r["raw_path"], r["raw_sha256"]) for r in csv.DictReader(f)}
        for raw, expected in paths:
            source = (root / raw).resolve()
            require(
                re.fullmatch(r"data/raw/\d{4}-\d{2}-\d{2}/" + rid + r"/[a-z0-9_.-]+\.json", raw)
                and source.is_relative_to((root / "data/raw").resolve())
                and digest(source) == expected,
                "invalid raw evidence",
            )
            dest = folder / raw
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
    (folder / "manifest.json").write_text(
        json.dumps(
            dict(
                runs=ids,
                day=collection["day"],
                count=collection["completed_series"],
                latest=collection["latest_quote_date"],
            )
        ),
        encoding="utf-8",
    )


def load_batch(folder, manifest):
    batch = {}
    for rid in manifest["runs"]:
        sub = folder / rid
        report = read(sub / "quality.json")
        require(importer._run_id_from_report(report) == rid, "mismatched run")
        quality = importer._quality_by_series(report)
        configs = {c.series_id: c for c in load_series(sub / "config.json")}
        rows = importer._load_rows(sub / "prices.csv", configs)
        importer._verify_raw_artifacts(folder, rows)
        groups = defaultdict(list)
        for row in rows:
            groups[row.config.series_id].append(row)
        require(
            set(groups) == {k for k, v in quality.items() if v["status"] == "success"}
            and len(groups) == report["successful_series"],
            "missing successful series",
        )
        for code, records in groups.items():
            q = quality[code]
            dates = [r.quote_date for r in records]
            require(
                code not in batch
                and len(records) == q["record_count"]
                and min(dates).isoformat() == q["first_date"]
                and max(dates).isoformat() == q["last_date"] <= manifest["day"]
                and q["conflict_count"] == q["duplicate_count"] == 0
                and len(
                    {(r.raw_path, r.raw_sha256, r.fetched_at, r.source, r.unit_status) for r in records}
                )
                == 1,
                "inconsistent batch: " + code,
            )
            batch[code] = rid, records, q
    require(
        len(batch) == manifest["count"]
        and max(q["last_date"] for _, _, q in batch.values()) == manifest["latest"],
        "incomplete coverage",
    )
    return batch


def verify_identity(series, row):
    c = row.config
    r = c.request
    require(
        series.source.enabled
        and series.herb.enabled
        and series.market.enabled
        and series.source.code == row.source == "zyctd"
        and series.herb.name == c.herb
        and series.market.name == c.market
        and series.origin_region.name == c.origin
        and series.specification.name == c.specification
        and series.specification.herb_id == series.herb_id
        and series.source_unit == c.unit
        and series.unit_status == row.unit_status
        and series.source_params
        == dict(tcmId=r.tcm_id, productId=r.product_id, areaId=r.area_id, mId=r.m_id, mbsId=r.mbs_id),
        "identity mismatch: " + c.series_id,
    )


def receive(folder, factory, apply):
    manifest = read(folder / "manifest.json")
    batch = load_batch(folder, manifest)
    result = dict(
        **manifest,
        mode="apply" if apply else "preview",
        inserted=0,
        revised=0,
        earliest_change=None,
        latest_by_day={},
        verified=0,
    )
    with factory.begin() as session:
        query = select(PriceSeries).where(PriceSeries.enabled.is_(True)).order_by(PriceSeries.id)
        if apply:
            query = query.with_for_update()
        catalog = {s.series_code: s for s in session.scalars(query)}
        require(batch.keys() == catalog.keys(), "enabled series differ from incoming batch")
        runs = {}
        for rid in manifest["runs"]:
            existing = session.scalar(select(IngestRun).where(IngestRun.run_code == rid))
            if existing:
                require(existing.status == "success", "previous import not successful")
            runs[rid] = existing
        require(all(runs.values()) or not any(runs.values()), "partial previous import")
        replay = all(runs.values())
        result["replay"] = replay
        obs = PriceObservation
        maxima = dict(
            session.execute(select(obs.series_id, func.max(obs.quote_date)).group_by(obs.series_id)).all()
        )
        for code, (rid, rows, q) in batch.items():
            series = catalog[code]
            verify_identity(series, rows[0])
            last = q["last_date"]
            result["latest_by_day"][last] = result["latest_by_day"].get(last, 0) + 1
            require(
                maxima.get(series.id, date.min) <= date.fromisoformat(last), "production newer: " + code
            )
        if apply and not replay:
            for rid in runs:
                n = sum(item[0] == rid for item in batch.values())
                runs[rid] = IngestRun(
                    run_code=rid,
                    task_type="import",
                    status="running",
                    requested_series_count=n,
                    success_count=n,
                )
                session.add(runs[rid])
            session.flush()
        for code, (rid, rows, q) in batch.items():
            series = catalog[code]
            current = session.execute(
                select(
                    obs.quote_date, obs.source_price, obs.source_unit, obs.unit_status, obs.last_seen_at
                ).where(
                    obs.series_id == series.id,
                    obs.quote_date.between(
                        date.fromisoformat(q["first_date"]), date.fromisoformat(q["last_date"])
                    ),
                )
            )
            old = {r.quote_date: r for r in current}
            changed = []
            for row in rows:
                prior = old.get(row.quote_date)
                if prior:
                    require(
                        (prior.source_unit, prior.unit_status) == (row.unit, row.unit_status),
                        "unit conflict",
                    )
                    if prior.source_price == row.price:
                        continue
                    require(
                        row.fetched_at.astimezone(timezone.utc).replace(tzinfo=None)
                        > prior.last_seen_at.replace(tzinfo=None),
                        "stale revision: " + code,
                    )
                    result["revised"] += 1
                else:
                    result["inserted"] += 1
                changed.append(row)
                result["earliest_change"] = min(
                    row.quote_date.isoformat(), result["earliest_change"] or "9999-12-31"
                )
            require(not replay or not changed, "previously published run differs")
            if apply and not replay:
                run = runs[rid]
                artifact = importer._upsert_artifact(session, run, series, rows[0], folder)
                importer._upsert_quality(session, run, series, q, len(rows))
                added, _, revised = importer._import_observations(session, run, series, artifact, changed)
                run.inserted_observation_count += added
                run.revised_observation_count += revised
                session.flush()
                if changed:
                    actual = dict(
                        session.execute(
                            select(obs.quote_date, obs.source_price).where(
                                obs.series_id == series.id,
                                obs.quote_date.in_([r.quote_date for r in changed]),
                            )
                        ).all()
                    )
                    require(
                        all(actual.get(r.quote_date) == r.price for r in changed),
                        "write verification failed",
                    )
            result["verified"] += len(rows)
        if apply and not replay:
            for run in runs.values():
                run.status = "success"
                run.finished_at = datetime.now(timezone.utc)
    return result


def validate_forecast(previous, new, quotes):
    from decimal import Decimal

    require(
        (previous.model_name, previous.model_version, previous.provenance.model_sha256)
        == (new.model_name, new.model_version, new.provenance.model_sha256),
        "frozen model mismatch",
    )
    old = {e.series_code: e for e in previous.series}
    require(old and old.keys() == {e.series_code for e in new.series}, "forecast coverage mismatch")
    require(len({e.data_as_of for e in new.series}) == 1, "mixed forecast windows")
    changed = False
    for row in new.series:
        prior = old[row.series_code]
        for attr in ("herb", "market", "origin", "source", "specification", "unit_status"):
            require(getattr(row, attr) == getattr(prior, attr), "forecast identity changed")
        require(
            row.data_as_of.weekday() == 6 and row.data_as_of >= prior.data_as_of, "incomplete or older week"
        )
        if row.data_as_of == prior.data_as_of:
            require(row == prior, "already published week differs")
        else:
            changed = True
        for point in row.history:
            require(
                quotes.get((row.series_code, point.date)) == Decimal(point.price),
                "weekly close mismatch: " + row.series_code,
            )
    return "advance" if changed else "unchanged"


def check_forecast(folder, factory, result):
    import os
    from herb_price_pipeline.api.prediction_bundle import PredictionBundle, matching_bundle_series

    current = Path(os.environ["HERB_PREDICTION_BUNDLE"])
    old = PredictionBundle.model_validate_json(current.read_bytes())
    candidate = folder / "forecast.json"
    new = PredictionBundle.model_validate_json(candidate.read_bytes())
    require(len(new.series) == result["count"], "forecast size mismatch")
    with factory() as session:
        matched = matching_bundle_series(session, new)
        require(len(matched) == len(new.series), "forecast does not match the public catalog")
        dates = {p.date for e in new.series for p in e.history}
        obs = PriceObservation
        quotes = {
            (matched[sid].series_code, d): value
            for sid, d, value in session.execute(
                select(obs.series_id, obs.quote_date, obs.source_price).where(
                    obs.series_id.in_(list(matched)), obs.quote_date.in_(list(dates))
                )
            )
        }
    status = validate_forecast(old, new, quotes)
    first = new.series[0]
    require(first.data_as_of.isoformat() <= min(result["latest_by_day"]), "future input week")
    return dict(
        status=status,
        previous=digest(current),
        sha256=digest(candidate),
        as_of=str(first.data_as_of),
        target=str(first.points[0].target_date),
        series=len(matched),
        history=len(quotes),
        missing_weather=sum(not entry.weather_complete for entry in new.series),
    )


# The service image contains the same importer, MySQL driver and runtime configuration.
# Only the isolated one-off container sees the incoming evidence (read-only).
REMOTE = r"""set -euo pipefail
umask 077
base=/opt/herb-price-pipeline/market-sync
mkdir -p "$base"
exec 9>"$base/publish.lock"
flock -n 9
stage=$(mktemp -d "$base/.staging.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cat > "$stage/batch.tgz"
echo "$1  $stage/batch.tgz" | sha256sum -c - >&2
mkdir "$stage/input"
tar -xmzf "$stage/batch.tgz" -C "$stage/input"
chmod -R a+rX "$stage/input"
release=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' herb-price-pipeline-api-1)
[[ $release =~ ^/opt/herb-price-releases/[0-9a-f]{40}$ ]]
cd "$release"
test "$(docker inspect -f '{{.State.Health.Status}}' herb-price-pipeline-mysql-1)" = healthy
test "$(docker inspect -f '{{.Config.Image}}' herb-price-pipeline-api-1)" = "herb-price-api:${release##*/}"
if [ "$2" = apply ]; then
  dest="$base/$3-$1.tgz"
  if [ ! -f "$dest" ]; then ln "$stage/batch.tgz" "$dest"; fi
  echo "$1  $dest" | sha256sum -c - >&2
fi
docker compose -p herb-price-pipeline --env-file .env run --no-deps -T --rm \
  -v "$stage/input:/sync:ro" api python -B /sync/sync_market.py --receive "$2" > "$stage/result"
if [ "$2" = apply ] && [ -f "$stage/input/forecast.json" ]; then
  forecasts=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/data/forecasts"}}{{.Source}}{{end}}{{end}}' herb-price-pipeline-api-1)
  test -f "$forecasts/current.json"
  python3 - "$stage" "$forecasts" "$base" <<'PUBLISH'
import json, sys, hashlib, os, tempfile
from pathlib import Path
stage, forecasts, base = map(Path,sys.argv[1:])
info = json.loads((stage/'result').read_text().strip().splitlines()[-1])['forecast']
current = forecasts/'current.json'
def checked(path,sha):
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest()!=sha:
        raise RuntimeError('publication file changed')
    return content
old = checked(current,info['previous'])
data = checked(stage/'input/forecast.json',info['sha256'])
if info['status']=='advance':
    store = base/'issued'
    store.mkdir(exist_ok=True)
    for content,sha in ((old,info['previous']),(data,info['sha256'])):
        path = store/(sha+'.json')
        if not path.exists():
            with path.open('xb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        checked(path,sha)
    with tempfile.NamedTemporaryFile(dir=forecasts,delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.chmod(tmp.name,0o644)
        checked(current,info['previous'])
        os.replace(tmp.name,current)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
    checked(current,info['sha256'])
PUBLISH
fi
cat "$stage/result"
"""


def send(root, host, apply, forecast=False):
    import shlex
    from herb_price_pipeline.daily_market import LOCAL_TIMEZONE

    require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", host), "invalid SSH destination")
    state = root / "data/daily_market"
    pipeline = read(state / "pipeline_latest.json")

    collection = pipeline["collection"]
    require(
        collection["day"] == datetime.now(LOCAL_TIMEZONE).date().isoformat(), "unexpected collection date"
    )
    with tempfile.TemporaryDirectory(dir=state) as directory:
        folder = Path(directory) / "payload"
        package(root, collection, folder)
        shutil.copyfile(Path(__file__), folder / "sync_market.py")
        if forecast:
            receipt = read(state / "forecast_refresh.json")
            candidate = root / "data/forecasts/current.json"
            require(
                pipeline["forecast"]["status"] in ("published", "unchanged", "already_refreshed")
                and receipt["price_run_ids"] == collection["price_run_ids"]
                and receipt["current_sha256"] == digest(candidate),
                "forecast receipt mismatch",
            )
            shutil.copyfile(candidate, folder / "forecast.json")
        archive = Path(directory) / "batch.tgz"
        with tarfile.open(archive, "w:gz", compresslevel=4) as tar:
            for file in sorted(folder.rglob("*")):
                if file.is_file():
                    tar.add(file, arcname=file.relative_to(folder).as_posix())
        sha = digest(archive)
        mode = "apply" if apply else "preview"
        command = shlex.join(
            ["bash", "-c", REMOTE, "market-sync", sha, mode, collection["price_run_ids"][-1]]
        )
        with archive.open("rb") as stream:
            process = subprocess.run(
                [
                    "ssh",
                    "-T",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "StrictHostKeyChecking=yes",
                    "-o",
                    "ConnectTimeout=12",
                    "-o",
                    "ServerAliveInterval=15",
                    "-o",
                    "ServerAliveCountMax=3",
                    host,
                    command,
                ],
                stdin=stream,
                stdout=subprocess.PIPE,
                timeout=300,
                check=False,
            )
        if process.returncode:
            raise RuntimeError(f"server synchronization failed ({process.returncode})")
        result = json.loads(process.stdout.decode("utf-8").strip().splitlines()[-1])
        require(
            result["runs"] == collection["price_run_ids"] and result["mode"] == mode, "unexpected receipt"
        )
        result["sha256"] = sha
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        from herb_price_pipeline.storage import _atomic_write

        if apply and not result["replay"]:
            _atomic_write(
                state / f"server_{collection['price_run_ids'][-1]}.json",
                (json.dumps(result, indent=2) + "\n").encode(),
            )
        _atomic_write(state / f"server_{mode}.json", (json.dumps(result, indent=2) + "\n").encode())
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host")
    parser.add_argument("--with-forecast", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--receive", choices=["preview", "apply"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.receive:
        engine = create_database_engine(DatabaseSettings.from_env())
        try:
            folder = Path(__file__).parent
            factory = create_session_factory(engine)
            result = receive(folder, factory, args.receive == "apply")
            if (folder / "forecast.json").exists():
                result["forecast"] = check_forecast(folder, factory, result)
        finally:
            engine.dispose()
    else:
        from herb_price_pipeline.runtime_lock import file_lock

        if not args.host:
            parser.error("--host is required")
        with file_lock(ROOT / "data/daily_market/pipeline.lock"):
            result = send(ROOT, args.host, args.apply, args.with_forecast)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
