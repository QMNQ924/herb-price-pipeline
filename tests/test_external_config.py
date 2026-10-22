import csv
import copy
import importlib
import json
import re
from dataclasses import FrozenInstanceError, asdict, fields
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
]
POLICY_HEADERS = [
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
        "region_code": "CN-GS-DX-MX",
        "latitude": 34.438,
        "longitude": 104.039,
        "coordinate_system": "WGS84",
        "coordinate_source_url": (
            "https://www.openstreetmap.org/?mlat=34.438&mlon=104.039"
            "#map=10/34.438/104.039"
        ),
        "coordinate_retrieved_at": "2026-10-16",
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
        "feature_scope": "origin_level",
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
        "applicability": "origin_level",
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


def _assert_record_contract(actual, expected: dict) -> None:
    assert asdict(actual) == expected


def _parse_source_register(document: str) -> dict[str, dict[str, str]]:
    blocks: dict[str, dict[str, str]] = {}
    for section in re.split(r"(?m)^###\s+", document)[1:]:
        heading, _, body = section.partition("\n")
        parsed = {"heading": " ".join(heading.split())}
        for line in body.splitlines():
            match = re.match(r"^\s*-\s*([^：]+)：\s*(.*?)\s*$", line)
            if match:
                parsed[match.group(1).strip()] = " ".join(match.group(2).split())
        source_url = parsed.get("URL")
        if source_url is not None:
            assert source_url not in blocks
            blocks[source_url] = parsed
    return blocks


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
        ("党参", "甘肃"): {
            "area_id": "gansu-weiyuan",
            "province": "甘肃省",
            "city": "定西市",
            "county": "渭源县",
            "region_code": "CN-GS-DX-WY",
            "latitude": 35.13649,
            "longitude": 104.21536,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=35.13649&mlon=104.21536#map=10/35.13649/104.21536",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html",
        },
        ("黄芪", "甘肃"): {
            "area_id": "gansu-longxi",
            "province": "甘肃省",
            "city": "定西市",
            "county": "陇西县",
            "region_code": "CN-GS-DX-LX",
            "latitude": 35.00391,
            "longitude": 104.63446,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=35.00391&mlon=104.63446#map=10/35.00391/104.63446",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html",
        },
        ("当归", "甘肃"): {
            "area_id": "gansu-minxian",
            "province": "甘肃省",
            "city": "定西市",
            "county": "岷县",
            "region_code": "CN-GS-DX-MX",
            "latitude": 34.43811,
            "longitude": 104.03688,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=34.43811&mlon=104.03688#map=10/34.43811/104.03688",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html",
        },
        ("甘草", "甘肃"): {
            "area_id": "gansu-jinta",
            "province": "甘肃省",
            "city": "酒泉市",
            "county": "金塔县",
            "region_code": "CN-GS-JQ-JT",
            "latitude": 39.98304,
            "longitude": 98.90210,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=39.98304&mlon=98.90210#map=10/39.98304/98.90210",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html",
        },
        ("甘草", "新疆"): {
            "area_id": "xinjiang-habahe",
            "province": "新疆维吾尔自治区",
            "city": "阿勒泰地区",
            "county": "哈巴河县",
            "region_code": "CN-XJ-ALT-HBH",
            "latitude": 48.06046,
            "longitude": 86.41920,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=48.06046&mlon=86.41920#map=10/48.06046/86.41920",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://wjw.xinjiang.gov.cn/hfpc/zhgl8/202208/3dbfc887a0ca48abad4136e107474c14.shtml",
        },
        ("茯苓", "安徽"): {
            "area_id": "anhui-jinzhai",
            "province": "安徽省",
            "city": "六安市",
            "county": "金寨县",
            "region_code": "CN-AH-LA-JZ",
            "latitude": 31.68162,
            "longitude": 115.87818,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=31.68162&mlon=115.87818#map=10/31.68162/115.87818",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://jhs.moa.gov.cn/cyfp/202404/t20240428_6454506.htm",
        },
        ("茯苓", "云南"): {
            "area_id": "yunnan-shuangbai",
            "province": "云南省",
            "city": "楚雄彝族自治州",
            "county": "双柏县",
            "region_code": "CN-YN-CX-SB",
            "latitude": 24.68882,
            "longitude": 101.64205,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=24.68882&mlon=101.64205#map=10/24.68882/101.64205",
            "coordinate_retrieved_at": date(2026, 10, 16),
            "weight": 1.0,
            "mapping_precision": "county_proxy",
            "source_url": "https://www.cxshb.gov.cn/info/1041/48292.htm",
        },
    }

    resolved = {key: mapping for key, mapping in mappings.items() if mapping.status == "resolved"}
    assert set(resolved) == set(expected_areas)
    for key, expected in expected_areas.items():
        assert len(resolved[key].areas) == 1
        actual = asdict(resolved[key].areas[0])
        mapping_basis = actual.pop("mapping_basis")
        assert actual == expected
        assert mapping_basis.strip()
        assert "proxy" in mapping_basis or "代表点" in mapping_basis


