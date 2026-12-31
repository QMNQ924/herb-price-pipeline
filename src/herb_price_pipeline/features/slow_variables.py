from __future__ import annotations

import math
import re
from bisect import bisect_right
from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from herb_price_pipeline.external.models import PolicyEvent, ProductionStatistic, SupplySignal
from herb_price_pipeline.features.weather import _validate_price_rows


PRODUCTION_FEATURES = {
    ("planted_area", "mu"): "production_area_mu",
    ("production", "tonne"): "production_tonne",
    ("yield", "kg_per_mu"): "production_yield_kg_per_mu",
}

CONTEXT_PRODUCTION_FEATURES = {
    ("planted_area", "mu"): "context_production_area_mu",
    ("fresh_production_sales", "tonne"): "context_fresh_production_sales_tonne",
}

_PRODUCTION_METADATA_SUFFIXES = (
    "period_end",
    "published_at",
    "known_from",
    "record_id",
)
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


def _validate_date(value: Any, field: str, record_id: str, *, optional: bool = False) -> date | None:
    if value is None and optional:
        return None
    if not isinstance(value, date):
        raise ValueError(f"{record_id} {field} must be a date")
    return value


def _validate_text(value: Any, field: str, record_id: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{record_id} {field} must be non-empty text without whitespace")
    return value


def _decimal_to_float(value: Decimal, field: str, record_id: str) -> float:
    if not isinstance(value, Decimal):
        raise ValueError(f"{record_id} {field} must be Decimal")
    if not value.is_finite():
        raise ValueError(f"{record_id} {field} must be finite")
    try:
        result = float(value)
        round_trip = Decimal(str(result))
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(f"{record_id} {field} cannot be represented as float") from exc
    if not math.isfinite(result):
        raise ValueError(f"{record_id} {field} must be finite")
    if round_trip != value:
        raise ValueError(f"{record_id} {field} loses precision when converted to float")
    return result


def _require_nonnegative(value: Decimal, field: str, record_id: str) -> None:
    if value < 0:
        raise ValueError(f"{record_id} {field} must be non-negative")


def _decimal_sum_to_float(values: Sequence[Decimal], field: str, context: str) -> float:
    total = sum(values, start=Decimal(0))
    return _decimal_to_float(total, field, context)


def _unique_record_ids(records: Sequence[Any], kind: str) -> None:
    seen: set[str] = set()
    for record in records:
        record_id = _validate_text(getattr(record, "record_id", None), "record_id", kind)
        if record_id in seen:
            raise ValueError(f"duplicate {kind} record_id: {record_id}")
        seen.add(record_id)


def _validate_statistics(records: Sequence[ProductionStatistic]) -> list[ProductionStatistic]:
    if isinstance(records, (str, bytes)):
        raise TypeError("production_statistics must be a sequence")
    result = list(records)
    _unique_record_ids(result, "production statistic")
    for record in result:
        if not isinstance(record, ProductionStatistic):
            raise TypeError("production_statistics contains a non-ProductionStatistic value")
        for field in ("herb", "origin", "metric", "unit", "region_code"):
            _validate_text(getattr(record, field), field, record.record_id)
        if record.feature_scope not in {"origin_level", "representative_county_context"}:
            raise ValueError(f"{record.record_id} has invalid feature_scope")
        period_start = _validate_date(record.period_start, "period_start", record.record_id)
        period_end = _validate_date(record.period_end, "period_end", record.record_id)
        published_at = _validate_date(record.published_at, "published_at", record.record_id)
        known_from = _validate_date(record.known_from, "known_from", record.record_id)
        assert period_start and period_end and published_at and known_from
        if period_start > period_end:
            raise ValueError(f"{record.record_id} period_start is after period_end")
        if published_at > known_from:
            raise ValueError(f"{record.record_id} published_at is after known_from")
        if period_end > known_from:
            raise ValueError(f"{record.record_id} period_end must not be after known_from")
        _decimal_to_float(record.value, "value", record.record_id)
        _require_nonnegative(record.value, "value", record.record_id)
    evidence_groups: dict[
        tuple[str, str, str, str, str, date, date],
        tuple[Decimal, date, str],
    ] = {}
    for record in result:
        key = (
            record.herb,
            record.origin,
            record.feature_scope,
            record.metric,
            record.unit,
            record.known_from,
            record.period_end,
        )
        signature = (record.value, record.period_start, record.region_code)
        previous = evidence_groups.get(key)
        if previous is not None and previous != signature:
            raise ValueError(
                "conflicting production evidence for the same identity, known_from and period_end"
            )
        evidence_groups[key] = signature
    return result


def _validate_policies(records: Sequence[PolicyEvent]) -> list[PolicyEvent]:
    if isinstance(records, (str, bytes)):
        raise TypeError("policy_events must be a sequence")
    result = list(records)
    _unique_record_ids(result, "policy")
    for record in result:
        if not isinstance(record, PolicyEvent):
            raise TypeError("policy_events contains a non-PolicyEvent value")
        for field in ("herb", "origin", "region_code", "policy_type"):
            _validate_text(getattr(record, field), field, record.record_id)
        if record.applicability not in {"origin_level", "context_only"}:
            raise ValueError(f"{record.record_id} has invalid applicability")
        if record.evidence_level not in {
            "explicit_amount",
            "eligibility_only",
            "direction_only",
        }:
            raise ValueError(f"{record.record_id} has invalid evidence_level")
        published_at = _validate_date(record.published_at, "published_at", record.record_id)
        known_from = _validate_date(record.known_from, "known_from", record.record_id)
        effective_start = _validate_date(record.effective_start, "effective_start", record.record_id)
        effective_end = _validate_date(
            record.effective_end, "effective_end", record.record_id, optional=True
        )
        assert published_at and known_from and effective_start
        if published_at > known_from:
            raise ValueError(f"{record.record_id} published_at is after known_from")
        if effective_end is not None and effective_start > effective_end:
            raise ValueError(f"{record.record_id} effective_start is after effective_end")
        for field in ("subsidy_yuan_per_mu", "budget_yuan", "minimum_area_mu"):
            value = getattr(record, field)
            if value is not None:
                _decimal_to_float(value, field, record.record_id)
                _require_nonnegative(value, field, record.record_id)
        if record.subsidy_yuan_per_mu is not None and record.evidence_level != "explicit_amount":
            raise ValueError(
                f"{record.record_id} evidence_level must be explicit_amount when subsidy_yuan_per_mu is present"
            )
        if record.insurance_support is not None and not isinstance(record.insurance_support, bool):
            raise ValueError(f"{record.record_id} insurance_support must be bool or null")
    return result


def _validate_supply(records: Sequence[SupplySignal]) -> list[SupplySignal]:
    if isinstance(records, (str, bytes)):
        raise TypeError("supply_signals must be a sequence")
    result = list(records)
    _unique_record_ids(result, "supply")
    for record in result:
        if not isinstance(record, SupplySignal):
            raise TypeError("supply_signals contains a non-SupplySignal value")
        for field in ("herb", "origin", "region_code", "metric", "unit", "source_level"):
            _validate_text(getattr(record, field), field, record.record_id)
        if record.source_level not in {"official", "market_operator", "merchant_report"}:
            raise ValueError(f"{record.record_id} has invalid source_level")
        _validate_date(record.signal_date, "signal_date", record.record_id)
        _validate_date(record.known_from, "known_from", record.record_id)
        _decimal_to_float(record.value, "value", record.record_id)
        _require_nonnegative(record.value, "value", record.record_id)
    return result


def _initialize_production_columns(result: pd.DataFrame) -> None:
    for output in (*PRODUCTION_FEATURES.values(), *CONTEXT_PRODUCTION_FEATURES.values()):
        result[output] = pd.Series(math.nan, index=result.index, dtype="float64")
        result[f"{output}_missing"] = pd.Series(True, index=result.index, dtype="bool")
        for suffix in _PRODUCTION_METADATA_SUFFIXES:
            result[f"{output}_{suffix}"] = None


def _attach_production(
    result: pd.DataFrame, records: Sequence[ProductionStatistic]
) -> None:
    _initialize_production_columns(result)
    feature_records: dict[tuple[str, str, str], list[ProductionStatistic]] = {}
    for record in records:
        mapping = (
            PRODUCTION_FEATURES
            if record.feature_scope == "origin_level"
            else CONTEXT_PRODUCTION_FEATURES
        )
        output = mapping.get((record.metric, record.unit))
        if output is not None:
            feature_records.setdefault((record.herb, record.origin, output), []).append(record)
    keys = result[["herb", "origin", "week_end"]]
    for row_index, herb, origin, stamp in keys.itertuples(name=None):
        week_date = stamp.date()
        for output in (*PRODUCTION_FEATURES.values(), *CONTEXT_PRODUCTION_FEATURES.values()):
            candidates = [
                record
                for record in feature_records.get((herb, origin, output), [])
                if record.period_end <= week_date and record.known_from <= week_date
            ]
            if not candidates:
                continue
            selected = max(
                candidates,
                key=lambda record: (
                    record.known_from,
                    record.period_end,
                    record.published_at,
                    record.record_id,
                ),
            )
            result.at[row_index, output] = _decimal_to_float(
                selected.value, "value", selected.record_id
            )
            result.at[row_index, f"{output}_missing"] = False
            result.at[row_index, f"{output}_period_end"] = selected.period_end
            result.at[row_index, f"{output}_published_at"] = selected.published_at
            result.at[row_index, f"{output}_known_from"] = selected.known_from
            result.at[row_index, f"{output}_record_id"] = selected.record_id


def _active_policies(
    records: Sequence[PolicyEvent], herb: str, origin: str, week_end: date, applicability: str
) -> list[PolicyEvent]:
    return [
        record
        for record in records
        if record.herb == herb
        and record.origin == origin
        and record.applicability == applicability
        and record.known_from <= week_end
        and record.effective_start <= week_end
        and (record.effective_end is None or week_end <= record.effective_end)
    ]


def _known_policy_evidence(
    records: Sequence[PolicyEvent], herb: str, origin: str, week_end: date, applicability: str
) -> list[PolicyEvent]:
    return [
        record
        for record in records
        if record.herb == herb
        and record.origin == origin
        and record.applicability == applicability
        and record.known_from <= week_end
    ]


def _insurance_aggregate(records: Sequence[PolicyEvent]) -> bool | None:
    values = [record.insurance_support for record in records if record.insurance_support is not None]
    if not values:
        return None
    return any(values)


def _attach_policies(result: pd.DataFrame, records: Sequence[PolicyEvent]) -> None:
    result["active_policy_count"] = pd.Series(math.nan, index=result.index, dtype="float64")
    result["active_policy_count_missing"] = pd.Series(True, index=result.index, dtype="bool")
    result["policy_subsidy_yuan_per_mu_max"] = pd.Series(math.nan, index=result.index, dtype="float64")
    result["policy_subsidy_yuan_per_mu_sum"] = pd.Series(math.nan, index=result.index, dtype="float64")
    result["policy_subsidy_yuan_per_mu_missing"] = pd.Series(True, index=result.index, dtype="bool")
    result["policy_insurance_support"] = pd.Series([None] * len(result), dtype="object")
    result["policy_insurance_support_missing"] = pd.Series(True, index=result.index, dtype="bool")
    result["policy_weeks_since_latest_effective_start"] = pd.Series(
        math.nan, index=result.index, dtype="float64"
    )
    result["policy_weeks_since_latest_effective_start_missing"] = pd.Series(
        True, index=result.index, dtype="bool"
    )
    result["context_policy_count"] = pd.Series(math.nan, index=result.index, dtype="float64")
    result["context_policy_count_missing"] = pd.Series(True, index=result.index, dtype="bool")
    result["context_policy_has_explicit_subsidy"] = pd.Series(
        [None] * len(result), dtype="object"
    )
    result["context_policy_has_explicit_subsidy_missing"] = pd.Series(
        True, index=result.index, dtype="bool"
    )
    result["context_policy_insurance_support"] = pd.Series([None] * len(result), dtype="object")
    result["context_policy_insurance_support_missing"] = pd.Series(
        True, index=result.index, dtype="bool"
    )

    keys = result[["herb", "origin", "week_end"]]
    for index, herb, origin, stamp in keys.itertuples(name=None):
        week_end = stamp.date()
        known_direct = _known_policy_evidence(
            records, herb, origin, week_end, "origin_level"
        )
        known_context = _known_policy_evidence(
            records, herb, origin, week_end, "context_only"
        )
        direct = _active_policies(records, herb, origin, week_end, "origin_level")
        context = _active_policies(records, herb, origin, week_end, "context_only")
        if known_direct:
            result.at[index, "active_policy_count"] = float(len(direct))
            result.at[index, "active_policy_count_missing"] = False
        subsidy_decimals = [
            record.subsidy_yuan_per_mu
            for record in direct
            if record.evidence_level == "explicit_amount"
            and record.subsidy_yuan_per_mu is not None
        ]
        if subsidy_decimals:
            subsidies = [
                _decimal_to_float(value, "subsidy_yuan_per_mu", "active policy evidence")
                for value in subsidy_decimals
            ]
            result.at[index, "policy_subsidy_yuan_per_mu_max"] = max(subsidies)
            result.at[index, "policy_subsidy_yuan_per_mu_sum"] = _decimal_sum_to_float(
                subsidy_decimals, "subsidy_yuan_per_mu sum", "active policy evidence"
            )
            result.at[index, "policy_subsidy_yuan_per_mu_missing"] = False
        insurance = _insurance_aggregate(direct)
        if insurance is not None:
            result.at[index, "policy_insurance_support"] = insurance
            result.at[index, "policy_insurance_support_missing"] = False
        if direct:
            latest_start = max(record.effective_start for record in direct)
            result.at[index, "policy_weeks_since_latest_effective_start"] = (
                week_end - latest_start
            ).days // 7
            result.at[index, "policy_weeks_since_latest_effective_start_missing"] = False

        if known_context:
            result.at[index, "context_policy_count"] = float(len(context))
            result.at[index, "context_policy_count_missing"] = False
            result.at[index, "context_policy_has_explicit_subsidy"] = any(
                record.evidence_level == "explicit_amount"
                and record.subsidy_yuan_per_mu is not None
                for record in context
            )
            result.at[index, "context_policy_has_explicit_subsidy_missing"] = False
            context_insurance = _insurance_aggregate(context)
            if context_insurance is not None:
                result.at[index, "context_policy_insurance_support"] = context_insurance
                result.at[index, "context_policy_insurance_support_missing"] = False


def _slug(value: str) -> str:
    slug = _SLUG_PATTERN.sub("_", value.lower()).strip("_")
    if not slug:
        raise ValueError(f"supply metric/unit cannot form a safe slug: {value!r}")
    return slug


def _sunday(value: date) -> date:
    return value.fromordinal(value.toordinal() + (6 - value.weekday()))


def _supply_columns(
    records: Sequence[SupplySignal], forbidden_columns: set[str]
) -> dict[tuple[str, str], str]:
    result: dict[tuple[str, str], str] = {}
    reverse: dict[str, tuple[str, str]] = {}
    for record in records:
        key = (record.metric, record.unit)
        base = f"supply_{_slug(record.metric)}_{_slug(record.unit)}"
        previous = reverse.get(base)
        if previous is not None and previous != key:
            raise ValueError(f"supply slug collision: {previous!r} and {key!r} both map to {base}")
        reverse[base] = key
        result[key] = base
    generated: dict[str, tuple[str, str]] = {}
    for key, base in result.items():
        for column in (
            base,
            f"{base}_missing",
            f"{base}_weeks_since_last_record",
            f"{base}_source_level",
        ):
            if column in forbidden_columns:
                raise ValueError(f"supply column collision with existing column: {column}")
            previous = generated.get(column)
            if previous is not None and previous != key:
                raise ValueError(
                    f"supply column collision: {previous!r} and {key!r} both generate {column}"
                )
            generated[column] = key
    return result


def _attach_supply(result: pd.DataFrame, records: Sequence[SupplySignal], *, reserved=()) -> None:
    columns = _supply_columns(records, set(result.columns).union(reserved))
    for base in sorted(columns.values()):
        result[base] = pd.Series(math.nan, index=result.index, dtype="float64")
        result[f"{base}_missing"] = pd.Series(True, index=result.index, dtype="bool")
        result[f"{base}_weeks_since_last_record"] = pd.Series(
            math.nan, index=result.index, dtype="float64"
        )
        result[f"{base}_source_level"] = None

    aggregates: dict[tuple[str, str, str, str, date], dict[str, Any]] = {}
    for record in records:
        available_date = max(record.signal_date, record.known_from)
        week = _sunday(available_date)
        key = (record.herb, record.origin, record.metric, record.unit, week)
        aggregate = aggregates.setdefault(key, {"values": [], "source_levels": set()})
        aggregate["values"].append(record.value)
        aggregate["source_levels"].add(record.source_level)

    histories: dict[tuple[str, str, str, str], list[tuple[date, float, str]]] = {}
    for (herb, origin, metric, unit, week), aggregate in aggregates.items():
        histories.setdefault((herb, origin, metric, unit), []).append(
            (
                week,
                _decimal_sum_to_float(
                    aggregate["values"], "supply weekly sum", "supply weekly aggregate"
                ),
                "|".join(sorted(aggregate["source_levels"])),
            )
        )
    for history in histories.values():
        history.sort(key=lambda item: item[0])
    history_dates = {
        key: [entry[0] for entry in history]
        for key, history in histories.items()
    }

    keys = result[["herb", "origin", "week_end"]]
    ordered_columns = sorted(columns.items(), key=lambda item: item[1])
    for index, herb, origin, stamp in keys.itertuples(name=None):
        week_end = stamp.date()
        for (metric, unit), base in ordered_columns:
            history = histories.get((herb, origin, metric, unit), [])
            dates = history_dates.get((herb, origin, metric, unit), [])
            position = bisect_right(dates, week_end)
            if position == 0:
                continue
            record_week, value, source_level = history[position - 1]
            result.at[index, base] = value
            result.at[index, f"{base}_missing"] = False
            result.at[index, f"{base}_weeks_since_last_record"] = (
                week_end - record_week
            ).days // 7
            result.at[index, f"{base}_source_level"] = source_level


def attach_slow_variables(
    price_weekly: pd.DataFrame,
    production_statistics: Sequence[ProductionStatistic],
    policy_events: Sequence[PolicyEvent],
    supply_signals: Sequence[SupplySignal],
) -> pd.DataFrame:
    """Attach publication-aware production, policy and supply features.

    The input row order and cardinality are retained and the result intentionally
    uses a stable RangeIndex, even when the caller supplied a non-unique index.
    Production and supply use
    backward as-of selection on `known_from`/availability, while policies must
    be both known and active at the price week's end.
    """

    result = _validate_price_rows(price_weekly)
    statistics = _validate_statistics(production_statistics)
    policies = _validate_policies(policy_events)
    supplies = _validate_supply(supply_signals)
    # Production, policy and supply depend on origin and week, not on a
    # market's own price. Compute this evidence only once per distinct key.
    keys = ["herb", "origin", "week_end"]
    lookup = pd.MultiIndex.from_frame(result[keys])
    if lookup.is_unique:
        evidence = result
    else:
        evidence = result.loc[~lookup.duplicated(), keys].reset_index(drop=True)
    _attach_production(evidence, statistics)
    _attach_policies(evidence, policies)
    _attach_supply(evidence, supplies, reserved=result.columns)
    if evidence is not result:
        expanded = evidence.set_index(keys).reindex(lookup).reset_index(drop=True)
        result[expanded.columns] = expanded
    if len(result) != len(price_weekly):
        raise AssertionError("slow-variable join changed row cardinality")
    if result.duplicated(["series_id", "week_end"], keep=False).any():
        raise AssertionError("slow-variable join created duplicate price keys")
    return result
