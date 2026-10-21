from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from herb_price_pipeline.config import ConfigError, load_series
from herb_price_pipeline.models import SeriesConfig

from .dimension_codes import generated_dimension_code
from .models import (
    DataSource,
    Herb,
    HerbSpecification,
    IngestRun,
    Market,
    PriceObservation,
    PriceRevision,
    PriceSeries,
    RawArtifact,
    Region,
    SeriesQuality,
)


_RUN_ID_PATTERN = re.compile(r"^\d{8}T\d{6}(?:\d{6})?Z$")
_UNIT_STATUSES = {"unknown", "verified", "converted"}
_Model = TypeVar("_Model")


class ImportValidationError(ValueError):
    """Raised when a collector artifact is unsafe or internally inconsistent."""


@dataclass(frozen=True)
class ImportSummary:
    run_id: str
    inserted_observations: int
    unchanged_observations: int
    revised_observations: int
    series_count: int


@dataclass(frozen=True)
class _ImportRow:
    source: str
    config: SeriesConfig
    quote_date: date
    price: Decimal
    unit: str | None
    unit_status: str
    fetched_at: datetime
    raw_path: str
    raw_sha256: str


def _load_json(path: Path, description: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ImportValidationError(f"could not load {description}: {exc}") from exc
    if not isinstance(value, dict):
        raise ImportValidationError(f"{description} must contain a JSON object")
    return value


def _run_id_from_report(report: dict[str, Any]) -> str:
    run_id = report.get("run_id")
    if not isinstance(run_id, str) or not _RUN_ID_PATTERN.fullmatch(run_id):
        raise ImportValidationError("quality report run_id is invalid")
    return run_id


def _prepare_run(
    session_factory: sessionmaker[Session], run_id: str, report: dict[str, Any]
) -> None:
    with session_factory.begin() as session:
        run = session.scalar(select(IngestRun).where(IngestRun.run_code == run_id))
        if run is None:
            run = IngestRun(run_code=run_id, task_type="import", status="running")
            session.add(run)
        run.task_type = "import"
        run.started_at = datetime.now(timezone.utc)
        run.finished_at = None
        run.status = "running"
        run.requested_series_count = _report_count(report, "requested_series")
        run.success_count = 0
        run.failed_count = 0
        run.skipped_count = 0
        run.inserted_observation_count = 0
        run.revised_observation_count = 0
        run.error_summary = None


def _report_count(report: dict[str, Any], name: str) -> int:
    value = report.get(name, 0)
    if type(value) is not int or value < 0:
        raise ImportValidationError(f"quality report {name} must be a non-negative integer")
    return value


def _mark_run_failed(
    session_factory: sessionmaker[Session], run_id: str, error: Exception
) -> None:
    message = " ".join(str(error).split())[:500]
    with session_factory.begin() as session:
        run = session.scalar(select(IngestRun).where(IngestRun.run_code == run_id))
        if run is not None:
            run.status = "failed"
            run.failed_count = max(run.failed_count, 1)
            run.finished_at = datetime.now(timezone.utc)
            run.error_summary = f"{type(error).__name__}: {message}"


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ImportValidationError(f"invalid {field}: {value!r}") from exc


def _parse_datetime(value: str, field: str) -> datetime:
    try:
        result = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ImportValidationError(f"invalid {field}: {value!r}") from exc
    if result.tzinfo is None:
        raise ImportValidationError(f"{field} must include a timezone")
    return result


def _parse_price(value: str) -> Decimal:
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError) as exc:
        raise ImportValidationError(f"invalid price: {value!r}") from exc
    if not result.is_finite() or result <= 0:
        raise ImportValidationError(f"price must be positive: {value!r}")
    return result


def _resolve_raw_path(project_root: Path, relative_path: str) -> Path:
    if not relative_path:
        raise ImportValidationError("raw_path is required")
    root = project_root.resolve()
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ImportValidationError("raw_path must remain within the project root") from exc
    return target


def _verify_raw_artifacts(project_root: Path, rows: Iterable[_ImportRow]) -> None:
    expected: dict[str, str] = {}
    for row in rows:
        previous_hash = expected.setdefault(row.raw_path, row.raw_sha256)
        if previous_hash != row.raw_sha256:
            raise ImportValidationError(
                f"raw_path {row.raw_path!r} has conflicting SHA-256 values"
            )
    for relative_path, expected_hash in expected.items():
        raw_path = _resolve_raw_path(project_root, relative_path)
        try:
            actual_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        except OSError as exc:
            raise ImportValidationError(f"could not read raw artifact {relative_path}: {exc}") from exc
        if actual_hash != expected_hash:
            raise ImportValidationError(
                f"SHA-256 mismatch for raw artifact {relative_path}"
            )


