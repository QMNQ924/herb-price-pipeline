"""Repeatable daily ZYCTD collection and verified import into a working SQLite DB."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import URL, create_engine

from . import storage
from .client import ZyctdClient
from .config import load_series
from .database.importer import import_collection_run
from .database.session import create_session_factory
from .runner import run_collection


LOCAL_TIMEZONE = timezone(timedelta(hours=8), "Asia/Taipei")


class AlreadyRunning(RuntimeError):
    """Another process owns the update lock for this database."""


def _working_database(database: Path) -> Path:
    database = Path(database).resolve()
    if any(part.lower() in {".worktrees", ".superpowers"} for part in database.parts):
        raise ValueError("archive/worktree databases cannot be updated; use a working SQLite backup")
    if not database.is_file():
        raise ValueError("database must already exist; create a working copy with SQLite backup first")
    return database


@contextmanager
def database_lock(database: Path):
    """Use an OS lock, retained on disk but released automatically on process exit."""
    database = _working_database(database)
    lock_path = database.with_name(database.name + ".update.lock")
    with lock_path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise AlreadyRunning(f"database update already running: {database}") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def database_configuration(database: Path) -> dict:
    """Read the stored identities and original request IDs, without writing the DB."""
    database = Path(database).resolve()
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            SELECT s.series_code, h.name herb, m.name market, r.name origin,
                   sp.name specification, s.source_unit, s.source_params, d.code source
              FROM price_series s JOIN herb h ON h.id = s.herb_id
              JOIN market m ON m.id = s.market_id
              JOIN region r ON r.id = s.origin_region_id
              JOIN herb_specification sp ON sp.id = s.specification_id
              JOIN data_source d ON d.id = s.source_id
             WHERE s.enabled = 1 ORDER BY s.series_code
        """).fetchall()
    if not rows:
        raise ValueError("database has no enabled series")
    if any(row["source"] != "zyctd" for row in rows):
        raise ValueError("daily updater supports only verified ZYCTD series")
    return {"series": [dict(
        series_id=row["series_code"], herb=row["herb"], market=row["market"],
        origin=row["origin"], specification=row["specification"], unit=row["source_unit"],
        request=json.loads(row["source_params"]),
    ) for row in rows]}


