"""Collect configured price series into one batch of durable artifacts."""

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .config import load_series
from .parser import parse_price_response
from .quality import build_quality
from .storage import _validate_run_id, save_raw, write_prices_csv, write_report


@dataclass(frozen=True)
class RunResult:
    run_id: str
    exit_code: int
    csv_path: Path
    report_path: Path
    report: dict


def _safe_error(exc: Exception) -> str:
    return f"{type(exc).__name__}: details omitted"


def _default_run_id(data_root: Path) -> str:
    instant = datetime.now(timezone.utc)
    while True:
        run_id = instant.strftime("%Y%m%dT%H%M%S%fZ")
        if _try_reserve_run_id(data_root, run_id):
            return run_id
        instant += timedelta(microseconds=1)


def _run_artifacts_exist(data_root: Path, run_id: str) -> bool:
    run_date = datetime.strptime(run_id[:8], "%Y%m%d").date().isoformat()
    return any(
        path.exists()
        for path in (
            data_root / "raw" / run_date / run_id,
            data_root / "processed" / run_id,
            data_root / "reports" / run_id,
        )
    )


def _try_reserve_run_id(data_root: Path, run_id: str) -> bool:
    marker_root = data_root / ".runs"
    marker_root.mkdir(parents=True, exist_ok=True)
    try:
        (marker_root / run_id).mkdir()
    except FileExistsError:
        return False
    # The marker stays even when a previous, unmarked run left artifacts behind.
    return not _run_artifacts_exist(data_root, run_id)


def run_collection(
    config_path: Path,
    data_root: Path,
    start_year: int,
    end_year: int,
    series_id: str | None,
    client,
    sleeper: Callable[[float], None] = time.sleep,
    run_id: str | None = None,
) -> RunResult:
    if type(start_year) is not int or type(end_year) is not int or not 1900 <= start_year <= end_year <= 2100:
        raise ValueError("start_year and end_year must be integers from 1900 to 2100 with start_year <= end_year")

    data_root = Path(data_root)
    selected = load_series(Path(config_path))
    if series_id is not None:
        selected = [series for series in selected if series.series_id == series_id]
        if not selected:
            raise ValueError(f"unknown series_id: {series_id}")

    if run_id is None:
        run_id = _default_run_id(data_root)
    else:
        _validate_run_id(run_id)
        if not _try_reserve_run_id(data_root, run_id):
            raise FileExistsError(f"run_id already reserved or has artifacts: {run_id}")
    records = []
    entries = []
    years = list(range(start_year, end_year + 1))
    for index, series in enumerate(selected):
        raw_saved = False
        try:
            if index:
                sleeper(3)
            fetched = client.fetch(series, years)
            raw_path, raw_sha256 = save_raw(data_root, run_id, series.series_id, fetched.raw_bytes)
            raw_saved = True
            parsed = parse_price_response(
                fetched.payload,
                series,
                start_year,
                end_year,
                datetime.now(timezone.utc),
                raw_path,
                raw_sha256,
            )
            records.extend(parsed.records)
            entries.append(
                {
                    "series_id": series.series_id,
                    "status": "success",
                    **build_quality(
                        parsed.records,
                        parsed.duplicate_count,
                        parsed.conflict_count,
                        parsed.isolated_count,
                    ),
                }
            )
        except Exception as exc:
            raw_bytes = getattr(exc, "raw_bytes", None)
            if not raw_saved and isinstance(raw_bytes, bytes):
                try:
                    save_raw(data_root, run_id, series.series_id, raw_bytes)
                except Exception as save_exc:
                    exc = save_exc
            entries.append({"series_id": series.series_id, "status": "failed", "error": _safe_error(exc)})

    successful = sum(entry["status"] == "success" for entry in entries)
    report = {
        "run_id": run_id,
        "requested_series": len(selected),
        "successful_series": successful,
        "failed_series": len(selected) - successful,
        "series": entries,
    }
    csv_path = write_prices_csv(data_root, run_id, records)
    report_path = write_report(data_root, run_id, report)
    return RunResult(run_id, int(successful != len(selected)), csv_path, report_path, report)
