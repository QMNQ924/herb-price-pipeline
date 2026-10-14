import csv
import hashlib
import io
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from .models import PriceRecord


PROJECT_ROOT = Path(__file__).resolve().parents[2]

CSV_FIELDS = [
    "source",
    "series_id",
    "herb",
    "market",
    "origin",
    "specification",
    "quote_date",
    "price",
    "unit",
    "unit_status",
    "fetched_at",
    "raw_path",
    "raw_sha256",
]

_SERIES_ID_PATTERN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_RUN_ID_PATTERN = re.compile(r"\d{8}T\d{6}(?:\d{6})?Z\Z")
_WINDOWS_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
}


def _validate_series_id(series_id: str) -> None:
    if not _SERIES_ID_PATTERN.fullmatch(series_id):
        raise ValueError("series_id must be a safe lowercase filesystem component")
    if series_id.split(".", 1)[0] in _WINDOWS_RESERVED_NAMES:
        raise ValueError("series_id must not be a Windows reserved name")


def _validate_run_id(run_id: str) -> None:
    if not _RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ")
    timestamp_format = "%Y%m%dT%H%M%S%fZ" if len(run_id) == 22 else "%Y%m%dT%H%M%SZ"
    try:
        datetime.strptime(run_id, timestamp_format)
    except ValueError:
        raise ValueError("run_id must contain a valid calendar timestamp") from None


def _project_relative_path(path: Path) -> str:
    project_root = PROJECT_ROOT.resolve()
    target = Path(path).resolve()
    try:
        relative = os.path.relpath(target, project_root)
    except ValueError as exc:
        raise ValueError(
            "raw_path cannot be represented relative to the project root across different drives"
        ) from exc
    return Path(relative).as_posix()


def validate_data_root(data_root: Path) -> None:
    """Validate an absolute data root against the project-root drive."""
    data_root = Path(data_root)
    if not data_root.is_absolute():
        raise ValueError(
            "data_root must be absolute; resolve relative paths against the current working directory first"
        )
    try:
        os.path.relpath(data_root, PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(
            f"data_root must be on the same drive as the project root for relative raw_path references: {data_root}"
        ) from exc


def _atomic_write(path: Path, data: bytes) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(data)
        os.replace(temp_path, path)
        return path
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def save_raw(
    data_root: Path, run_id: str, series_id: str, raw_bytes: bytes
) -> tuple[Path, str]:
    _validate_run_id(run_id)
    _validate_series_id(series_id)
    run_date = datetime.strptime(run_id[:8], "%Y%m%d").date().isoformat()
    path = Path(data_root) / "raw" / run_date / run_id / f"{series_id}.json"
    _atomic_write(path, raw_bytes)
    return path.resolve(), hashlib.sha256(raw_bytes).hexdigest()


def write_prices_csv(data_root: Path, run_id: str, records: list[PriceRecord]) -> Path:
    _validate_run_id(run_id)
    path = Path(data_root) / "processed" / run_id / "prices.csv"
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for record in records:
        row = {
            field: getattr(record, field)
            for field in CSV_FIELDS
        }
        row["quote_date"] = record.quote_date.isoformat()
        row["price"] = format(record.price, "f")
        row["unit"] = record.unit or ""
        row["fetched_at"] = record.fetched_at.isoformat()
        row["raw_path"] = _project_relative_path(record.raw_path)
        writer.writerow(row)
    _atomic_write(path, text.getvalue().encode("utf-8-sig"))
    return path


def write_report(data_root: Path, run_id: str, report: dict) -> Path:
    _validate_run_id(run_id)
    path = Path(data_root) / "reports" / run_id / "quality.json"
    data = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write(path, data)
    return path
