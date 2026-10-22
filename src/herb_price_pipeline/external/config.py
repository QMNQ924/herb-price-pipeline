import csv
import ipaddress
import json
import math
import re
import unicodedata
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from .models import AreaMapping, PolicyEvent, ProductionArea, ProductionStatistic, SupplySignal


class ExternalConfigError(ValueError):
    """Raised when external feature configuration is missing or invalid."""


_AREA_ID_PATTERN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_HOST_LABEL_PATTERN = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)\Z")
_WINDOWS_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
}

_PRODUCTION_HEADERS = (
    "record_id",
    "herb",
    "origin",
    "region_code",
    "feature_scope",
    "metric",
    "value",
    "unit",
    "period_start",
    "period_end",
    "published_at",
    "known_from",
    "source_org",
    "source_title",
    "source_url",
)
_POLICY_HEADERS = (
    "record_id",
    "herb",
    "origin",
    "region_code",
    "applicability",
    "policy_type",
    "published_at",
    "known_from",
    "effective_start",
    "effective_end",
    "subsidy_yuan_per_mu",
    "budget_yuan",
    "minimum_area_mu",
    "insurance_support",
    "evidence_level",
    "source_org",
    "source_title",
    "source_url",
)
_SUPPLY_HEADERS = (
    "record_id",
    "herb",
    "origin",
    "region_code",
    "signal_date",
    "known_from",
    "metric",
    "value",
    "unit",
    "source_level",
    "source_org",
    "source_title",
    "source_url",
)

_T = TypeVar("_T")