def test_repository_curated_external_evidence_loads_with_exact_values() -> None:
    config = _external_config()
    production = config.load_production_statistics(
        EXTERNAL_CONFIG_DIR / "production_statistics.csv"
    )
    policies = config.load_policy_events(EXTERNAL_CONFIG_DIR / "policy_events.csv")
    supply = config.load_supply_signals(EXTERNAL_CONFIG_DIR / "supply_signals.csv")
    yunnan_report_url = (
        "https://nync.yn.gov.cn/uploadfile/s38/2023/0518/20230518045813145.pdf"
    )
    shuangbai_url = "https://www.cxshb.gov.cn/info/1041/48292.htm"
    expected_production = {
        "prod-fuling-yunnan-2020-area": {
            "record_id": "prod-fuling-yunnan-2020-area",
            "herb": "茯苓",
            "origin": "云南",
            "region_code": "CN-YN",
            "feature_scope": "origin_level",
            "metric": "planted_area",
            "value": Decimal("64472"),
            "unit": "mu",
            "period_start": date(2020, 1, 1),
            "period_end": date(2020, 12, 31),
            "published_at": date(2023, 5, 18),
            "known_from": date(2023, 5, 18),
            "source_org": "云南省农业农村厅",
            "source_title": "2020年度云南省中药材产业发展报告",
            "source_url": yunnan_report_url,
        },
        "prod-fuling-yunnan-2020-output": {
            "record_id": "prod-fuling-yunnan-2020-output",
            "herb": "茯苓",
            "origin": "云南",
            "region_code": "CN-YN",
            "feature_scope": "origin_level",
            "metric": "production",
            "value": Decimal("35290.6"),
            "unit": "tonne",
            "period_start": date(2020, 1, 1),
            "period_end": date(2020, 12, 31),
            "published_at": date(2023, 5, 18),
            "known_from": date(2023, 5, 18),
            "source_org": "云南省农业农村厅",
            "source_title": "2020年度云南省中药材产业发展报告",
            "source_url": yunnan_report_url,
        },
        "prod-fuling-shuangbai-2024-area": {
            "record_id": "prod-fuling-shuangbai-2024-area",
            "herb": "茯苓",
            "origin": "云南",
            "region_code": "CN-YN-CX-SB",
            "feature_scope": "representative_county_context",
            "metric": "planted_area",
            "value": Decimal("132000"),
            "unit": "mu",
            "period_start": date(2024, 1, 1),
            "period_end": date(2024, 12, 31),
            "published_at": date(2025, 5, 26),
            "known_from": date(2025, 5, 26),
            "source_org": "双柏县人民政府",
            "source_title": "发放茯苓优质菌种 科技助农加快乡村振兴",
            "source_url": shuangbai_url,
        },
        "prod-fuling-shuangbai-2024-output": {
            "record_id": "prod-fuling-shuangbai-2024-output",
            "herb": "茯苓",
            "origin": "云南",
            "region_code": "CN-YN-CX-SB",
            "feature_scope": "representative_county_context",
            "metric": "fresh_production_sales",
            "value": Decimal("28600"),
            "unit": "tonne",
            "period_start": date(2024, 1, 1),
            "period_end": date(2024, 12, 31),
            "published_at": date(2025, 5, 26),
            "known_from": date(2025, 5, 26),
            "source_org": "双柏县人民政府",
            "source_title": "发放茯苓优质菌种 科技助农加快乡村振兴",
            "source_url": shuangbai_url,
        },
    }

    insurance_url = (
        "https://jrs.mof.gov.cn/jytafwgk_8316/2022jytafwgk/"
        "zxwytafwgk/202206/t20220628_3822385.htm"
    )
    insurance_title = (
        "财政部关于政协第十三届全国委员会第五次会议第01305号"
        "（财税金融类085号）提案答复的函"
    )
    expected_policies = {}
    for slug, herb in (("danggui", "当归"), ("dangshen", "党参"), ("huangqi", "黄芪")):
        record_id = f"policy-insurance-{slug}-2022"
        expected_policies[record_id] = {
            "record_id": record_id,
            "herb": herb,
            "origin": "甘肃",
            "region_code": "CN",
            "applicability": "origin_level",
            "policy_type": "insurance_eligibility",
            "published_at": date(2022, 6, 28),
            "known_from": date(2022, 6, 28),
            "effective_start": date(2022, 6, 28),
            "effective_end": None,
            "subsidy_yuan_per_mu": None,
            "budget_yuan": None,
            "minimum_area_mu": None,
            "insurance_support": True,
            "evidence_level": "eligibility_only",
            "source_org": "财政部",
            "source_title": insurance_title,
            "source_url": insurance_url,
        }
    hezheng_url = (
        "https://www.hezheng.gov.cn/hzx/zfxxgk/fdzdgknr/zdmsxx/snbt/art/2025/"
        "art_22dd26daf3d14562a88739701e649c27.html"
    )
    for slug, herb in (("danggui", "当归"), ("dangshen", "党参"), ("huangqi", "黄芪")):
        record_id = f"policy-hezheng-{slug}-2025"
        expected_policies[record_id] = {
            "record_id": record_id,
            "herb": herb,
            "origin": "甘肃",
            "region_code": "CN-GS-LX-HZ",
            "applicability": "context_only",
            "policy_type": "planting_subsidy",
            "published_at": date(2025, 4, 1),
            "known_from": date(2025, 4, 1),
            "effective_start": date(2025, 4, 1),
            "effective_end": date(2025, 12, 31),
            "subsidy_yuan_per_mu": Decimal("500"),
            "budget_yuan": None,
            "minimum_area_mu": Decimal("50"),
            "insurance_support": None,
            "evidence_level": "explicit_amount",
            "source_org": "和政县人民政府办公室",
            "source_title": "和政县2025年农业产业奖补方案",
            "source_url": hezheng_url,
        }
    expected_policies["policy-fuling-yunnan-2025"] = {
        "record_id": "policy-fuling-yunnan-2025",
        "herb": "茯苓",
        "origin": "云南",
        "region_code": "CN-YN",
        "applicability": "origin_level",
        "policy_type": "industry_support",
        "published_at": date(2025, 6, 10),
        "known_from": date(2025, 6, 10),
        "effective_start": date(2025, 6, 3),
        "effective_end": None,
        "subsidy_yuan_per_mu": None,
        "budget_yuan": None,
        "minimum_area_mu": None,
        "insurance_support": None,
        "evidence_level": "direction_only",
        "source_org": "云南省林业和草原局",
        "source_title": "关于云南省十四届人大三次会议第842号建议的答复",
        "source_url": "https://lcj.yn.gov.cn/html/2025/jianyitianbanli_0610/74766.html",
    }

    supply_url = "https://m.zyctd.com/zixun/201/1111466.html"
    supply_title = "2026年6月3日岷县当归城黄芪、当归、党参产销报价统计表"
    expected_supply = {}
    supply_values = (
        ("danggui", "当归", "arrival", "82"),
        ("danggui", "当归", "traded", "8.2"),
        ("huangqi", "黄芪", "arrival", "98"),
        ("huangqi", "黄芪", "traded", "16.7"),
        ("dangshen", "党参", "arrival", "32"),
        ("dangshen", "党参", "traded", "11.2"),
    )
    for slug, herb, metric, value in supply_values:
        record_id = f"supply-minxian-{slug}-20260603-{metric}"
        expected_supply[record_id] = {
            "record_id": record_id,
            "herb": herb,
            "origin": "甘肃",
            "region_code": "CN-GS-DX-MX",
            "signal_date": date(2026, 6, 3),
            "known_from": date(2026, 6, 4),
            "metric": metric,
            "value": Decimal(value),
            "unit": "tonne",
            "source_level": "merchant_report",
            "source_org": "中药材天地网",
            "source_title": supply_title,
            "source_url": supply_url,
        }

    actual_groups = (
        ({row.record_id: row for row in production}, expected_production),
        ({row.record_id: row for row in policies}, expected_policies),
        ({row.record_id: row for row in supply}, expected_supply),
    )
    for actual_by_id, expected_by_id in actual_groups:
        assert set(actual_by_id) == set(expected_by_id)
        for record_id, expected in expected_by_id.items():
            _assert_record_contract(actual_by_id[record_id], expected)