def _write_json(path: Path, document: dict) -> None:
    storage._atomic_write(path, (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _read_json(path: Path) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"expected JSON object: {path}")
    return document


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _configuration(database: Path, config_path: Path | None) -> dict:
    expected = database_configuration(database)
    if config_path is None:
        return expected
    load_series(config_path)
    document = _read_json(config_path)
    by_id = {row["series_id"]: row for row in expected["series"]}
    for row in document["series"]:
        candidate = {key: row.get(key) for key in ("series_id", "herb", "market", "origin", "specification", "unit", "request")}
        if candidate != by_id.get(row["series_id"]):
            raise ValueError(f"configuration does not match stored identity/request: {row['series_id']}")
    return {"series": sorted(document["series"], key=lambda row: row["series_id"])}


def _coverage(database: Path) -> dict:
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        count, latest = connection.execute("SELECT COUNT(*), MAX(quote_date) FROM price_observation").fetchone()
    return {"database_observations": count, "latest_quote_date": latest}


class _ProgressClient:
    def __init__(self, client, progress):
        self.client = client
        self.progress = progress

    def fetch(self, series, years):
        self.progress({"event": "fetch_start", "series_id": series.series_id, "years": years})
        try:
            fetched = self.client.fetch(series, years)
        except Exception as exc:
            self.progress({"event": "fetch_failed", "series_id": series.series_id, "error_type": type(exc).__name__})
            raise
        self.progress({"event": "fetch_received", "series_id": series.series_id, "bytes": len(fetched.raw_bytes)})
        return fetched


def _import_attempt(attempt: dict, state: dict, state_path: Path, session_factory, project_root: Path,
                    totals: dict, progress: Callable[[dict], None]) -> None:
    for key, expected in attempt["artifact_sha256"].items():
        if _sha256(Path(attempt[key])) != expected:
            raise ValueError(f"collected artifact changed before import: {key}")
    if not any(entry["status"] == "success" and entry.get("record_count", 0) > 0
               for entry in attempt["collection_report"]["series"]):
        attempt["stage"] = "empty"
        _write_json(state_path, state)
        progress({"event": "import_skipped_empty", "run_id": attempt["run_id"]})
        return
    progress({"event": "import_start", "run_id": attempt["run_id"]})
    summary = asdict(import_collection_run(
        session_factory, Path(attempt["config_path"]), Path(attempt["csv_path"]),
        Path(attempt["report_path"]), project_root,
    ))
    attempt["stage"] = "imported"
    attempt["import_summary"] = summary
    successful = {entry["series_id"] for entry in attempt["collection_report"]["series"]
                  if entry["status"] == "success" and entry.get("record_count", 0) > 0}
    state["completed_series_ids"] = sorted(set(state["completed_series_ids"]) | successful)
    _write_json(state_path, state)
    for key in totals:
        totals[key] += summary[key]
    progress({"event": "import_finished", **summary})


def run_daily_update(*, database: Path, data_root: Path | None = None, state_root: Path | None = None,
                     config_path: Path | None = None, project_root: Path | None = None,
                     day: date | None = None, start_year: int | None = None, end_year: int | None = None,
                     min_interval_seconds: float = 3, force: bool = False, client=None,
                     sleeper: Callable[[float], None] = time.sleep,
                     progress: Callable[[dict], None] = lambda _: None) -> dict:
    """Run or resume one local day. Return JSON-compatible status; never invent quotes."""
    database = Path(database).resolve()
    project_root = Path(project_root or storage.PROJECT_ROOT).resolve()
    data_root = Path(data_root or project_root / "data").resolve()
    state_root = Path(state_root or data_root / "daily_market").resolve()
    day = day or datetime.now(LOCAL_TIMEZONE).date()
    start_year = day.year - 1 if start_year is None else start_year
    end_year = day.year if end_year is None else end_year
    result = {"day": day.isoformat(), "database": str(database), "status": "failed", "exit_code": 1,
              "started_at": datetime.now(timezone.utc).isoformat(), "price_run_ids": [], "attempts": []}
    totals = dict(inserted_observations=0, unchanged_observations=0, revised_observations=0)
    state = None
    state_path = None
    try:
        _working_database(database)
        data_root.relative_to(project_root)
        if not math.isfinite(min_interval_seconds) or min_interval_seconds < 3:
            raise ValueError("min_interval_seconds must be finite and at least 3")
        if not 1900 <= start_year <= end_year <= 2100:
            raise ValueError("years must satisfy 1900 <= start_year <= end_year <= 2100")
        with database_lock(database):
            document = _configuration(database, Path(config_path).resolve() if config_path else None)
            identity = {"database": str(database), "config": document, "start_year": start_year, "end_year": end_year}
            fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            day_root = state_root / fingerprint[:20] / day.isoformat()
            state_path = day_root / "state.json"
            state = _read_json(state_path) if state_path.exists() else {
                "schema_version": 1, "fingerprint": fingerprint, "day": day.isoformat(),
                "database": str(database), "start_year": start_year, "end_year": end_year,
                "completed_series_ids": [], "attempts": [],
            }
            if state["fingerprint"] != fingerprint:
                raise ValueError("daily checkpoint fingerprint mismatch")
            all_ids = {row["series_id"] for row in document["series"]}
            result.update(requested_series=len(all_ids), state_path=str(state_path),
                          start_year=start_year, end_year=end_year)
            already_complete = all_ids <= set(state["completed_series_ids"])
            if already_complete and not force:
                result.update(status="already_complete", exit_code=0)
            else:
                if force and already_complete:
                    state["collection_cycle"] = state.get("collection_cycle", 0) + 1
                    state["completed_series_ids"] = []
                engine = create_engine(URL.create("sqlite", database=str(database)), connect_args={"timeout": 60})
                try:
                    session_factory = create_session_factory(engine)
                    for attempt in state["attempts"]:
                        if attempt["stage"] == "collecting":
                            report_path, csv_path = Path(attempt["report_path"]), Path(attempt["csv_path"])
                            if report_path.is_file() and csv_path.is_file():
                                attempt["collection_report"] = _read_json(report_path)
                                attempt["artifact_sha256"] = {key: _sha256(Path(attempt[key]))
                                                              for key in ("config_path", "csv_path", "report_path")}
                                attempt["stage"] = "collected"
                            else:
                                attempt["stage"] = "interrupted"
                        if attempt["stage"] == "collected":
                            _import_attempt(attempt, state, state_path, session_factory, project_root, totals, progress)
                    remaining = all_ids - set(state["completed_series_ids"])
                    if remaining:
                        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                        snapshot = day_root / "attempts" / run_id / "config.json"
                        _write_json(snapshot, {"series": [row for row in document["series"] if row["series_id"] in remaining]})
                        load_series(snapshot)
                        attempt = {"run_id": run_id, "stage": "collecting", "config_path": str(snapshot),
                                   "collection_cycle": state.get("collection_cycle", 0),
                                   "csv_path": str(data_root / "processed" / run_id / "prices.csv"),
                                   "report_path": str(data_root / "reports" / run_id / "quality.json")}
                        state["attempts"].append(attempt)
                        _write_json(state_path, state)
                        owned_client = client is None
                        actual_client = client if client is not None else ZyctdClient(sleeper=sleeper)
                        try:
                            collected = run_collection(snapshot, data_root, start_year, end_year, None,
                                                       _ProgressClient(actual_client, progress),
                                                       sleeper=lambda delay: sleeper(max(delay, min_interval_seconds)), run_id=run_id)
                        finally:
                            if owned_client:
                                actual_client.close()
                        attempt["collection_report"] = collected.report
                        attempt["artifact_sha256"] = {key: _sha256(Path(attempt[key]))
                                                      for key in ("config_path", "csv_path", "report_path")}
                        attempt["stage"] = "collected"
                        _write_json(state_path, state)
                        _import_attempt(attempt, state, state_path, session_factory, project_root, totals, progress)
                    complete = all_ids <= set(state["completed_series_ids"])
                    result.update(status="success" if complete else "partial", exit_code=0 if complete else 1)
                finally:
                    engine.dispose()
            result.update(_coverage(database))
    except AlreadyRunning as exc:
        result.update(status="locked", exit_code=2, error=str(exc))
    except Exception as exc:
        result.update(status="failed", exit_code=1, error=f"{type(exc).__name__}: {exc}")
    result.update(totals, finished_at=datetime.now(timezone.utc).isoformat())
    if state is not None:
        result["completed_series"] = len(state["completed_series_ids"])
        result["attempts"] = state["attempts"]
        result["price_run_ids"] = [attempt["run_id"] for attempt in state["attempts"]
                                   if attempt["stage"] == "imported" and attempt.get("import_summary", {}).get("series_count", 0)
                                   and attempt.get("collection_cycle", 0) == state.get("collection_cycle", 0)]
        # These summaries are convenience copies; state.json remains the resume checkpoint.
        _write_json(state_path.with_name("summary.json"), result)
        _write_json(state_root / "latest.json", result)
    return result
