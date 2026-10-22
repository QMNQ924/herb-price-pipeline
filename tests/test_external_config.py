import csv
import copy
import importlib
import json
from dataclasses import FrozenInstanceError, fields
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from herb_price_pipeline.config import load_series


PRODUCTION_HEADERS = [
    "record_id",
    "herb",
    "origin",
    "region_code",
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
]
POLICY_HEADERS = [
    "record_id",
    "herb",
    "origin",
    "region_code",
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
]
SUPPLY_HEADERS = [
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
]

ROOT = Path(__file__).parents[1]
EXTERNAL_CONFIG_DIR = ROOT / "config" / "external"
SERIES_CONFIG_PATHS = [
    ROOT / "config" / "series.json",
    *(ROOT / "config" / "herbs").glob("*.json"),
]


def _external_config():
    return importlib.import_module("herb_price_pipeline.external.config")


def _external_models():
    return importlib.import_module("herb_price_pipeline.external.models")


def _write_json(tmp_path: Path, mappings: list[dict]) -> Path:
    path = tmp_path / "production_areas.json"
    path.write_text(json.dumps({"mappings": mappings}, ensure_ascii=False), encoding="utf-8")
    return path


def _write_raw_json(tmp_path: Path, document: str) -> Path:
    path = tmp_path / "production_areas.json"
    path.write_text(document, encoding="utf-8")
    return path


def _valid_area(area_id: str = "gansu-dingxi-minxian", weight: float = 1.0) -> dict:
    return {
        "area_id": area_id,
        "province": "甘肃省",
        "city": "定西市",
        "county": "岷县",
        "latitude": 34.438,
        "longitude": 104.039,
        "weight": weight,
        "mapping_precision": "county",
        "mapping_basis": "公开产区资料",
        "source_url": "https://example.org/areas/minxian",
    }


def _resolved_mapping() -> dict:
    return {
        "herb": "党参",
        "origin": "甘肃",
        "status": "resolved",
        "reason": None,
        "areas": [_valid_area()],
    }


def _unresolved_mapping() -> dict:
    return {
        "herb": "黄芪",
        "origin": "内蒙古",
        "status": "unresolved",
        "reason": "现有证据不足以定位到县级产区",
        "areas": [],
    }


def _write_csv(tmp_path: Path, name: str, headers: list[str], rows: list[dict[str, str]]) -> Path:
    path = tmp_path / name
    with path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _production_row(record_id: str = "prod-001") -> dict[str, str]:
    return {
        "record_id": record_id,
        "herb": "党参",
        "origin": "甘肃",
        "region_code": "621100",
        "metric": "planting_area",
        "value": "1234.50",
        "unit": "亩",
        "period_start": "2024-01-01",
        "period_end": "2024-12-31",
        "published_at": "2025-02-01",
        "known_from": "2025-02-03",
        "source_org": "示例农业农村局",
        "source_title": "2024 年生产统计",
        "source_url": "https://example.org/statistics/2024",
    }


def _policy_row(record_id: str = "policy-001") -> dict[str, str]:
    return {
        "record_id": record_id,
        "herb": "党参",
        "origin": "甘肃",
        "region_code": "621100",
        "policy_type": "subsidy",
        "published_at": "2025-01-10",
        "known_from": "2025-01-11",
        "effective_start": "2025-01-01",
        "effective_end": "",
        "subsidy_yuan_per_mu": "125.50",
        "budget_yuan": "",
        "minimum_area_mu": "10",
        "insurance_support": "true",
        "evidence_level": "official",
        "source_org": "示例政府",
        "source_title": "种植补贴政策",
        "source_url": "https://example.org/policy/001",
    }


def _supply_row(record_id: str = "supply-001") -> dict[str, str]:
    return {
        "record_id": record_id,
        "herb": "党参",
        "origin": "甘肃",
        "region_code": "621100",
        "signal_date": "2025-08-01",
        "known_from": "2025-08-02",
        "metric": "market_arrivals",
        "value": "88.25",
        "unit": "吨",
        "source_level": "official",
        "source_org": "示例市场",
        "source_title": "到货监测",
        "source_url": "https://example.org/supply/001",
    }


