from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class ProductionArea:
    area_id: str
    province: str
    city: str
    county: str
    region_code: str
    latitude: float
    longitude: float
    coordinate_system: str
    coordinate_source_url: str
    coordinate_retrieved_at: date
    weight: float
    mapping_precision: str
    mapping_basis: str
    source_url: str


@dataclass(frozen=True)
class AreaMapping:
    herb: str
    origin: str
    status: str
    reason: str | None
    areas: tuple[ProductionArea, ...]


@dataclass(frozen=True)
class WeatherRecord:
    area_id: str
    weather_date: date
    temperature_mean_c: float | None
    temperature_max_c: float | None
    temperature_min_c: float | None
    precipitation_mm: float | None
    relative_humidity_pct: float | None
    wind_speed_m_s: float | None
    solar_radiation_kwh_m2_day: float | None


@dataclass(frozen=True)
class ProductionStatistic:
    record_id: str
    herb: str
    origin: str
    region_code: str
    feature_scope: str
    metric: str
    value: Decimal
    unit: str
    period_start: date
    period_end: date
    published_at: date
    known_from: date
    source_org: str
    source_title: str
    source_url: str


@dataclass(frozen=True)
class PolicyEvent:
    record_id: str
    herb: str
    origin: str
    region_code: str
    applicability: str
    policy_type: str
    published_at: date
    known_from: date
    effective_start: date
    effective_end: date | None
    subsidy_yuan_per_mu: Decimal | None
    budget_yuan: Decimal | None
    minimum_area_mu: Decimal | None
    insurance_support: bool | None
    evidence_level: str
    source_org: str
    source_title: str
    source_url: str


@dataclass(frozen=True)
class SupplySignal:
    record_id: str
    herb: str
    origin: str
    region_code: str
    signal_date: date
    known_from: date
    metric: str
    value: Decimal
    unit: str
    source_level: str
    source_org: str
    source_title: str
    source_url: str