def _required_text(item: dict[str, Any], key: str, context: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ExternalConfigError(f"{context}.{key} must be a non-empty string")
    return value.strip()


def _optional_text(item: dict[str, Any], key: str, context: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ExternalConfigError(f"{context}.{key} must be a non-empty string or null")
    return value.strip()


def _finite_float(item: dict[str, Any], key: str, context: str) -> float:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExternalConfigError(f"{context}.{key} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ExternalConfigError(f"{context}.{key} must be a finite number") from exc
    if not math.isfinite(result):
        raise ExternalConfigError(f"{context}.{key} must be a finite number")
    return result


def _validate_https(value: str, context: str) -> str:
    error = f"{context} must be an HTTPS URL"
    if any(character.isspace() or unicodedata.category(character) == "Cc" for character in value):
        raise ExternalConfigError(error)
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError as exc:
        raise ExternalConfigError(error) from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ExternalConfigError(error)
    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        try:
            ascii_hostname = parsed.hostname.encode("idna").decode("ascii").rstrip(".")
        except UnicodeError as exc:
            raise ExternalConfigError(error) from exc
        if not ascii_hostname or len(ascii_hostname) > 253 or any(
            not _HOST_LABEL_PATTERN.fullmatch(label) for label in ascii_hostname.split(".")
        ):
            raise ExternalConfigError(error)
    return value


def _validate_area_id(value: str, context: str) -> str:
    if not _AREA_ID_PATTERN.fullmatch(value):
        raise ExternalConfigError(f"{context}.area_id must be a safe lowercase filesystem component")
    if value.split(".", 1)[0] in _WINDOWS_RESERVED_NAMES:
        raise ExternalConfigError(f"{context}.area_id must not be a Windows reserved name")
    return value


def _json_date(item: dict[str, Any], key: str, context: str) -> date:
    value = _required_text(item, key, context)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ExternalConfigError(f"{context}.{key} must be an ISO date") from exc


def _parse_area(item: Any, context: str) -> ProductionArea:
    if not isinstance(item, dict):
        raise ExternalConfigError(f"{context} must be an object")
    area_id = _validate_area_id(_required_text(item, "area_id", context), context)
    latitude = _finite_float(item, "latitude", context)
    longitude = _finite_float(item, "longitude", context)
    weight = _finite_float(item, "weight", context)
    if not -90 <= latitude <= 90:
        raise ExternalConfigError(f"{context}.latitude must be between -90 and 90")
    if not -180 <= longitude <= 180:
        raise ExternalConfigError(f"{context}.longitude must be between -180 and 180")
    if not 0 < weight <= 1:
        raise ExternalConfigError(f"{context}.weight must be in (0, 1]")
    raw_source_url = item.get("source_url")
    source_url = _validate_https(
        raw_source_url if isinstance(raw_source_url, str) else "",
        f"{context}.source_url",
    )
    coordinate_system = _required_text(item, "coordinate_system", context)
    if coordinate_system != "WGS84":
        raise ExternalConfigError(f"{context}.coordinate_system must be WGS84")
    raw_coordinate_source_url = item.get("coordinate_source_url")
    coordinate_source_url = _validate_https(
        raw_coordinate_source_url if isinstance(raw_coordinate_source_url, str) else "",
        f"{context}.coordinate_source_url",
    )
    return ProductionArea(
        area_id=area_id,
        province=_required_text(item, "province", context),
        city=_required_text(item, "city", context),
        county=_required_text(item, "county", context),
        region_code=_required_text(item, "region_code", context),
        latitude=latitude,
        longitude=longitude,
        coordinate_system=coordinate_system,
        coordinate_source_url=coordinate_source_url,
        coordinate_retrieved_at=_json_date(item, "coordinate_retrieved_at", context),
        weight=weight,
        mapping_precision=_required_text(item, "mapping_precision", context),
        mapping_basis=_required_text(item, "mapping_basis", context),
        source_url=source_url,
    )


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ExternalConfigError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_production_areas(path: Path) -> dict[tuple[str, str], AreaMapping]:
    try:
        with path.open(encoding="utf-8") as config_file:
            document = json.load(config_file, object_pairs_hook=_reject_duplicate_json_keys)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExternalConfigError(f"could not load production area configuration: {exc}") from exc

    if not isinstance(document, dict):
        raise ExternalConfigError("production area configuration must be a JSON object")
    entries = document.get("mappings")
    if not isinstance(entries, list):
        raise ExternalConfigError("mappings must be a list")

    result: dict[tuple[str, str], AreaMapping] = {}
    area_definitions: dict[str, ProductionArea] = {}
    for index, item in enumerate(entries):
        context = f"mappings[{index}]"
        if not isinstance(item, dict):
            raise ExternalConfigError(f"{context} must be an object")
        herb = _required_text(item, "herb", context)
        origin = _required_text(item, "origin", context)
        key = (herb, origin)
        if key in result:
            raise ExternalConfigError(f"duplicate herb and origin mapping: {herb}, {origin}")

        status = _required_text(item, "status", context)
        if status not in {"resolved", "unresolved"}:
            raise ExternalConfigError(f"{context}.status must be resolved or unresolved")
        raw_reason = item.get("reason")
        if status == "unresolved" and (not isinstance(raw_reason, str) or not raw_reason.strip()):
            raise ExternalConfigError(f"{context} unresolved mapping must contain a non-empty reason")
        reason = _optional_text(item, "reason", context)
        raw_areas = item.get("areas", [])
        if not isinstance(raw_areas, list):
            raise ExternalConfigError(f"{context}.areas must be a list")
        if status == "resolved" and not raw_areas:
            raise ExternalConfigError(f"{context} resolved mapping must contain areas")
        if status == "unresolved" and raw_areas:
            raise ExternalConfigError(f"{context} unresolved mapping must not contain areas")
        parsed_areas = tuple(
            _parse_area(area, f"{context}.areas[{area_index}]")
            for area_index, area in enumerate(raw_areas)
        )
        area_ids = [area.area_id for area in parsed_areas]
        if len(area_ids) != len(set(area_ids)):
            raise ExternalConfigError(f"{context} contains duplicate area_id")
        canonical_areas: list[ProductionArea] = []
        for area in parsed_areas:
            existing = area_definitions.get(area.area_id)
            if existing is not None and existing != area:
                raise ExternalConfigError(f"conflicting definition for area_id: {area.area_id}")
            if existing is None:
                area_definitions[area.area_id] = area
                existing = area
            canonical_areas.append(existing)
        areas = tuple(canonical_areas)
        if status == "resolved" and abs(math.fsum(area.weight for area in areas) - 1.0) > 1e-9:
            raise ExternalConfigError(f"{context} resolved area weights must sum to 1")
        result[key] = AreaMapping(herb=herb, origin=origin, status=status, reason=reason, areas=areas)
    return result


def _csv_text(row: dict[str, str], key: str, context: str) -> str:
    value = row[key]
    if not value.strip():
        raise ExternalConfigError(f"{context}.{key} must be a non-empty string")
    return value.strip()


def _csv_date(row: dict[str, str], key: str, context: str, *, optional: bool = False) -> date | None:
    value = row[key].strip()
    if not value and optional:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ExternalConfigError(f"{context}.{key} must be an ISO date") from exc


def _csv_decimal(
    row: dict[str, str], key: str, context: str, *, optional: bool = False
) -> Decimal | None:
    value = row[key].strip()
    if not value and optional:
        return None
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ExternalConfigError(f"{context}.{key} must be a decimal number") from exc
    if not result.is_finite():
        raise ExternalConfigError(f"{context}.{key} must be a finite decimal number")
    return result


def _csv_boolean(row: dict[str, str], key: str, context: str, *, optional: bool = False) -> bool | None:
    value = row[key].strip()
    if not value and optional:
        return None
    if value == "true":
        return True
    if value == "false":
        return False
    raise ExternalConfigError(f"{context}.{key} must be true or false" + (" or empty" if optional else ""))


def _csv_choice(row: dict[str, str], key: str, allowed: set[str], context: str) -> str:
    value = _csv_text(row, key, context)
    if value not in allowed:
        raise ExternalConfigError(
            f"{context}.{key} must be one of: {', '.join(sorted(allowed))}"
        )
    return value


def _load_csv(
    path: Path,
    expected_headers: tuple[str, ...],
    parser: Callable[[dict[str, str], str], _T],
) -> list[_T]:
    try:
        with path.open(encoding="utf-8", newline="") as csv_file:
            reader = csv.DictReader(csv_file, strict=True)
            if tuple(reader.fieldnames or ()) != expected_headers:
                raise ExternalConfigError(
                    f"invalid CSV header: expected {','.join(expected_headers)}"
                )
            result: list[_T] = []
            seen_record_ids: set[str] = set()
            for row_number, row in enumerate(reader, start=2):
                context = f"row {row_number}"
                if None in row or any(value is None for value in row.values()):
                    raise ExternalConfigError(f"{context} does not match the CSV header")
                record_id = _csv_text(row, "record_id", context)
                if record_id in seen_record_ids:
                    raise ExternalConfigError(f"duplicate record_id: {record_id}")
                seen_record_ids.add(record_id)
                result.append(parser(row, context))
            return result
    except ExternalConfigError:
        raise
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ExternalConfigError(f"could not load external CSV configuration: {exc}") from exc


def _published_dates(row: dict[str, str], context: str) -> tuple[date, date]:
    published_at = _csv_date(row, "published_at", context)
    known_from = _csv_date(row, "known_from", context)
    assert published_at is not None and known_from is not None
    if known_from < published_at:
        raise ExternalConfigError(f"{context}.known_from must not be before published_at")
    return published_at, known_from


def _parse_production_statistic(row: dict[str, str], context: str) -> ProductionStatistic:
    published_at, known_from = _published_dates(row, context)
    value = _csv_decimal(row, "value", context)
    period_start = _csv_date(row, "period_start", context)
    period_end = _csv_date(row, "period_end", context)
    assert value is not None and period_start is not None and period_end is not None
    if period_start > period_end:
        raise ExternalConfigError(f"{context}.period_start must not be after period_end")
    source_url = _validate_https(row["source_url"], f"{context}.source_url")
    return ProductionStatistic(
        record_id=_csv_text(row, "record_id", context),
        herb=_csv_text(row, "herb", context),
        origin=_csv_text(row, "origin", context),
        region_code=_csv_text(row, "region_code", context),
        feature_scope=_csv_choice(
            row,
            "feature_scope",
            {"origin_level", "representative_county_context"},
            context,
        ),
        metric=_csv_text(row, "metric", context),
        value=value,
        unit=_csv_text(row, "unit", context),
        period_start=period_start,
        period_end=period_end,
        published_at=published_at,
        known_from=known_from,
        source_org=_csv_text(row, "source_org", context),
        source_title=_csv_text(row, "source_title", context),
        source_url=source_url,
    )


def load_production_statistics(path: Path) -> list[ProductionStatistic]:
    return _load_csv(path, _PRODUCTION_HEADERS, _parse_production_statistic)


def _parse_policy_event(row: dict[str, str], context: str) -> PolicyEvent:
    published_at, known_from = _published_dates(row, context)
    effective_start = _csv_date(row, "effective_start", context)
    assert effective_start is not None
    effective_end = _csv_date(row, "effective_end", context, optional=True)
    if effective_end is not None and effective_start > effective_end:
        raise ExternalConfigError(f"{context}.effective_start must not be after effective_end")
    source_url = _validate_https(row["source_url"], f"{context}.source_url")
    return PolicyEvent(
        record_id=_csv_text(row, "record_id", context),
        herb=_csv_text(row, "herb", context),
        origin=_csv_text(row, "origin", context),
        region_code=_csv_text(row, "region_code", context),
        applicability=_csv_choice(
            row,
            "applicability",
            {"origin_level", "context_only"},
            context,
        ),
        policy_type=_csv_text(row, "policy_type", context),
        published_at=published_at,
        known_from=known_from,
        effective_start=effective_start,
        effective_end=effective_end,
        subsidy_yuan_per_mu=_csv_decimal(row, "subsidy_yuan_per_mu", context, optional=True),
        budget_yuan=_csv_decimal(row, "budget_yuan", context, optional=True),
        minimum_area_mu=_csv_decimal(row, "minimum_area_mu", context, optional=True),
        insurance_support=_csv_boolean(row, "insurance_support", context, optional=True),
        evidence_level=_csv_text(row, "evidence_level", context),
        source_org=_csv_text(row, "source_org", context),
        source_title=_csv_text(row, "source_title", context),
        source_url=source_url,
    )


def load_policy_events(path: Path) -> list[PolicyEvent]:
    return _load_csv(path, _POLICY_HEADERS, _parse_policy_event)


def _parse_supply_signal(row: dict[str, str], context: str) -> SupplySignal:
    signal_date = _csv_date(row, "signal_date", context)
    known_from = _csv_date(row, "known_from", context)
    value = _csv_decimal(row, "value", context)
    assert signal_date is not None and known_from is not None and value is not None
    source_url = _validate_https(row["source_url"], f"{context}.source_url")
    return SupplySignal(
        record_id=_csv_text(row, "record_id", context),
        herb=_csv_text(row, "herb", context),
        origin=_csv_text(row, "origin", context),
        region_code=_csv_text(row, "region_code", context),
        signal_date=signal_date,
        known_from=known_from,
        metric=_csv_text(row, "metric", context),
        value=value,
        unit=_csv_text(row, "unit", context),
        source_level=_csv_text(row, "source_level", context),
        source_org=_csv_text(row, "source_org", context),
        source_title=_csv_text(row, "source_title", context),
        source_url=source_url,
    )


def load_supply_signals(path: Path) -> list[SupplySignal]:
    return _load_csv(path, _SUPPLY_HEADERS, _parse_supply_signal)