def test_repository_production_areas_cover_every_configured_herb_origin() -> None:
    config = _external_config()
    configured_keys = {
        (series.herb, series.origin)
        for path in SERIES_CONFIG_PATHS
        for series in load_series(path)
    }

    mappings = config.load_production_areas(EXTERNAL_CONFIG_DIR / "production_areas.json")

    assert set(mappings) == configured_keys
    for key in (("甘草", "较广"), ("白术", "安徽"), ("白术", "河北")):
        assert mappings[key].status == "unresolved"
        assert mappings[key].areas == ()


def test_repository_production_areas_preserve_declared_proxy_evidence() -> None:
    mappings = _external_config().load_production_areas(
        EXTERNAL_CONFIG_DIR / "production_areas.json"
    )
    expected_areas = {
        ("党参", "甘肃"): ("gansu-weiyuan", 35.13649, 104.21536),
        ("黄芪", "甘肃"): ("gansu-longxi", 35.00391, 104.63446),
        ("当归", "甘肃"): ("gansu-minxian", 34.43811, 104.03688),
        ("甘草", "甘肃"): ("gansu-jinta", 39.98304, 98.90210),
        ("甘草", "新疆"): ("xinjiang-habahe", 48.06046, 86.41920),
        ("茯苓", "安徽"): ("anhui-jinzhai", 31.68162, 115.87818),
        ("茯苓", "云南"): ("yunnan-shuangbai", 24.68882, 101.64205),
    }

    assert {
        key: (mapping.areas[0].area_id, mapping.areas[0].latitude, mapping.areas[0].longitude)
        for key, mapping in mappings.items()
        if mapping.status == "resolved"
    } == expected_areas
    for mapping in mappings.values():
        if mapping.status == "resolved":
            assert len(mapping.areas) == 1
            assert mapping.areas[0].weight == 1.0
            assert mapping.areas[0].mapping_precision == "county_proxy"
            assert "代表" in mapping.areas[0].mapping_basis
            assert "田块" in mapping.areas[0].mapping_basis


def test_repository_curated_external_evidence_loads_with_exact_values() -> None:
    config = _external_config()
    production = config.load_production_statistics(
        EXTERNAL_CONFIG_DIR / "production_statistics.csv"
    )
    policies = config.load_policy_events(EXTERNAL_CONFIG_DIR / "policy_events.csv")
    supply = config.load_supply_signals(EXTERNAL_CONFIG_DIR / "supply_signals.csv")

    assert len(production) == 4
    assert len(policies) == 7
    assert len(supply) == 6
    assert len({row.record_id for row in production}) == len(production)
    assert len({row.record_id for row in policies}) == len(policies)
    assert len({row.record_id for row in supply}) == len(supply)

    assert {(row.record_id, row.metric, row.value, row.unit) for row in production} == {
        ("prod-fuling-yunnan-2020-area", "planted_area", Decimal("64472"), "mu"),
        ("prod-fuling-yunnan-2020-output", "production", Decimal("35290.6"), "tonne"),
        ("prod-fuling-shuangbai-2024-area", "planted_area", Decimal("132000"), "mu"),
        ("prod-fuling-shuangbai-2024-output", "production", Decimal("28600"), "tonne"),
    }
    assert {
        (row.record_id, row.period_start, row.period_end, row.published_at, row.known_from)
        for row in production
    } == {
        (
            "prod-fuling-yunnan-2020-area",
            date(2020, 1, 1),
            date(2020, 12, 31),
            date(2023, 5, 18),
            date(2023, 5, 18),
        ),
        (
            "prod-fuling-yunnan-2020-output",
            date(2020, 1, 1),
            date(2020, 12, 31),
            date(2023, 5, 18),
            date(2023, 5, 18),
        ),
        (
            "prod-fuling-shuangbai-2024-area",
            date(2024, 1, 1),
            date(2024, 12, 31),
            date(2025, 5, 26),
            date(2025, 5, 26),
        ),
        (
            "prod-fuling-shuangbai-2024-output",
            date(2024, 1, 1),
            date(2024, 12, 31),
            date(2025, 5, 26),
            date(2025, 5, 26),
        ),
    }

    policy_by_id = {row.record_id: row for row in policies}
    insurance_ids = {
        "policy-insurance-danggui-2022",
        "policy-insurance-dangshen-2022",
        "policy-insurance-huangqi-2022",
    }
    subsidy_ids = {
        "policy-hezheng-danggui-2025",
        "policy-hezheng-dangshen-2025",
        "policy-hezheng-huangqi-2025",
    }
    assert set(policy_by_id) == insurance_ids | subsidy_ids | {"policy-fuling-yunnan-2025"}
    for record_id in insurance_ids:
        row = policy_by_id[record_id]
        assert row.insurance_support is True
        assert row.evidence_level == "eligibility_only"
        assert row.subsidy_yuan_per_mu is None
        assert row.budget_yuan is None
        assert row.minimum_area_mu is None
    for record_id in subsidy_ids:
        row = policy_by_id[record_id]
        assert row.subsidy_yuan_per_mu == Decimal("500")
        assert row.minimum_area_mu == Decimal("50")
        assert row.budget_yuan is None
        assert row.insurance_support is None
        assert row.effective_end == date(2025, 12, 31)
    yunnan_policy = policy_by_id["policy-fuling-yunnan-2025"]
    assert yunnan_policy.published_at == date(2025, 6, 10)
    assert yunnan_policy.known_from == date(2025, 6, 10)
    assert yunnan_policy.effective_start == date(2025, 6, 3)
    assert yunnan_policy.effective_end is None
    assert yunnan_policy.subsidy_yuan_per_mu is None
    assert yunnan_policy.budget_yuan is None
    assert yunnan_policy.minimum_area_mu is None
    assert yunnan_policy.insurance_support is None

    assert {
        (row.record_id, row.metric, row.value) for row in supply
    } == {
        ("supply-minxian-danggui-20260603-arrival", "arrival", Decimal("82")),
        ("supply-minxian-danggui-20260603-traded", "traded", Decimal("8.2")),
        ("supply-minxian-huangqi-20260603-arrival", "arrival", Decimal("98")),
        ("supply-minxian-huangqi-20260603-traded", "traded", Decimal("16.7")),
        ("supply-minxian-dangshen-20260603-arrival", "arrival", Decimal("32")),
        ("supply-minxian-dangshen-20260603-traded", "traded", Decimal("11.2")),
    }
    for row in supply:
        assert row.signal_date == date(2026, 6, 3)
        assert row.known_from == date(2026, 6, 4)
        assert row.unit == "tonne"
        assert row.source_level == "merchant_report"


