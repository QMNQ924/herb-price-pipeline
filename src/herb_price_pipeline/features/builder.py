from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import io
import json
import math
import os
import platform
import re
import shutil
import tomllib
import unicodedata
import uuid
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path, PureWindowsPath
from typing import Any, TextIO

import numpy as np
import pandas as pd

from herb_price_pipeline import (
    IMPORTED_SOURCE_TREE_SHA256 as _IMPORTED_SOURCE_TREE_SHA256,
)
from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.external.config import (
    load_policy_events,
    load_production_areas,
    load_production_statistics,
    load_supply_signals,
)
from herb_price_pipeline.external.storage import WEATHER_FIELDS, _validate_area_id
from herb_price_pipeline.features.prices import (
    _OUTPUT_COLUMNS as PRICE_OUTPUT_COLUMNS,
    _aggregate_normalized_prices,
    _validate_price_keys,
    read_price_files,
)
from herb_price_pipeline.features.quality import (
    assert_no_future_information,
    build_feature_quality,
)
from herb_price_pipeline.features.slow_variables import attach_slow_variables
from herb_price_pipeline.features.weather import (
    DAILY_WEATHER_FIELDS,
    WEEKLY_WEATHER_FEATURES,
    attach_weather,
    build_weekly_weather,
)
from herb_price_pipeline.storage import (
    PROJECT_ROOT,
    _atomic_write,
    _validate_run_id,
)


_IDENTITY_COLUMNS = (
    "series_id",
    "herb",
    "market",
    "origin",
    "specification",
    "production_area_id",
    "week_end",
)
_TARGET_COLUMNS = ("target_price_1w", "target_price_4w")
_ROLLING_COLUMNS = tuple(
    column for column in PRICE_OUTPUT_COLUMNS if column.startswith("price_rolling_")
)
_TRAIN_END = date(2024, 12, 29)
_VALIDATION_START = date(2025, 1, 5)
_VALIDATION_END = date(2025, 12, 28)
_TEST_START = date(2026, 1, 4)
_TEST_END = date(2026, 12, 27)
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class FeatureBuildResult:
    run_id: str
    csv_path: Path
    manifest_path: Path
    quality_path: Path
    manifest: dict[str, Any]
    quality: dict[str, Any]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _source_tree_sha256() -> str:
    return source_tree_sha256(_PACKAGE_ROOT)


def _package_version() -> str:
    pyproject_path = _PACKAGE_ROOT.parents[1] / "pyproject.toml"
    if pyproject_path.is_file():
        try:
            with pyproject_path.open("rb") as stream:
                value = tomllib.load(stream)["project"]["version"]
        except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
            raise ValueError("could not determine herb-price-pipeline package version") from exc
        if not isinstance(value, str) or not value:
            raise ValueError("herb-price-pipeline package version must be non-empty text")
        return value
    try:
        return importlib.metadata.version("herb-price-pipeline")
    except importlib.metadata.PackageNotFoundError as exc:
        raise ValueError("could not determine herb-price-pipeline package version") from exc


def _strict_physical_lines(stream: TextIO, label: str) -> Iterator[str]:
    state = "field_start"
    for physical_line_number, line in enumerate(stream, start=1):
        if not line.strip():
            raise ValueError(
                f"{label} contains a blank physical line at line {physical_line_number}"
            )
        if state == "field_start" and '"' not in line and ("\r" not in line or line.endswith("\r\n")):
            yield line
            continue
        offset = 0
        while offset < len(line):
            character = line[offset]
            is_newline = character == "\n"
            if character == "\r":
                if offset + 1 >= len(line) or line[offset + 1] != "\n":
                    raise ValueError(f"{label} is not valid CSV near line {physical_line_number}")
                is_newline = True
                offset += 1
            if state == "quoted":
                if character == '"':
                    state = "after_quote"
            elif is_newline:
                state = "field_start"
            elif state == "field_start":
                if character == '"':
                    state = "quoted"
                elif character != ",":
                    state = "unquoted"
            elif state == "unquoted":
                if character == '"':
                    raise ValueError(f"{label} is not valid CSV near line {physical_line_number}")
                if character == ",":
                    state = "field_start"
            elif state == "after_quote":
                if character == '"':
                    state = "quoted"
                elif character == ",":
                    state = "field_start"
                else:
                    raise ValueError(f"{label} is not valid CSV near line {physical_line_number}")
            offset += 1
        yield line
    if state == "quoted":
        raise ValueError(f"{label} is not valid CSV: unterminated quoted field")