def test_repository_source_register_declares_every_external_source_url() -> None:
    config = _external_config()
    mappings = config.load_production_areas(EXTERNAL_CONFIG_DIR / "production_areas.json")
    records = [
        *config.load_production_statistics(EXTERNAL_CONFIG_DIR / "production_statistics.csv"),
        *config.load_policy_events(EXTERNAL_CONFIG_DIR / "policy_events.csv"),
        *config.load_supply_signals(EXTERNAL_CONFIG_DIR / "supply_signals.csv"),
    ]
    register = (ROOT / "docs" / "data" / "external-source-register.md").read_text(
        encoding="utf-8"
    )
    expected_sources = {
        "https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html": {
            "标题": "加强中药材种植加工质量管理保障地方特色经济稳定可持续发展",
            "发布者": "中国农工民主党甘肃省委员会",
            "URL": "https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html",
            "页面公开日": "2013-02-21",
            "提取字段": "党参优势产区渭源县、黄芪优势产区陇西县、当归优势产区岷县、甘草种植产区金塔县",
            "可靠性": "Tier 2（省级民主党派机关网站的调研材料）",
            "适用区域": "甘肃省",
        },
        "https://wjw.xinjiang.gov.cn/hfpc/zhgl8/202208/3dbfc887a0ca48abad4136e107474c14.shtml": {
            "标题": "中草药从“一株苗”长成“一条链”",
            "发布者": "新疆维吾尔自治区卫生健康委员会（转载《新疆日报》）",
            "URL": "https://wjw.xinjiang.gov.cn/hfpc/zhgl8/202208/3dbfc887a0ca48abad4136e107474c14.shtml",
            "页面公开日": "2022-08-23",
            "提取字段": "哈巴河县甘草育苗基地、甘草产业链信息",
            "可靠性": "Tier 2（自治区政府部门网站转载报道）",
            "适用区域": "新疆维吾尔自治区阿勒泰地区",
        },
        "https://jhs.moa.gov.cn/cyfp/202404/t20240428_6454506.htm": {
            "标题": "一株草，为全域乡村振兴“开良方”——安徽省金寨县打造“西山药库”中药大健康产业",
            "发布者": "农业农村部发展规划司",
            "URL": "https://jhs.moa.gov.cn/cyfp/202404/t20240428_6454506.htm",
            "页面公开日": "2024-04-28",
            "提取字段": "金寨县茯苓主产区身份、茯苓产业与品种信息",
            "可靠性": "Tier 2（中央政府部门网站产业报道）",
            "适用区域": "安徽省六安市金寨县",
        },
        "https://www.cxshb.gov.cn/info/1041/48292.htm": {
            "标题": "发放茯苓优质菌种 科技助农加快乡村振兴",
            "发布者": "双柏县人民政府",
            "URL": "https://www.cxshb.gov.cn/info/1041/48292.htm",
            "页面公开日": "2025-05-26",
            "提取字段": "2024 年双柏县云茯苓种植面积 13.2 万亩、产销量（鲜品）2.86 万吨，以及双柏县主产区身份",
            "可靠性": "Tier 2（县级政府网站产业报道）",
            "适用区域": "云南省楚雄彝族自治州双柏县",
        },
        "https://nync.yn.gov.cn/uploadfile/s38/2023/0518/20230518045813145.pdf": {
            "标题": "2020年度云南省中药材产业发展报告",
            "发布者": "云南省农业农村厅",
            "URL": "https://nync.yn.gov.cn/uploadfile/s38/2023/0518/20230518045813145.pdf",
            "页面公开日": "2023-05-18",
            "提取字段": "云南省 2020 年茯苓种植面积 64,472 亩、产量 35,290.6 吨",
            "可靠性": "Tier 1（省级农业主管部门报告）",
            "适用区域": "云南省",
        },
        "https://jrs.mof.gov.cn/jytafwgk_8316/2022jytafwgk/zxwytafwgk/202206/t20220628_3822385.htm": {
            "标题": "财政部关于政协第十三届全国委员会第五次会议第01305号（财税金融类085号）提案答复的函",
            "发布者": "财政部",
            "URL": "https://jrs.mof.gov.cn/jytafwgk_8316/2022jytafwgk/zxwytafwgk/202206/t20220628_3822385.htm",
            "页面公开日": "2022-06-28",
            "提取字段": "当归、党参、黄芪的保险支持资格；未提取补贴金额、预算或最低面积",
            "可靠性": "Tier 1（中央政府部门正式答复）",
            "适用区域": "全国",
        },
        "https://www.hezheng.gov.cn/hzx/zfxxgk/fdzdgknr/zdmsxx/snbt/art/2025/art_22dd26daf3d14562a88739701e649c27.html": {
            "标题": "和政县2025年农业产业奖补方案",
            "发布者": "和政县人民政府办公室",
            "URL": "https://www.hezheng.gov.cn/hzx/zfxxgk/fdzdgknr/zdmsxx/snbt/art/2025/art_22dd26daf3d14562a88739701e649c27.html",
            "页面公开日": "2025-04-01",
            "提取字段": "当归、党参、黄芪集中连片新种植 50 亩以上时每亩奖补 500 元；未提取预算或保险支持",
            "可靠性": "Tier 1（县级政府正式奖补方案）",
            "适用区域": "甘肃省临夏回族自治州和政县",
        },
        "https://lcj.yn.gov.cn/html/2025/jianyitianbanli_0610/74766.html": {
            "标题": "关于云南省十四届人大三次会议第842号建议的答复",
            "发布者": "云南省林业和草原局",
            "URL": "https://lcj.yn.gov.cn/html/2025/jianyitianbanli_0610/74766.html",
            "页面公开日": "2025-06-10",
            "提取字段": "云茯苓产业支持方向；未提取补贴金额、预算、最低面积或保险支持",
            "可靠性": "Tier 1（省级政府部门正式答复）",
            "适用区域": "云南省，重点涉及双柏县云茯苓产业",
        },
        "https://m.zyctd.com/zixun/201/1111466.html": {
            "标题": "2026年6月3日岷县当归城黄芪、当归、党参产销报价统计表",
            "发布者": "中药材天地网（来源标注为产地商家）",
            "URL": "https://m.zyctd.com/zixun/201/1111466.html",
            "页面公开日": "2026-06-04",
            "提取字段": "2026-06-03 当归到货 82 吨、成交 8.2 吨；黄芪到货 98 吨、成交 16.7 吨；党参到货 32 吨、成交 11.2 吨",
            "可靠性": "Tier 3（商户报告，低于政府统计和正式文件）",
            "适用区域": "甘肃省定西市岷县当归城市场，仅代表该市场当日信号",
        },
    }
    registered_sources = _parse_source_register(register)
    source_urls = {row.source_url for row in records}
    source_urls.update(
        area.source_url for mapping in mappings.values() for area in mapping.areas
    )
    coordinate_source_urls = {
        area.coordinate_source_url
        for mapping in mappings.values()
        for area in mapping.areas
    }

    assert set(registered_sources) == source_urls == set(expected_sources)
    for source_url, expected in expected_sources.items():
        block = registered_sources[source_url]
        assert {field: block[field] for field in expected} == expected
    for coordinate_source_url in coordinate_source_urls:
        assert coordinate_source_url in register
    for required_rule in (
        "ProductionStatistic.feature_scope",
        "representative_county_context",
        "不可覆盖省级",
        "PolicyEvent.applicability",
        "context_only",
        "不得进入补贴金额聚合",
        "OSM 为开放地理参考而非政府权威",
        "NASA POWER",
        "2026-10-16",
        "非田块",
    ):
        assert required_rule in register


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
        region_code="CN-GS-DX-MX",
        latitude=34.438,
        longitude=104.039,
        coordinate_system="WGS84",
        coordinate_source_url=(
            "https://www.openstreetmap.org/?mlat=34.438&mlon=104.039"
            "#map=10/34.438/104.039"
        ),
        coordinate_retrieved_at=date(2026, 10, 16),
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
            "region_code",
            "latitude",
            "longitude",
            "coordinate_system",
            "coordinate_source_url",
            "coordinate_retrieved_at",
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


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("region_code", "", "region_code"),
        ("coordinate_system", "GCJ02", "coordinate_system.*WGS84"),
        ("coordinate_retrieved_at", "2026/10/16", "coordinate_retrieved_at.*ISO"),
        ("coordinate_source_url", "http://example.org/point", "coordinate_source_url.*HTTPS"),
    ],
)
def test_load_production_areas_rejects_invalid_coordinate_provenance(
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
    ("loader_name", "filename", "headers", "row", "field", "value", "allowed"),
    [
        (
            "load_production_statistics",
            "production_statistics.csv",
            PRODUCTION_HEADERS,
            _production_row(),
            "feature_scope",
            "county_level",
            "origin_level",
        ),
        (
            "load_policy_events",
            "policy_events.csv",
            POLICY_HEADERS,
            _policy_row(),
            "applicability",
            "all_origins",
            "context_only",
        ),
    ],
)
def test_curated_loaders_reject_unknown_scope_values(
    tmp_path: Path,
    loader_name: str,
    filename: str,
    headers: list[str],
    row: dict[str, str],
    field: str,
    value: str,
    allowed: str,
) -> None:
    config = _external_config()
    row[field] = value

    with pytest.raises(config.ExternalConfigError, match=f"{field}.*{allowed}"):
        getattr(config, loader_name)(_write_csv(tmp_path, filename, headers, [row]))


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