def test_repository_source_register_declares_every_external_source_url() -> None:
    config = _external_config()
    mappings = config.load_production_areas(EXTERNAL_CONFIG_DIR / "production_areas.json")
    records = [
        *config.load_production_statistics(EXTERNAL_CONFIG_DIR / "production_statistics.csv"),
        *config.load_policy_events(EXTERNAL_CONFIG_DIR / "policy_events.csv"),
        *config.load_supply_signals(EXTERNAL_CONFIG_DIR / "supply_signals.csv"),
    ]
    source_urls = {row.source_url for row in records}
    source_urls.update(
        area.source_url for mapping in mappings.values() for area in mapping.areas
    )
    register = (ROOT / "docs" / "data" / "external-source-register.md").read_text(
        encoding="utf-8"
    )

    for source_url in source_urls:
        assert source_url in register


def test_pyproject_declares_supported_pandas_dependency() -> None:
    pyproject = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")

    assert '"pandas>=2.2,<3"' in pyproject


def test_external_models_are_frozen_dataclasses() -> None:
    models = _external_models()
    area = models.ProductionArea(
        area_id="gansu-dingxi-minxian",
        province="甘肃省",
        city="定西市",
        county="岷县",
        latitude=34.438,
        longitude=104.039,
        weight=1.0,
        mapping_precision="county",
        mapping_basis="公开产区资料",
        source_url="https://example.org/areas/minxian",
    )

    with pytest.raises(FrozenInstanceError):
        area.weight = 0.5

    expected_fields = {
        "ProductionArea": (
            "area_id",
            "province",
            "city",
            "county",
            "latitude",
            "longitude",
            "weight",
            "mapping_precision",
            "mapping_basis",
            "source_url",
        ),
        "AreaMapping": ("herb", "origin", "status", "reason", "areas"),
        "WeatherRecord": (
            "area_id",
            "weather_date",
            "temperature_mean_c",
            "temperature_max_c",
            "temperature_min_c",
            "precipitation_mm",
            "relative_humidity_pct",
            "wind_speed_m_s",
            "solar_radiation_kwh_m2_day",
        ),
        "ProductionStatistic": tuple(PRODUCTION_HEADERS),
        "PolicyEvent": tuple(POLICY_HEADERS),
        "SupplySignal": tuple(SUPPLY_HEADERS),
    }
    for class_name, field_names in expected_fields.items():
        model = getattr(models, class_name)
        assert model.__dataclass_params__.frozen is True
        assert tuple(field.name for field in fields(model)) == field_names


