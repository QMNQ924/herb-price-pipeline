"""Read-only access to a frozen, identity-checked monthly mining snapshot."""
from __future__ import annotations

import json
import math
import os
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.database.models import (
    DataSource, Herb, HerbDisplayConfig, HerbSpecification, Market, PriceSeries, Region,
)


router = APIRouter(prefix="/api/v1/mining")
MAX_BUNDLE_BYTES = 4 * 1024 * 1024
IDENTITY = ("series_id", "source", "herb", "market", "origin", "specification", "unit", "unit_status", "api_series_id", "herb_id")
FEATURES = ["mean_return_pct", "volatility_pct", "large_change_fraction"]


class MiningModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Text = Annotated[str, Field(min_length=1, max_length=256, pattern=r"\S")]
Count = Annotated[int, Field(ge=0)]
PositiveId = Annotated[int, Field(gt=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Nonnegative = Annotated[float, Field(ge=0)]
Correlation = Annotated[float, Field(ge=-1, le=1)]
Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


def _iso_date(value: str) -> str:
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("Date must use YYYY-MM-DD")
    return value


IsoDate = Annotated[str, AfterValidator(_iso_date)]


class MiningPeriod(MiningModel):
    start: Month
    end: Month | None
    common_months: Annotated[list[Month], Field(max_length=1200)]

    @model_validator(mode="after")
    def validate_calendar(self) -> Self:
        if self.common_months != sorted(set(self.common_months)):
            raise ValueError("Common months must be unique and ordered")
        if self.end is None:
            if self.common_months:
                raise ValueError("An empty period cannot contain months")
        elif self.end < self.start or any(not self.start <= month <= self.end for month in self.common_months):
            raise ValueError("Months outside the declared period")
        return self


class MiningIdentity(MiningModel):
    series_id: Text
    source: Text
    herb: Text
    market: Text
    origin: Text
    specification: Text
    unit: Annotated[str, Field(max_length=32)]
    unit_status: Literal["unknown", "verified", "converted"]
    api_series_id: PositiveId
    herb_id: PositiveId


class MiningCoverage(MiningIdentity):
    discovery_n: Count
    later_n: Count
    included: bool
    reason: Annotated[str, Field(max_length=512)]

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if self.included != (self.discovery_n >= 48):
            raise ValueError("Coverage selection disagrees with fixed discovery threshold")
        if self.reason != ("" if self.included else "insufficient_discovery_returns"):
            raise ValueError("Coverage exclusion reason is missing or inconsistent")
        return self


class MiningFeatures(MiningModel):
    n: Count
    mean_return_pct: float | None
    volatility_pct: Nonnegative | None
    large_change_fraction: Fraction | None

    @model_validator(mode="after")
    def validate_observations(self) -> Self:
        if any((getattr(self, field) is None) != (self.n == 0) for field in FEATURES):
            raise ValueError("Feature availability must agree with sample count")
        return self


class MiningMember(MiningIdentity):
    cluster: PositiveId | None
    later_cluster: PositiveId | None
    discovery: MiningFeatures
    later: MiningFeatures


class MiningCandidate(MiningModel):
    k: Annotated[int, Field(ge=2, le=5)]
    silhouette: Correlation | None
    min_size: Count
    status: Literal["valid", "invalid"]
    reason: Annotated[str, Field(max_length=512)]


class MiningProfile(MiningModel):
    cluster: PositiveId
    size: Annotated[int, Field(ge=2)]
    mean_return_pct: float
    volatility_pct: Nonnegative
    large_change_fraction: Fraction


class MiningClusters(MiningModel):
    status: Literal["ready", "insufficient"]
    selected_k: Annotated[int, Field(ge=2, le=5)] | None
    silhouette: Correlation | None
    stability_fraction: Fraction | None
    candidates: Annotated[list[MiningCandidate], Field(max_length=4)]
    profiles: Annotated[list[MiningProfile], Field(max_length=5)]
    members: Annotated[list[MiningMember], Field(max_length=200)]

    @model_validator(mode="after")
    def validate_groups(self) -> Self:
        if len({candidate.k for candidate in self.candidates}) != len(self.candidates):
            raise ValueError("Duplicate clustering candidates")
        if self.status == "insufficient":
            if self.selected_k is not None or self.silhouette is not None or self.stability_fraction is not None or self.profiles:
                raise ValueError("Insufficient clustering cannot contain a selected result")
            if any(member.cluster is not None or member.later_cluster is not None for member in self.members):
                raise ValueError("Insufficient clustering cannot assign members")
            return self
        if self.selected_k is None or self.silhouette is None:
            raise ValueError("Ready clustering requires a selected result")
        labels = set(range(1, self.selected_k + 1))
        if {profile.cluster for profile in self.profiles} != labels or len(self.profiles) != self.selected_k:
            raise ValueError("Cluster profiles do not cover selected groups")
        for member in self.members:
            if member.cluster not in labels or (member.later_cluster is not None and member.later_cluster not in labels):
                raise ValueError("Unknown member cluster")
        for profile in self.profiles:
            if sum(member.cluster == profile.cluster for member in self.members) != profile.size:
                raise ValueError("Cluster size disagrees with members")
        selected = [candidate for candidate in self.candidates if candidate.k == self.selected_k and candidate.status == "valid"]
        if len(selected) != 1 or selected[0].silhouette != self.silhouette or selected[0].min_size < 2:
            raise ValueError("Selected candidate is invalid")
        return self


class MiningRuleItem(MiningModel):
    series_id: Text
    herb: Text
    direction: Literal["up", "down"]


class MiningRuleMetrics(MiningModel):
    n: Count
    antecedent_n: Count
    consequent_n: Count
    joint_n: Count
    support: Fraction | None
    confidence: Fraction | None
    lift: Nonnegative | None

    @model_validator(mode="after")
    def validate_metrics(self) -> Self:
        if not 0 <= self.joint_n <= min(self.antecedent_n, self.consequent_n) <= max(self.antecedent_n, self.consequent_n) <= self.n:
            raise ValueError("Rule counts are inconsistent")
        expected_support = self.joint_n / self.n if self.n else None
        expected_confidence = self.joint_n / self.antecedent_n if self.antecedent_n else None
        expected_lift = expected_confidence / (self.consequent_n / self.n) if expected_confidence is not None and self.consequent_n and self.n else None
        for actual, expected in ((self.support, expected_support), (self.confidence, expected_confidence), (self.lift, expected_lift)):
            if (actual is None) != (expected is None) or (actual is not None and not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-10)):
                raise ValueError("Rule metrics disagree with counts")
        return self

    def meets_thresholds(self) -> bool:
        return self.support is not None and self.confidence is not None and self.lift is not None and self.support >= 0.1 and self.confidence >= 0.6 and self.lift >= 1.2


class MiningRule(MiningModel):
    antecedent: MiningRuleItem
    consequent: MiningRuleItem
    discovery: MiningRuleMetrics
    later: MiningRuleMetrics
    later_meets_thresholds: bool


class MiningCorrelation(MiningModel):
    left_series_id: Text
    right_series_id: Text
    discovery_r: Correlation | None
    later_r: Correlation | None
    discovery_n: Count
    later_n: Count


class MiningKmeansMethod(MiningModel):
    k_candidates: list[int]
    random_state: Literal[20261112]
    n_init: Literal[20]
    algorithm: Literal["lloyd"]
    min_cluster_size: Literal[2]


class MiningAssociationMethod(MiningModel):
    algorithm: Literal["FP-Growth"]
    min_support: Literal[0.1]
    min_confidence: Literal[0.6]
    min_lift: Literal[1.2]
    max_len: Literal[2]
    change_threshold_pct: Literal[5]
    threshold_atol_pct: Annotated[float, Field(ge=0, le=1e-9)]


class MiningMethod(MiningModel):
    returns: Literal["100 * (price_mean / previous_price_mean - 1)"]
    features: list[str]
    discovery_min_returns: Literal[48]
    later_min_common_months: Literal[12]
    kmeans: MiningKmeansMethod
    association: MiningAssociationMethod
    correlation: Literal["Pearson"]

    @model_validator(mode="after")
    def validate_fixed_method(self) -> Self:
        if self.features != FEATURES or self.kmeans.k_candidates != [2, 3, 4, 5]:
            raise ValueError("Unsupported mining method")
        return self


class MiningBundle(MiningModel):
    schema_version: Literal["price-mining-v1"]
    batch_id: Text
    as_of: IsoDate
    data_as_of: IsoDate
    discovery_period: MiningPeriod
    later_period: MiningPeriod
    method: MiningMethod
    coverage: Annotated[list[MiningCoverage], Field(min_length=1, max_length=200)]
    clusters: MiningClusters
    rules: Annotated[list[MiningRule], Field(max_length=10000)]
    correlations: Annotated[list[MiningCorrelation], Field(max_length=20000)]
    notices: Annotated[list[Annotated[str, Field(min_length=1, max_length=2000)]], Field(min_length=1, max_length=30)]

    @model_validator(mode="after")
    def validate_snapshot(self) -> Self:
        if self.data_as_of > self.as_of:
            raise ValueError("Observation cutoff is after the snapshot")
        if (self.discovery_period.start, self.discovery_period.end, self.later_period.start) != ("2020-01", "2024-12", "2025-01"):
            raise ValueError("Unsupported analysis periods")
        if self.later_period.end is not None and self.later_period.end >= self.as_of[:7]:
            raise ValueError("Later period contains an unfinished month")
        for key in ("series_id", "api_series_id", "herb_id"):
            if len({getattr(item, key) for item in self.coverage}) != len(self.coverage):
                raise ValueError("Duplicate coverage identity")
        included = {item.series_id: item for item in self.coverage if item.included}
        if len(self.clusters.members) != len(included) or {member.series_id for member in self.clusters.members} != set(included):
            raise ValueError("Clustering members must cover every included series")
        discovery_n, later_n = len(self.discovery_period.common_months), len(self.later_period.common_months)
        for member in self.clusters.members:
            original = included[member.series_id]
            if any(getattr(original, key) != getattr(member, key) for key in IDENTITY):
                raise ValueError("Member identity disagrees with coverage")
            if member.discovery.n != discovery_n or member.later.n != later_n or original.discovery_n < discovery_n or original.later_n < later_n:
                raise ValueError("Feature sample counts disagree with common months")
            if later_n < 12 and member.later_cluster is not None:
                raise ValueError("Insufficient later sample for a group assignment")
        if self.clusters.status == "ready":
            if later_n >= 12:
                if any(member.later_cluster is None for member in self.clusters.members):
                    raise ValueError("Missing later assignment")
                retained = sum(member.cluster == member.later_cluster for member in self.clusters.members) / len(self.clusters.members)
                if self.clusters.stability_fraction is None or not math.isclose(retained, self.clusters.stability_fraction, abs_tol=1e-10):
                    raise ValueError("Stability fraction disagrees with assignments")
            elif self.clusters.stability_fraction is not None:
                raise ValueError("Insufficient later sample for stability")
        seen_rules = set()
        for rule in self.rules:
            for item in (rule.antecedent, rule.consequent):
                if item.series_id not in included or item.herb != included[item.series_id].herb:
                    raise ValueError("Rule refers to an unknown identity")
            key = (rule.antecedent.series_id, rule.antecedent.direction, rule.consequent.series_id, rule.consequent.direction)
            if key in seen_rules or rule.antecedent.series_id == rule.consequent.series_id:
                raise ValueError("Duplicate or same-series rule")
            seen_rules.add(key)
            if rule.discovery.n != discovery_n or rule.later.n != later_n or not rule.discovery.meets_thresholds() or rule.later_meets_thresholds != rule.later.meets_thresholds():
                raise ValueError("Rule period or threshold mismatch")
        seen_pairs = set()
        for pair in self.correlations:
            key = tuple(sorted((pair.left_series_id, pair.right_series_id)))
            if pair.left_series_id not in included or pair.right_series_id not in included or len(set(key)) != 2 or key in seen_pairs:
                raise ValueError("Unknown or duplicate correlation identity")
            seen_pairs.add(key)
            if pair.discovery_n != discovery_n or pair.later_n != later_n:
                raise ValueError("Correlation sample counts disagree with common months")
        if len(seen_pairs) != len(included) * (len(included) - 1) // 2:
            raise ValueError("Incomplete pairwise correlations")
        return self


class MiningNotReady(MiningModel):
    status: Literal["preparing", "unavailable"]
    message: str


class MiningReady(MiningModel):
    status: Literal["ready"] = "ready"
    analysis: MiningBundle


def _matching_public_mapping(session: Session, bundle: MiningBundle) -> bool:
    rows = session.execute(
        select(
            PriceSeries.id.label("api_series_id"), PriceSeries.series_code.label("series_id"),
            Herb.id.label("herb_id"), DataSource.code.label("source"), Herb.name.label("herb"),
            Market.name.label("market"), Region.name.label("origin"),
            HerbSpecification.name.label("specification"), PriceSeries.source_unit.label("unit"), PriceSeries.unit_status,
        )
        .select_from(HerbDisplayConfig)
        .join(PriceSeries, PriceSeries.id == HerbDisplayConfig.primary_series_id)
        .join(Herb, Herb.id == HerbDisplayConfig.herb_id)
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(HerbSpecification, HerbSpecification.id == PriceSeries.specification_id)
        .where(HerbDisplayConfig.public_visible.is_(True), Herb.enabled.is_(True),
               PriceSeries.enabled.is_(True), DataSource.enabled.is_(True), Market.enabled.is_(True),
               PriceSeries.herb_id == Herb.id, HerbSpecification.herb_id == Herb.id)
    ).mappings().all()
    if len(rows) != len(bundle.coverage):
        return False
    live = {row["api_series_id"]: dict(row) for row in rows}
    for item in bundle.coverage:
        row = live.get(item.api_series_id)
        if row is None:
            return False
        row["unit"] = row["unit"] or ""
        if any(getattr(item, key) != row[key] for key in IDENTITY):
            return False
    return True


def _unique_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


@lru_cache(maxsize=1)
def _validated_bundle(content: bytes) -> MiningBundle:
    # Share only the read-only input. Callers must still check live visibility.
    return MiningBundle.model_validate(json.loads(content, object_pairs_hook=_unique_json_keys))


@router.get("", response_model=MiningReady | MiningNotReady)
def mining_snapshot(session: Session = Depends(get_db_session)) -> MiningReady | MiningNotReady:
    configured = os.environ.get("HERB_MINING_BUNDLE")
    if not configured:
        return MiningNotReady(status="preparing", message="关联分析结果正在准备中")
    try:
        path = Path(configured)
        if not path.is_file() or path.stat().st_size > MAX_BUNDLE_BYTES:
            raise ValueError("Missing or oversized bundle")
        with path.open("rb") as stream:
            content = stream.read(MAX_BUNDLE_BYTES + 1)
        if len(content) > MAX_BUNDLE_BYTES:
            raise ValueError("Oversized bundle")
        bundle = _validated_bundle(content)
        if not _matching_public_mapping(session, bundle):
            raise ValueError("Public mapping has changed")
    except (OSError, ValueError, RecursionError):
        return MiningNotReady(status="unavailable", message="关联分析结果暂时不可用，请稍后重试")
    return MiningReady(analysis=bundle)