def _parse_date(value: str, field: str, row_number: int) -> date:
    try:
        result = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"weather row {row_number} {field} must use YYYY-MM-DD") from exc
    if result.isoformat() != value:
        raise ValueError(f"weather row {row_number} {field} must use YYYY-MM-DD")
    return result


def _parse_optional_float(value: str, field: str, row_number: int) -> float | None:
    if value == "":
        return None
    try:
        decimal = Decimal(value)
        result = float(decimal)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(f"weather row {row_number} {field} must be finite or blank") from exc
    if not decimal.is_finite() or not math.isfinite(result):
        raise ValueError(f"weather row {row_number} {field} must be finite or blank")
    return result


def _parse_aware_datetime(value: str, label: str) -> datetime:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{label} must be a non-empty ISO datetime")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be a timezone-aware ISO datetime") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{label} must be a timezone-aware ISO datetime")
    return result


def _read_weather_file(path: Path, run_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    _validate_run_id(run_id)
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"weather run {run_id} is missing: {path}")
    label = f"weather run {run_id}"
    rows: list[list[str]] = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(_strict_physical_lines(stream, label), strict=True)
            if next(reader, None) != WEATHER_FIELDS:
                raise ValueError(f"{label} has invalid columns; expected exact WEATHER_FIELDS order")
            for row_number, row in enumerate(reader, start=2):
                if len(row) != len(WEATHER_FIELDS):
                    raise ValueError(f"{label} row {row_number} has the wrong column count")
                rows.append(row)
    except (UnicodeError, csv.Error) as exc:
        raise ValueError(f"{label} could not be decoded as a valid CSV") from exc
    if not rows:
        raise ValueError(f"{label} contains no data rows")

    # Keep the original spellings until they have passed the strict parser.
    # Use the first occurrence for the row number in validation errors.
    frame = pd.DataFrame(rows, columns=WEATHER_FIELDS)
    for area_id in frame["area_id"].unique():
        _validate_area_id(area_id)
    for index, value in frame["fetched_at"].drop_duplicates().items():
        _parse_aware_datetime(value, f"weather row {index + 2} fetched_at")
    frame["weather_date"] = frame["weather_date"].map({
        value: pd.Timestamp(_parse_date(value, "weather_date", index + 2))
        for index, value in frame["weather_date"].drop_duplicates().items()
    })
    for field in DAILY_WEATHER_FIELDS:
        frame[field] = frame[field].map({
            value: _parse_optional_float(value, field, index + 2)
            for index, value in frame[field].drop_duplicates().items()
        })
    daily = frame[["area_id", "weather_date", *DAILY_WEATHER_FIELDS]]
    return daily, frame[["area_id", "raw_path", "raw_sha256"]]