def test_load_production_areas_maps_resolved_and_unresolved_entries(tmp_path: Path) -> None:
    config = _external_config()

    loaded = config.load_production_areas(_write_json(tmp_path, [_resolved_mapping(), _unresolved_mapping()]))

    resolved = loaded[("党参", "甘肃")]
    assert resolved.status == "resolved"
    assert resolved.reason is None
    assert resolved.areas[0].area_id == "gansu-dingxi-minxian"
    assert isinstance(resolved.areas, tuple)
    unresolved = loaded[("黄芪", "内蒙古")]
    assert unresolved.status == "unresolved"
    assert unresolved.areas == ()
    assert unresolved.reason == "现有证据不足以定位到县级产区"


def test_load_production_areas_allows_unresolved_entry_to_omit_areas(tmp_path: Path) -> None:
    config = _external_config()
    mapping = _unresolved_mapping()
    del mapping["areas"]

    loaded = config.load_production_areas(_write_json(tmp_path, [mapping]))

    assert loaded[("黄芪", "内蒙古")].areas == ()


def test_load_production_areas_rejects_duplicate_herb_origin(tmp_path: Path) -> None:
    config = _external_config()

    with pytest.raises(config.ExternalConfigError, match="duplicate.*herb.*origin"):
        config.load_production_areas(_write_json(tmp_path, [_resolved_mapping(), _resolved_mapping()]))


def test_load_production_areas_rejects_duplicate_area_id_within_mapping(tmp_path: Path) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"] = [
        _valid_area("gansu-dingxi-minxian", 0.5),
        _valid_area("gansu-dingxi-minxian", 0.5),
    ]

    with pytest.raises(config.ExternalConfigError, match="duplicate.*area_id"):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


def test_load_production_areas_shares_identical_area_definition_across_mappings(
    tmp_path: Path,
) -> None:
    config = _external_config()
    first = _resolved_mapping()
    second = {
        "herb": "当归",
        "origin": "甘肃",
        "status": "resolved",
        "reason": None,
        "areas": [copy.deepcopy(first["areas"][0])],
    }

    loaded = config.load_production_areas(_write_json(tmp_path, [first, second]))

    assert loaded[("党参", "甘肃")].areas[0] is loaded[("当归", "甘肃")].areas[0]


def test_load_production_areas_rejects_conflicting_area_definition_across_mappings(
    tmp_path: Path,
) -> None:
    config = _external_config()
    first = _resolved_mapping()
    second = {
        "herb": "当归",
        "origin": "甘肃",
        "status": "resolved",
        "reason": None,
        "areas": [copy.deepcopy(first["areas"][0])],
    }
    second["areas"][0]["source_url"] = "https://example.org/areas/conflicting-source"

    with pytest.raises(config.ExternalConfigError, match="conflicting.*area_id"):
        config.load_production_areas(_write_json(tmp_path, [first, second]))


@pytest.mark.parametrize(
    ("update", "match"),
    [
        ({"status": "pending"}, "status"),
        ({"areas": []}, "resolved.*areas"),
        ({"status": "unresolved", "reason": "", "areas": []}, "unresolved.*reason"),
        ({"status": "unresolved", "reason": "unknown", "areas": [_valid_area()]}, "unresolved.*areas"),
    ],
)
def test_load_production_areas_rejects_invalid_mapping_state(
    tmp_path: Path, update: dict, match: str
) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping.update(update)

    with pytest.raises(config.ExternalConfigError, match=match):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


@pytest.mark.parametrize(
    ("field", "value"),
    [("latitude", -90.0001), ("latitude", 90.0001), ("longitude", -180.0001), ("longitude", 180.0001)],
)
def test_load_production_areas_rejects_out_of_range_coordinates(
    tmp_path: Path, field: str, value: float
) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0][field] = value

    with pytest.raises(config.ExternalConfigError, match=field):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


@pytest.mark.parametrize("field", ["latitude", "longitude", "weight"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, False])
def test_load_production_areas_rejects_non_finite_or_boolean_numbers(
    tmp_path: Path, field: str, value: float | bool
) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0][field] = value

    with pytest.raises(config.ExternalConfigError, match=field):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