def _load_rows(csv_path: Path, configs: dict[str, SeriesConfig]) -> list[_ImportRow]:
    try:
        source = csv_path.open(encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise ImportValidationError(f"could not open prices CSV: {exc}") from exc

    result: list[_ImportRow] = []
    seen_dates: set[tuple[str, date]] = set()
    with source:
        reader = csv.DictReader(source)
        required = {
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
        }
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise ImportValidationError("prices CSV is missing required columns")
        for line_number, row in enumerate(reader, start=2):
            series_id = row["series_id"]
            config = configs.get(series_id)
            if config is None:
                raise ImportValidationError(
                    f"line {line_number} series_id is not present in configuration: {series_id}"
                )
            identity = {
                "herb": config.herb,
                "market": config.market,
                "origin": config.origin,
                "specification": config.specification,
            }
            for field, expected in identity.items():
                if row[field] != expected:
                    raise ImportValidationError(
                        f"line {line_number} {field} does not match configuration"
                    )
            quote_date = _parse_date(row["quote_date"], "quote_date")
            identity_key = (series_id, quote_date)
            if identity_key in seen_dates:
                raise ImportValidationError(
                    f"duplicate series/date row at line {line_number}: {series_id} {quote_date}"
                )
            seen_dates.add(identity_key)
            unit = row["unit"].strip() or None
            if unit != config.unit:
                raise ImportValidationError(
                    f"line {line_number} unit does not match configuration"
                )
            unit_status = row["unit_status"]
            if unit_status not in _UNIT_STATUSES:
                raise ImportValidationError(
                    f"line {line_number} has invalid unit_status: {unit_status}"
                )
            raw_sha256 = row["raw_sha256"].lower()
            if not re.fullmatch(r"[0-9a-f]{64}", raw_sha256):
                raise ImportValidationError(
                    f"line {line_number} raw_sha256 must be 64 lowercase hex characters"
                )
            source_code = row["source"].strip()
            if not source_code:
                raise ImportValidationError(f"line {line_number} source is required")
            result.append(
                _ImportRow(
                    source=source_code,
                    config=config,
                    quote_date=quote_date,
                    price=_parse_price(row["price"]),
                    unit=unit,
                    unit_status=unit_status,
                    fetched_at=_parse_datetime(row["fetched_at"], "fetched_at"),
                    raw_path=row["raw_path"],
                    raw_sha256=raw_sha256,
                )
            )
    if not result:
        raise ImportValidationError("prices CSV contains no data rows")
    return result


def _quality_by_series(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    entries = report.get("series")
    if not isinstance(entries, list):
        raise ImportValidationError("quality report series must be a list")
    result: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("series_id"), str):
            raise ImportValidationError("quality report contains an invalid series entry")
        series_id = entry["series_id"]
        if series_id in result:
            raise ImportValidationError(f"duplicate quality entry for {series_id}")
        result[series_id] = entry
    return result


def _get_or_create(
    session: Session,
    model: type[_Model],
    filters: dict[str, Any],
    defaults: dict[str, Any],
) -> _Model:
    instance = session.scalar(select(model).filter_by(**filters))
    if instance is None:
        instance = model(**filters, **defaults)
        session.add(instance)
        session.flush()
    return instance


def _series_for_config(
    session: Session, source_code: str, config: SeriesConfig, unit_status: str
) -> PriceSeries:
    source = _get_or_create(
        session,
        DataSource,
        {"code": source_code},
        {"name": source_code, "base_url": None},
    )
    series = session.scalar(
        select(PriceSeries).where(PriceSeries.series_code == config.series_id)
    )
    if series is not None:
        herb = session.get(Herb, series.herb_id)
        market = session.get(Market, series.market_id)
        region = session.get(Region, series.origin_region_id)
        specification = session.get(HerbSpecification, series.specification_id)
        actual_identity = (
            series.source_id,
            herb.name if herb is not None else None,
            market.name if market is not None else None,
            region.name if region is not None else None,
            specification.name if specification is not None else None,
        )
        expected_identity = (
            source.id,
            config.herb,
            config.market,
            config.origin,
            config.specification,
        )
        if actual_identity != expected_identity:
            raise ImportValidationError(
                f"existing price series dimensions changed for {config.series_id}"
            )
        request = config.request
        series.source_params = {
            "tcmId": request.tcm_id,
            "productId": request.product_id,
            "areaId": request.area_id,
            "mId": request.m_id,
            "mbsId": request.mbs_id,
        }
        series.source_unit = config.unit
        series.unit_status = unit_status
        return series

    herb = _get_or_create(
        session,
        Herb,
        {"code": generated_dimension_code("herb", config.herb)},
        {"name": config.herb},
    )
    market = _get_or_create(
        session,
        Market,
        {"code": generated_dimension_code("market", config.market)},
        {"name": config.market},
    )
    region = _get_or_create(
        session,
        Region,
        {"code": generated_dimension_code("region", config.origin)},
        {"name": config.origin, "level": "source"},
    )
    specification = _get_or_create(
        session,
        HerbSpecification,
        {"herb_id": herb.id, "name": config.specification},
        {"description": None},
    )
    request = config.request
    source_params = {
        "tcmId": request.tcm_id,
        "productId": request.product_id,
        "areaId": request.area_id,
        "mId": request.m_id,
        "mbsId": request.mbs_id,
    }
    series = PriceSeries(
        series_code=config.series_id,
        source_id=source.id,
        herb_id=herb.id,
        market_id=market.id,
        origin_region_id=region.id,
        specification_id=specification.id,
        source_params=source_params,
        source_unit=config.unit,
        unit_status=unit_status,
    )
    session.add(series)
    session.flush()
    return series


def _upsert_artifact(
    session: Session,
    run: IngestRun,
    series: PriceSeries,
    row: _ImportRow,
    project_root: Path,
) -> RawArtifact:
    artifact = session.scalar(
        select(RawArtifact).where(
            RawArtifact.run_id == run.id, RawArtifact.series_id == series.id
        )
    )
    raw_file = _resolve_raw_path(project_root, row.raw_path)
    if artifact is None:
        artifact = RawArtifact(run_id=run.id, series_id=series.id)
        session.add(artifact)
    artifact.relative_path = row.raw_path
    artifact.sha256 = row.raw_sha256
    artifact.file_size = raw_file.stat().st_size
    artifact.fetched_at = row.fetched_at
    artifact.content_type = "application/json"
    session.flush()
    return artifact


def _required_quality_count(entry: dict[str, Any], name: str) -> int:
    value = entry.get(name, 0)
    if type(value) is not int or value < 0:
        raise ImportValidationError(f"quality field {name} must be a non-negative integer")
    return value


def _upsert_quality(
    session: Session,
    run: IngestRun,
    series: PriceSeries,
    entry: dict[str, Any],
    row_count: int,
) -> None:
    if entry.get("status") != "success":
        raise ImportValidationError(f"quality status is not success for {series.series_code}")
    record_count = _required_quality_count(entry, "record_count")
    if record_count != row_count:
        raise ImportValidationError(
            f"quality record_count does not match CSV for {series.series_code}"
        )
    quality = session.scalar(
        select(SeriesQuality).where(
            SeriesQuality.run_id == run.id, SeriesQuality.series_id == series.id
        )
    )
    if quality is None:
        quality = SeriesQuality(run_id=run.id, series_id=series.id)
        session.add(quality)
    quality.record_count = record_count
    quality.first_date = (
        _parse_date(entry["first_date"], "quality first_date")
        if entry.get("first_date")
        else None
    )
    quality.last_date = (
        _parse_date(entry["last_date"], "quality last_date")
        if entry.get("last_date")
        else None
    )
    quality.missing_day_count = _required_quality_count(entry, "missing_days")
    quality.longest_gap_days = _required_quality_count(entry, "max_gap_days")
    quality.duplicate_count = _required_quality_count(entry, "duplicate_count")
    quality.conflict_count = _required_quality_count(entry, "conflict_count")
    quality.isolated_count = _required_quality_count(entry, "isolated_count")
    quality.distinct_price_count = _required_quality_count(entry, "distinct_prices")
    quality.price_change_count = _required_quality_count(entry, "price_changes")


def _chunks(values: list[date], size: int = 1000) -> Iterable[list[date]]:
    for offset in range(0, len(values), size):
        yield values[offset : offset + size]


def _import_observations(
    session: Session,
    run: IngestRun,
    series: PriceSeries,
    artifact: RawArtifact,
    rows: list[_ImportRow],
) -> tuple[int, int, int]:
    current: dict[date, PriceObservation] = {}
    dates = [row.quote_date for row in rows]
    for date_chunk in _chunks(dates):
        observations = session.scalars(
            select(PriceObservation).where(
                PriceObservation.series_id == series.id,
                PriceObservation.quote_date.in_(date_chunk),
            )
        )
        current.update({item.quote_date: item for item in observations})

    inserted = unchanged = revised = 0
    pending: list[PriceObservation] = []
    for row in rows:
        observation = current.get(row.quote_date)
        if observation is None:
            pending.append(
                PriceObservation(
                    series_id=series.id,
                    quote_date=row.quote_date,
                    source_price=row.price,
                    source_unit=row.unit,
                    normalized_price=None,
                    normalized_unit=None,
                    unit_status=row.unit_status,
                    raw_artifact_id=artifact.id,
                    first_seen_at=row.fetched_at,
                    last_seen_at=row.fetched_at,
                )
            )
            inserted += 1
            if len(pending) == 1000:
                session.add_all(pending)
                session.flush()
                pending.clear()
            continue

        changed = (
            observation.source_price != row.price
            or observation.source_unit != row.unit
            or observation.unit_status != row.unit_status
        )
        if changed:
            session.add(
                PriceRevision(
                    observation_id=observation.id,
                    discovered_run_id=run.id,
                    old_source_price=observation.source_price,
                    new_source_price=row.price,
                    old_source_unit=observation.source_unit,
                    new_source_unit=row.unit,
                    discovered_at=row.fetched_at,
                )
            )
            observation.source_price = row.price
            observation.source_unit = row.unit
            observation.unit_status = row.unit_status
            observation.normalized_price = None
            observation.normalized_unit = None
            revised += 1
        else:
            unchanged += 1
        observation.raw_artifact_id = artifact.id
        observation.last_seen_at = row.fetched_at
    if pending:
        session.add_all(pending)
        session.flush()
    return inserted, unchanged, revised


def import_collection_run(
    session_factory: sessionmaker[Session],
    config_path: Path,
    csv_path: Path,
    report_path: Path,
    project_root: Path,
) -> ImportSummary:
    """Validate and atomically import one collector run."""
    report = _load_json(Path(report_path), "quality report")
    run_id = _run_id_from_report(report)
    _prepare_run(session_factory, run_id, report)

    try:
        try:
            configured = load_series(Path(config_path))
        except ConfigError as exc:
            raise ImportValidationError(str(exc)) from exc
        configs = {item.series_id: item for item in configured}
        rows = _load_rows(Path(csv_path), configs)
        _verify_raw_artifacts(Path(project_root), rows)
        quality_entries = _quality_by_series(report)
        grouped: dict[str, list[_ImportRow]] = defaultdict(list)
        for row in rows:
            grouped[row.config.series_id].append(row)
        missing_quality = set(grouped) - set(quality_entries)
        if missing_quality:
            raise ImportValidationError(
                f"quality report is missing configured series: {sorted(missing_quality)}"
            )

        inserted = unchanged = revised = 0
        with session_factory.begin() as session:
            run = session.scalar(select(IngestRun).where(IngestRun.run_code == run_id))
            if run is None:
                raise RuntimeError(f"ingest run disappeared: {run_id}")
            for series_id, series_rows in grouped.items():
                sources = {row.source for row in series_rows}
                statuses = {row.unit_status for row in series_rows}
                evidence = {(row.raw_path, row.raw_sha256) for row in series_rows}
                if len(sources) != 1 or len(statuses) != 1 or len(evidence) != 1:
                    raise ImportValidationError(
                        f"series {series_id} has inconsistent source, unit status, or evidence"
                    )
                series = _series_for_config(
                    session,
                    next(iter(sources)),
                    series_rows[0].config,
                    next(iter(statuses)),
                )
                artifact = _upsert_artifact(
                    session, run, series, series_rows[0], Path(project_root)
                )
                _upsert_quality(
                    session,
                    run,
                    series,
                    quality_entries[series_id],
                    len(series_rows),
                )
                new_count, same_count, revision_count = _import_observations(
                    session, run, series, artifact, series_rows
                )
                inserted += new_count
                unchanged += same_count
                revised += revision_count

            run.status = "success"
            run.finished_at = datetime.now(timezone.utc)
            run.requested_series_count = _report_count(report, "requested_series")
            run.success_count = _report_count(report, "successful_series")
            run.failed_count = _report_count(report, "failed_series")
            run.skipped_count = _report_count(report, "skipped_series")
            run.inserted_observation_count = inserted
            run.revised_observation_count = revised
            run.error_summary = None

        return ImportSummary(
            run_id=run_id,
            inserted_observations=inserted,
            unchanged_observations=unchanged,
            revised_observations=revised,
            series_count=len(grouped),
        )
    except Exception as exc:
        _mark_run_failed(session_factory, run_id, exc)
        raise