def _read_weather_run(data_root: Path, run_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    path = data_root / "external" / "processed" / "weather" / run_id / "daily_weather.csv"
    return _read_weather_file(path, run_id)


def _validate_price_metadata(frame: pd.DataFrame) -> None:
    for index, value in frame["fetched_at"].drop_duplicates().items():
        _parse_aware_datetime(value, f"price row {index + 2} fetched_at")


def _resolve_raw_path(
    raw_path: str,
    row_label: str,
    *,
    allowed_raw_root: Path,
    expected_path: Path,
    source_kind: str,
) -> tuple[Path, str]:
    if (
        not isinstance(raw_path, str)
        or not raw_path
        or raw_path != raw_path.strip()
        or "\\" in raw_path
        or any(unicodedata.category(character).startswith("C") for character in raw_path)
    ):
        raise ValueError(f"{row_label} raw_path must be a safe project-root relative path")
    windows_path = PureWindowsPath(raw_path)
    relative = Path(raw_path)
    if windows_path.is_absolute() or windows_path.drive or relative.is_absolute():
        raise ValueError(f"{row_label} raw_path must be relative to the project root")
    project_root = PROJECT_ROOT.resolve()
    resolved = (project_root / relative).resolve()
    allowed_root = Path(allowed_raw_root).resolve()
    try:
        resolved.relative_to(allowed_root)
    except ValueError as exc:
        raise ValueError(
            f"{row_label} raw_path must remain within the selected {source_kind} raw root"
        ) from exc
    if resolved != expected_path.resolve():
        identity = "series" if source_kind == "price" else "area"
        raise ValueError(
            f"{row_label} raw_path does not match selected {source_kind} "
            f"run/date/{identity} identity"
        )
    canonical_path = _portable_input_path(expected_path)
    if raw_path != canonical_path:
        raise ValueError(
            f"{row_label} raw_path must equal the canonical selected {source_kind} "
            "run/date/identity path"
        )
    if not resolved.is_file():
        raise FileNotFoundError(f"{row_label} raw artifact is missing: {raw_path}")
    return resolved, canonical_path


def _validate_raw_artifacts(
    data_root: Path,
    price_evidence: Iterable[tuple[str, pd.DataFrame]],
    weather_run_id: str,
    weather_evidence: pd.DataFrame,
) -> list[dict[str, str]]:
    claims: dict[Path, tuple[str, str, str]] = {}
    evidence_sources: list[tuple[str, str, pd.DataFrame, str, Path]] = [
        (
            "price",
            run_id,
            frame,
            "series_id",
            data_root / "raw",
        )
        for run_id, frame in price_evidence
    ]
    evidence_sources.append(
        (
            "weather",
            weather_run_id,
            weather_evidence,
            "area_id",
            data_root / "external" / "raw" / "weather",
        )
    )
    for frame_index, (
        source_kind,
        selected_run_id,
        frame,
        identity_column,
        allowed_raw_root,
    ) in enumerate(evidence_sources, start=1):
        _validate_run_id(selected_run_id)
        run_date = datetime.strptime(selected_run_id[:8], "%Y%m%d").date().isoformat()
        # One artifact covers many dates. Only identical claims within this
        # specific input can share a path check. A changed identity, path or
        # digest must still pass all checks, including conflicts across runs.
        checked: set[tuple[str, str, str]] = set()
        values = zip(frame[identity_column], frame["raw_path"], frame["raw_sha256"], strict=True)
        for row_number, claim in enumerate(values, start=2):
            if claim in checked:
                continue
            identity, raw_path, expected = claim
            label = f"{source_kind} input {frame_index} row {row_number}"
            if not isinstance(expected, str) or not _SHA256_PATTERN.fullmatch(expected):
                raise ValueError(f"{label} raw_sha256 must be 64 lowercase hexadecimal characters")
            if source_kind == "price":
                expected_path = (
                    data_root
                    / "raw"
                    / run_date
                    / selected_run_id
                    / f"{identity}.json"
                )
            else:
                expected_path = (
                    data_root
                    / "external"
                    / "raw"
                    / "weather"
                    / run_date
                    / selected_run_id
                    / f"{identity}.json"
                )
            resolved, canonical_path = _resolve_raw_path(
                raw_path,
                label,
                allowed_raw_root=allowed_raw_root,
                expected_path=expected_path,
                source_kind=source_kind,
            )
            previous = claims.get(resolved)
            if previous is not None and previous[0] != expected:
                raise ValueError(f"raw_path {raw_path!r} has conflicting SHA-256 values")
            claims[resolved] = (expected, canonical_path, source_kind)
            checked.add(claim)

    artifacts: list[dict[str, str]] = []
    for resolved, (expected, declared_path, source_kind) in sorted(
        claims.items(), key=lambda item: item[1][1]
    ):
        actual = _sha256_file(resolved)
        if actual != expected:
            raise ValueError(f"raw artifact SHA-256 mismatch: {declared_path}")
        artifacts.append(
            {
                "source": source_kind,
                "path": declared_path,
                "path_base": "project_root",
                "sha256": actual,
            }
        )
    return artifacts


def _portable_input_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        relative = os.path.relpath(resolved, PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(
            f"input path cannot be represented as a project-root relative path: {resolved.name}"
        ) from exc
    return Path(relative).as_posix()


def _input_record(
    role: str,
    path: Path,
    *,
    snapshot_path: Path,
    run_id: str | None = None,
) -> dict[str, str]:
    if not path.is_file():
        label = f"price run {run_id}" if role == "price_csv" else f"{role} input"
        raise FileNotFoundError(f"{label} is missing: {path}")
    try:
        source_bytes = path.read_bytes()
    except OSError as exc:
        raise OSError(f"could not snapshot {role} input: {path}") from exc
    _atomic_write(snapshot_path, source_bytes)
    result = {
        "role": role,
        "path": _portable_input_path(path),
        "path_base": "project_root",
        "sha256": hashlib.sha256(source_bytes).hexdigest(),
    }
    if run_id is not None:
        result["run_id"] = run_id
    return result


def _split_for_week(value: Any, row_number: int) -> str:
    if not isinstance(value, pd.Timestamp) or pd.isna(value) or value.tzinfo is not None:
        raise ValueError(f"row {row_number} week_end must be an unzoned timestamp")
    week_end = value.date()
    if week_end.weekday() != 6:
        raise ValueError(f"row {row_number} week_end must be a Sunday")
    if week_end <= _TRAIN_END:
        return "train"
    if _VALIDATION_START <= week_end <= _VALIDATION_END:
        return "validation"
    if _TEST_START <= week_end <= _TEST_END:
        return "test"
    raise ValueError(
        f"row {row_number} week_end {week_end.isoformat()} is outside the supported split range"
    )


def _split_for_date(value: date) -> str | None:
    if value <= _TRAIN_END:
        return "train"
    if _VALIDATION_START <= value <= _VALIDATION_END:
        return "validation"
    if _TEST_START <= value <= _TEST_END:
        return "test"
    return None


def _mask_cross_split_targets(frame: pd.DataFrame) -> None:
    dates = frame["week_end"].drop_duplicates()
    for column, horizon in (("target_price_1w", 1), ("target_price_4w", 4)):
        delta = timedelta(weeks=horizon)
        target_splits = frame["week_end"].map({
            value: _split_for_date(pd.Timestamp(value).date() + delta) for value in dates
        })
        frame.loc[target_splits != frame["split"], column] = np.nan


def _audit_columns(columns: Sequence[str]) -> list[str]:
    suffixes = ("_known_from", "_period_end", "_published_at", "_record_id", "_source_level")
    return [column for column in columns if column.endswith(suffixes)]


def _stable_output_columns(frame: pd.DataFrame) -> tuple[list[str], list[str], list[str]]:
    missing_identity = [column for column in _IDENTITY_COLUMNS if column not in frame.columns]
    if missing_identity:
        raise ValueError(f"assembled features are missing identity columns: {missing_identity}")
    missing_targets = [column for column in _TARGET_COLUMNS if column not in frame.columns]
    if missing_targets:
        raise ValueError(f"assembled features are missing target columns: {missing_targets}")

    identity_and_split = [*_IDENTITY_COLUMNS, "split"]
    audits = _audit_columns(list(frame.columns))
    body = [
        column
        for column in frame.columns
        if column not in {*identity_and_split, *_TARGET_COLUMNS}
    ]
    price_body = [
        column
        for column in PRICE_OUTPUT_COLUMNS
        if column not in {*_IDENTITY_COLUMNS, *_TARGET_COLUMNS, "week_end"}
        and column in body
    ]
    weather_body = [
        column for column in (*WEEKLY_WEATHER_FEATURES, "weather_missing") if column in body
    ]
    remaining = [
        column for column in body if column not in {*price_body, *weather_body}
    ]
    ordered = [*identity_and_split, *price_body, *weather_body, *remaining, *_TARGET_COLUMNS]
    if len(ordered) != len(set(ordered)) or set(ordered) != set(frame.columns):
        raise AssertionError("stable output column assembly lost or duplicated columns")
    features = [
        column
        for column in ordered
        if column not in {*identity_and_split, *_TARGET_COLUMNS, *audits}
    ]
    return ordered, features, audits


def _csv_value(value: Any, column: str, row_number: int) -> str:
    if value is None or value is pd.NA:
        return ""
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if math.isnan(number):
            return ""
        if not math.isfinite(number):
            raise ValueError(f"row {row_number} {column} must be finite or missing")
        return format(number, ".17g")
    if isinstance(value, (bool, np.bool_)):
        return "true" if bool(value) else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return ""
        if value.tzinfo is not None:
            return value.isoformat()
        if value.time() == datetime.min.time():
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"row {row_number} {column} must be finite or missing")
        return format(value, "f")
    raise TypeError(f"row {row_number} {column} has unsupported output type {type(value).__name__}")


def _csv_column(values: pd.Series, start: int):
    if values.dtype == np.dtype("float64"):
        # Distinguish negative zero from positive zero and never round prices
        # while grouping repeated values for the existing 17-digit encoding.
        codes, bits = pd.factorize(values.to_numpy().view(np.uint64), sort=False)
        numbers = bits.view(np.float64)
        if not np.isinf(numbers).any():
            text = np.array(["" if np.isnan(v) else format(float(v), ".17g") for v in numbers], dtype=object)
            return text[codes]
    elif values.dtype == np.dtype("bool"):
        return np.array(["false", "true"], dtype=object)[values.to_numpy(dtype=np.int8)]
    return [_csv_value(value, values.name, i) for i, value in enumerate(values, start)]


def _serialize_csv(frame: pd.DataFrame) -> bytes:
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\n")
    columns = tuple(frame.columns)
    writer.writerow(columns)
    # Keep temporary arrays bounded even for multi-year training batches.
    for start in range(0, len(frame), 16_384):
        chunk = frame.iloc[start:start + 16_384]
        encoded = [_csv_column(chunk[column], start + 2) for column in columns]
        writer.writerows(zip(*encoded, strict=True))
    return b"\xef\xbb\xbf" + text.getvalue().encode("utf-8")


def _json_bytes(value: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _reserve_output_run(output_root: Path, requested_run_id: str | None) -> tuple[str, Path]:
    output_root.mkdir(parents=True, exist_ok=True)
    reservations = output_root / ".runs"
    reservations.mkdir(exist_ok=True)
    for _ in range(100):
        candidate = requested_run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        _validate_run_id(candidate)
        final = output_root / candidate
        if final.exists():
            if requested_run_id is not None:
                raise FileExistsError(f"output run already exists: {candidate}")
            continue
        reservation = reservations / candidate
        try:
            reservation.mkdir()
        except FileExistsError:
            if requested_run_id is not None:
                raise FileExistsError(f"output run is already being built: {candidate}") from None
            continue
        if final.exists():
            reservation.rmdir()
            if requested_run_id is not None:
                raise FileExistsError(f"output run already exists: {candidate}")
            continue
        return candidate, reservation
    raise FileExistsError("could not reserve a unique default feature run_id")


def _remove_empty_directory(path: Path) -> None:
    try:
        path.rmdir()
    except (FileNotFoundError, OSError):
        pass


def build_weekly_feature_batch(
    data_root: Path,
    weather_run_id: str,
    price_run_ids: tuple[str, ...],
    areas_path: Path,
    production_stats_path: Path,
    policy_events_path: Path,
    supply_signals_path: Path,
    output_root: Path,
    run_id: str | None = None,
    *,
    purpose: str = "training",
) -> FeatureBuildResult:
    """Assemble an audited batch; inference batches have no training labels."""

    if purpose not in ("training", "inference"):
        raise ValueError("purpose must be training or inference")
    data_root = Path(data_root).resolve()
    output_root = Path(output_root).resolve()
    areas_path = Path(areas_path).resolve()
    production_stats_path = Path(production_stats_path).resolve()
    policy_events_path = Path(policy_events_path).resolve()
    supply_signals_path = Path(supply_signals_path).resolve()
    if not isinstance(price_run_ids, tuple) or not price_run_ids:
        raise ValueError("price_run_ids must be a non-empty tuple")
    if len(set(price_run_ids)) != len(price_run_ids):
        raise ValueError("price_run_ids contains a duplicate run_id")
    for price_run_id in price_run_ids:
        _validate_run_id(price_run_id)
    _validate_run_id(weather_run_id)
    if run_id is not None:
        _validate_run_id(run_id)

    initial_source_tree_sha256 = _source_tree_sha256()
    if initial_source_tree_sha256 != _IMPORTED_SOURCE_TREE_SHA256:
        raise ValueError("source tree changed since package import")
    code_version = {
        "package": "herb-price-pipeline",
        "version": _package_version(),
        "source_tree_sha256": initial_source_tree_sha256,
        "runtime": {
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
    }

    reserved_run_id, reservation = _reserve_output_run(output_root, run_id)
    final_directory = output_root / reserved_run_id
    temporary_directory = output_root / f".{reserved_run_id}.tmp-{uuid.uuid4().hex[:8]}"
    try:
        temporary_directory.mkdir()
        snapshot_root = temporary_directory / "i"
        price_paths = [
            data_root / "processed" / price_run_id / "prices.csv"
            for price_run_id in price_run_ids
        ]
        weather_path = (
            data_root
            / "external"
            / "processed"
            / "weather"
            / weather_run_id
            / "daily_weather.csv"
        )
        snapshot_price_paths = [
            snapshot_root / f"p{index}"
            for index, _ in enumerate(price_run_ids)
        ]
        snapshot_weather_path = snapshot_root / "w"
        snapshot_areas_path = snapshot_root / "a"
        snapshot_production_path = snapshot_root / "r"
        snapshot_policy_path = snapshot_root / "e"
        snapshot_supply_path = snapshot_root / "s"

        inputs: list[dict[str, str]] = []
        for path, snapshot_path, selected_run in zip(
            price_paths,
            snapshot_price_paths,
            price_run_ids,
            strict=True,
        ):
            inputs.append(
                _input_record(
                    "price_csv",
                    path,
                    snapshot_path=snapshot_path,
                    run_id=selected_run,
                )
            )
        inputs.extend(
            (
                _input_record(
                    "weather_csv",
                    weather_path,
                    snapshot_path=snapshot_weather_path,
                    run_id=weather_run_id,
                ),
                _input_record(
                    "production_areas",
                    areas_path,
                    snapshot_path=snapshot_areas_path,
                ),
                _input_record(
                    "production_statistics",
                    production_stats_path,
                    snapshot_path=snapshot_production_path,
                ),
                _input_record(
                    "policy_events",
                    policy_events_path,
                    snapshot_path=snapshot_policy_path,
                ),
                _input_record(
                    "supply_signals",
                    supply_signals_path,
                    snapshot_path=snapshot_supply_path,
                ),
            )
        )

        price_batches = [
            read_price_files(((selected_run_id, snapshot_path),))
            for selected_run_id, snapshot_path in zip(price_run_ids, snapshot_price_paths, strict=True)
        ]
        price_daily = price_batches[0]
        if len(price_batches) > 1:
            price_daily = pd.concat(price_batches, ignore_index=True)
            _validate_price_keys(price_daily)
        _validate_price_metadata(price_daily)
        weather_daily, weather_evidence = _read_weather_file(
            snapshot_weather_path, weather_run_id
        )
        raw_artifacts = _validate_raw_artifacts(
            data_root,
            zip(price_run_ids, price_batches, strict=True),
            weather_run_id,
            weather_evidence,
        )

        mappings = load_production_areas(snapshot_areas_path)
        production_statistics = load_production_statistics(snapshot_production_path)
        policy_events = load_policy_events(snapshot_policy_path)
        supply_signals = load_supply_signals(snapshot_supply_path)
        shutil.rmtree(snapshot_root)

        price_weekly = _aggregate_normalized_prices(price_daily)
        weather_weekly = build_weekly_weather(weather_daily)
        with_weather = attach_weather(price_weekly, mappings, weather_weekly)
        if len(with_weather) != len(price_weekly):
            raise AssertionError("weather join changed feature row cardinality")
        assembled = attach_slow_variables(
            with_weather,
            production_statistics,
            policy_events,
            supply_signals,
        )
        if len(assembled) != len(price_weekly):
            raise AssertionError("slow-variable join changed feature row cardinality")
        if assembled.duplicated(["series_id", "week_end"], keep=False).any():
            raise AssertionError("feature assembly created duplicate series/week keys")
        if assembled.empty:
            raise ValueError("assembled feature batch contains no rows")
        if purpose == "inference":
            assembled["split"] = "inference"
            assembled.loc[:, list(_TARGET_COLUMNS)] = np.nan
        else:
            assembled["split"] = assembled["week_end"].map({
                value: _split_for_week(value, i + 2)
                for i, value in assembled["week_end"].reset_index(drop=True).drop_duplicates().items()
            })
            _mask_cross_split_targets(assembled)

        output_columns, feature_columns, audit_columns = _stable_output_columns(assembled)
        assembled = assembled.loc[:, output_columns].sort_values(
            ["series_id", "week_end"], kind="stable"
        ).reset_index(drop=True)
        assert_no_future_information(assembled, inference=purpose == "inference")
        source_counts = Counter(signal.source_level for signal in supply_signals)
        series_last_price_dates = {
            str(series_id): latest.date()
            for series_id, latest in price_daily.groupby(
                "series_id", sort=True, observed=True
            )["quote_date"].max().items()
        }
        external_last_dates = {
            "weather": max(weather_daily["weather_date"]),
            "production": max(
                (record.known_from for record in production_statistics), default=None
            ),
            "policy": max((record.known_from for record in policy_events), default=None),
            "supply": max(
                (max(record.signal_date, record.known_from) for record in supply_signals),
                default=None,
            ),
        }
        quality = build_feature_quality(
            assembled,
            mappings,
            source_counts,
            series_last_price_dates=series_last_price_dates,
            external_last_dates=external_last_dates,
            inference=purpose == "inference",
        )

        csv_bytes = _serialize_csv(assembled)
        temporary_csv = temporary_directory / "weekly_features.csv"
        _atomic_write(temporary_csv, csv_bytes)
        output_sha256 = _sha256_file(temporary_csv)
        raw_summary_payload = json.dumps(
            raw_artifacts, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        manifest: dict[str, Any] = {
            "schema": "herb-price-weekly-features",
            "schema_version": 1,
            "run_id": reserved_run_id,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "code_version": code_version,
            "week_definition": "W-SUN",
            "data_range": {
                "start": assembled["week_end"].min().date().isoformat(),
                "end": assembled["week_end"].max().date().isoformat(),
            },
            "split_boundaries": {
                "train": {"end": _TRAIN_END.isoformat()},
                "validation": {
                    "start": _VALIDATION_START.isoformat(),
                    "end": _VALIDATION_END.isoformat(),
                },
                "test": {
                    "start": _TEST_START.isoformat(),
                    "end": _TEST_END.isoformat(),
                },
            },
            "price_run_ids": list(price_run_ids),
            "weather_run_id": weather_run_id,
            "inputs": inputs,
            "raw_artifacts": {
                "count": len(raw_artifacts),
                "artifacts": raw_artifacts,
                "summary_sha256": hashlib.sha256(raw_summary_payload).hexdigest(),
            },
            "identity_columns": list(_IDENTITY_COLUMNS),
            "split_column": "split",
            "feature_columns": feature_columns,
            "derived_columns": list(_ROLLING_COLUMNS),
            "target_columns": list(_TARGET_COLUMNS),
            "audit_columns": audit_columns,
            "output_columns": output_columns,
            "output_rows": int(len(assembled)),
            "output_path": "weekly_features.csv",
            "output_sha256": output_sha256,
        }
        if purpose == "inference":
            manifest["purpose"] = "inference"
        _atomic_write(temporary_directory / "quality.json", _json_bytes(quality))
        if _source_tree_sha256() != initial_source_tree_sha256:
            raise ValueError("source tree changed during feature build")
        _atomic_write(temporary_directory / "manifest.json", _json_bytes(manifest))

        if final_directory.exists():
            raise FileExistsError(f"output run already exists: {reserved_run_id}")
        os.rename(temporary_directory, final_directory)
        return FeatureBuildResult(
            run_id=reserved_run_id,
            csv_path=final_directory / "weekly_features.csv",
            manifest_path=final_directory / "manifest.json",
            quality_path=final_directory / "quality.json",
            manifest=manifest,
            quality=quality,
        )
    finally:
        if temporary_directory.exists():
            shutil.rmtree(temporary_directory)
        _remove_empty_directory(reservation)
        _remove_empty_directory(reservation.parent)