@pytest.mark.parametrize("weight", [0, -0.1, 1.0001])
def test_load_production_areas_rejects_invalid_individual_weight(tmp_path: Path, weight: float) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0]["weight"] = weight

    with pytest.raises(config.ExternalConfigError, match="weight"):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


def test_load_production_areas_rejects_weights_that_do_not_sum_to_one(tmp_path: Path) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"] = [_valid_area("area-one", 0.6), _valid_area("area-two", 0.3)]

    with pytest.raises(config.ExternalConfigError, match="weights.*sum.*1"):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [("source_url", "http://example.org/evidence", "HTTPS"), ("source_url", "", "HTTPS"), ("area_id", "../escape", "area_id")],
)
def test_load_production_areas_rejects_unsafe_area_evidence(
    tmp_path: Path, field: str, value: str, match: str
) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0][field] = value

    with pytest.raises(config.ExternalConfigError, match=match):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


def test_load_production_areas_wraps_numeric_overflow(tmp_path: Path) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0]["latitude"] = 10**400

    with pytest.raises(config.ExternalConfigError, match="latitude"):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


def test_load_production_areas_wraps_malformed_https_url(tmp_path: Path) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0]["source_url"] = "https://[bad"

    with pytest.raises(config.ExternalConfigError, match="source_url.*HTTPS"):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


@pytest.mark.parametrize(
    "source_url",
    [
        "https://example.org:bad/path",
        "https://exa mple.org/path",
        "https://:443",
        "https://user:secret@example.org/path",
        "https://example.org/line\nbreak",
        " https://example.org/path",
    ],
)
def test_load_production_areas_rejects_invalid_https_url_details(
    tmp_path: Path, source_url: str
) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    mapping["areas"][0]["source_url"] = source_url

    with pytest.raises(config.ExternalConfigError, match="source_url.*HTTPS"):
        config.load_production_areas(_write_json(tmp_path, [mapping]))


def test_load_production_areas_accepts_https_url_with_normal_path_and_query(tmp_path: Path) -> None:
    config = _external_config()
    mapping = _resolved_mapping()
    source_url = (
        "https://example.org:8443/reports/2025/index.html"
        "?next=https%3A%2F%2Fother.example%2Freport&q=hello%20world#section-2"
    )
    mapping["areas"][0]["source_url"] = source_url

    loaded = config.load_production_areas(_write_json(tmp_path, [mapping]))

    assert loaded[("党参", "甘肃")].areas[0].source_url == source_url


def test_load_production_areas_rejects_duplicate_top_level_mappings_key(tmp_path: Path) -> None:
    config = _external_config()
    document = '{"mappings": [], "mappings": []}'

    with pytest.raises(config.ExternalConfigError, match="duplicate JSON key.*mappings"):
        config.load_production_areas(_write_raw_json(tmp_path, document))


@pytest.mark.parametrize(
    ("duplicate_key", "duplicate_fragment"),
    [
        ("status", '"status": "resolved", "status": "resolved"'),
        ("latitude", '"latitude": 34.438, "latitude": 34.438'),
        (
            "source_url",
            '"source_url": "https://example.org/areas/minxian", '
            '"source_url": "https://example.org/areas/minxian"',
        ),
    ],
)
def test_load_production_areas_rejects_duplicate_nested_json_key(
    tmp_path: Path, duplicate_key: str, duplicate_fragment: str
) -> None:
    config = _external_config()
    area_fields = [
        '"area_id": "gansu-dingxi-minxian"',
        '"province": "甘肃省"',
        '"city": "定西市"',
        '"county": "岷县"',
        '"longitude": 104.039',
        '"weight": 1.0',
        '"mapping_precision": "county"',
        '"mapping_basis": "公开产区资料"',
    ]
    area_fields.append(
        duplicate_fragment if duplicate_key == "latitude" else '"latitude": 34.438'
    )
    area_fields.append(
        duplicate_fragment
        if duplicate_key == "source_url"
        else '"source_url": "https://example.org/areas/minxian"'
    )
    area = "{" + ", ".join(area_fields) + "}"
    mapping_fields = (
        '"herb": "党参", "origin": "甘肃", "reason": null, '
        f'"areas": [{area}]'
    )
    if duplicate_key == "status":
        mapping_fields = f'{duplicate_fragment}, {mapping_fields}'
    else:
        mapping_fields = f'"status": "resolved", {mapping_fields}'
    document = f'{{"mappings": [{{{mapping_fields}}}]}}'

    with pytest.raises(config.ExternalConfigError, match=f"duplicate JSON key.*{duplicate_key}"):
        config.load_production_areas(_write_raw_json(tmp_path, document))


def test_load_production_statistics_parses_dates_and_decimal(tmp_path: Path) -> None:
    config = _external_config()
    records = config.load_production_statistics(
        _write_csv(tmp_path, "production_statistics.csv", PRODUCTION_HEADERS, [_production_row()])
    )

    assert records[0].value == Decimal("1234.50")
    assert records[0].period_start == date(2024, 1, 1)
    assert records[0].period_end == date(2024, 12, 31)
    assert records[0].published_at == date(2025, 2, 1)
    assert records[0].known_from == date(2025, 2, 3)


def test_load_policy_events_parses_optional_fields_and_boolean(tmp_path: Path) -> None:
    config = _external_config()
    records = config.load_policy_events(_write_csv(tmp_path, "policy_events.csv", POLICY_HEADERS, [_policy_row()]))

    assert records[0].effective_start == date(2025, 1, 1)
    assert records[0].effective_end is None
    assert records[0].subsidy_yuan_per_mu == Decimal("125.50")
    assert records[0].budget_yuan is None
    assert records[0].minimum_area_mu == Decimal("10")
    assert records[0].insurance_support is True


@pytest.mark.parametrize(
    ("loader_name", "filename", "headers", "row", "start_field", "end_field"),
    [
        (
            "load_production_statistics",
            "production_statistics.csv",
            PRODUCTION_HEADERS,
            _production_row(),
            "period_start",
            "period_end",
        ),
        (
            "load_policy_events",
            "policy_events.csv",
            POLICY_HEADERS,
            _policy_row(),
            "effective_start",
            "effective_end",
        ),
    ],
)
def test_curated_loaders_allow_equal_period_boundaries(
    tmp_path: Path,
    loader_name: str,
    filename: str,
    headers: list[str],
    row: dict[str, str],
    start_field: str,
    end_field: str,
) -> None:
    config = _external_config()
    row[start_field] = "2025-01-01"
    row[end_field] = "2025-01-01"

    records = getattr(config, loader_name)(_write_csv(tmp_path, filename, headers, [row]))

    assert getattr(records[0], start_field) == getattr(records[0], end_field)


@pytest.mark.parametrize(
    ("loader_name", "filename", "headers", "row", "start_field", "end_field"),
    [
        (
            "load_production_statistics",
            "production_statistics.csv",
            PRODUCTION_HEADERS,
            _production_row(),
            "period_start",
            "period_end",
        ),
        (
            "load_policy_events",
            "policy_events.csv",
            POLICY_HEADERS,
            _policy_row(),
            "effective_start",
            "effective_end",
        ),
    ],
)
def test_curated_loaders_reject_reversed_period_boundaries(
    tmp_path: Path,
    loader_name: str,
    filename: str,
    headers: list[str],
    row: dict[str, str],
    start_field: str,
    end_field: str,
) -> None:
    config = _external_config()
    row[start_field] = "2025-01-02"
    row[end_field] = "2025-01-01"

    with pytest.raises(config.ExternalConfigError, match=f"{start_field}.*{end_field}"):
        getattr(config, loader_name)(_write_csv(tmp_path, filename, headers, [row]))


def test_load_supply_signals_parses_dates_and_decimal(tmp_path: Path) -> None:
    config = _external_config()
    records = config.load_supply_signals(
        _write_csv(tmp_path, "supply_signals.csv", SUPPLY_HEADERS, [_supply_row()])
    )

    assert records[0].signal_date == date(2025, 8, 1)
    assert records[0].known_from == date(2025, 8, 2)
    assert records[0].value == Decimal("88.25")


@pytest.mark.parametrize(
    ("loader_name", "filename", "headers", "row_factory"),
    [
        (
            "load_production_statistics",
            "production_statistics.csv",
            PRODUCTION_HEADERS,
            _production_row,
        ),
        ("load_policy_events", "policy_events.csv", POLICY_HEADERS, _policy_row),
        ("load_supply_signals", "supply_signals.csv", SUPPLY_HEADERS, _supply_row),
    ],
)
def test_curated_loaders_require_exact_header_order(
    tmp_path: Path, loader_name: str, filename: str, headers: list[str], row_factory
) -> None:
    config = _external_config()
    reordered = [headers[1], headers[0], *headers[2:]]

    with pytest.raises(config.ExternalConfigError, match="header"):
        getattr(config, loader_name)(_write_csv(tmp_path, filename, reordered, [row_factory()]))


@pytest.mark.parametrize(
    ("loader_name", "filename", "headers", "row_factory"),
    [
        ("load_production_statistics", "production_statistics.csv", PRODUCTION_HEADERS, _production_row),
        ("load_policy_events", "policy_events.csv", POLICY_HEADERS, _policy_row),
        ("load_supply_signals", "supply_signals.csv", SUPPLY_HEADERS, _supply_row),
    ],
)
def test_curated_loaders_reject_duplicate_record_id(
    tmp_path: Path, loader_name: str, filename: str, headers: list[str], row_factory
) -> None:
    config = _external_config()
    rows = [row_factory("duplicate-id"), row_factory("duplicate-id")]

    with pytest.raises(config.ExternalConfigError, match="duplicate.*record_id"):
        getattr(config, loader_name)(_write_csv(tmp_path, filename, headers, rows))


@pytest.mark.parametrize(
    ("loader_name", "filename", "headers", "row"),
    [
        ("load_production_statistics", "production_statistics.csv", PRODUCTION_HEADERS, _production_row()),
        ("load_policy_events", "policy_events.csv", POLICY_HEADERS, _policy_row()),
        ("load_supply_signals", "supply_signals.csv", SUPPLY_HEADERS, _supply_row()),
    ],
)
def test_curated_loaders_require_https_evidence(
    tmp_path: Path, loader_name: str, filename: str, headers: list[str], row: dict[str, str]
) -> None:
    config = _external_config()
    row["source_url"] = ""

    with pytest.raises(config.ExternalConfigError, match="source_url.*HTTPS"):
        getattr(config, loader_name)(_write_csv(tmp_path, filename, headers, [row]))


@pytest.mark.parametrize(
    ("loader_name", "filename", "headers", "row"),
    [
        ("load_production_statistics", "production_statistics.csv", PRODUCTION_HEADERS, _production_row()),
        ("load_policy_events", "policy_events.csv", POLICY_HEADERS, _policy_row()),
    ],
)
def test_curated_loaders_reject_known_from_before_published_at(
    tmp_path: Path, loader_name: str, filename: str, headers: list[str], row: dict[str, str]
) -> None:
    config = _external_config()
    row["known_from"] = "2025-01-01"
    row["published_at"] = "2025-01-02"

    with pytest.raises(config.ExternalConfigError, match="known_from.*published_at"):
        getattr(config, loader_name)(_write_csv(tmp_path, filename, headers, [row]))


def test_load_policy_events_rejects_noncanonical_boolean(tmp_path: Path) -> None:
    config = _external_config()
    row = _policy_row()
    row["insurance_support"] = "yes"

    with pytest.raises(config.ExternalConfigError, match="insurance_support.*true.*false"):
        config.load_policy_events(_write_csv(tmp_path, "policy_events.csv", POLICY_HEADERS, [row]))


def test_curated_loaders_wrap_invalid_dates_and_decimals(tmp_path: Path) -> None:
    config = _external_config()
    invalid_date = _production_row("bad-date")
    invalid_date["period_start"] = "2024/01/01"
    invalid_decimal = _production_row("bad-decimal")
    invalid_decimal["value"] = "unknown"

    with pytest.raises(config.ExternalConfigError, match="period_start"):
        config.load_production_statistics(
            _write_csv(tmp_path, "bad_date.csv", PRODUCTION_HEADERS, [invalid_date])
        )
    with pytest.raises(config.ExternalConfigError, match="value"):
        config.load_production_statistics(
            _write_csv(tmp_path, "bad_decimal.csv", PRODUCTION_HEADERS, [invalid_decimal])
        )


def test_curated_loaders_reject_malformed_csv_quoting(tmp_path: Path) -> None:
    config = _external_config()
    row = _production_row()
    row["source_url"] = '"https://example.org/evidence'
    path = tmp_path / "malformed.csv"
    path.write_text(
        ",".join(PRODUCTION_HEADERS) + "\n" + ",".join(row[key] for key in PRODUCTION_HEADERS),
        encoding="utf-8",
    )

    with pytest.raises(config.ExternalConfigError, match="CSV"):
        config.load_production_statistics(path)
