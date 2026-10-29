"""Offline contracts for the separately collected Chuanbeimu evidence ledger."""
import json
import re
from datetime import date, datetime
from pathlib import Path

from herb_price_pipeline.config import load_series

ROOT = Path(__file__).parents[1]
CONFIG = "config/expansion/chuanbeimu.json"
COVERAGE = ROOT / "docs/data/2026-10-30-chuanbeimu-coverage.json"
RUNS = ROOT / "docs/data/2026-10-30-chuanbeimu-runs.json"
SHA256 = re.compile(r"^[a-f0-9]{64}$")


def test_chuanbeimu_stays_separate_from_thirty_herb_catalogue():
    assert not (ROOT / "config/herbs/chuanbeimu.json").exists()
    series = load_series(ROOT / CONFIG)
    assert len(series) == 4
    assert {item.market for item in series} == {"安国药市", "亳州药市", "荷花池药市", "玉林药市"}
    previous_ids = {item.series_id for path in [ROOT / "config/series.json", *sorted((ROOT / "config/herbs").glob("*.json"))] for item in load_series(path)}
    assert previous_ids.isdisjoint(item.series_id for item in series)
    assert len({item.series_id for item in series}) == 4
    assert all((item.herb, item.origin, item.specification, item.unit, item.request.tcm_id, item.request.product_id)
               == ("川贝母", "四川", "松统", None, "100", 7) for item in series)


def test_probe_identity_and_formal_run_are_independently_anchored():
    coverage = json.loads(COVERAGE.read_text(encoding="utf-8"))
    ledger = json.loads(RUNS.read_text(encoding="utf-8"))
    assert ledger["period"] == {"start_year": 2020, "end_year": 2026}
    assert coverage["source_discovery"]["herb_links"]["川贝母"] == "https://www.zyctd.com/jiage/xq100.html"
    assert coverage["minimum_request_interval_seconds"] >= 3
    formal = ledger["runs"]["川贝母"]
    assert formal["config"] == CONFIG
    assert SHA256.fullmatch(formal["quality_sha256"]) and SHA256.fullmatch(formal["csv_sha256"])
    assert SHA256.fullmatch(formal["log_sha256"])
    assert formal["series_count"] == len(formal["series"]) == 4
    probe_runs = set()
    formal_by_id = {entry["series_id"]: entry for entry in formal["series"]}
    for item in load_series(ROOT / CONFIG):
        decision = coverage["herbs"]["川贝母"]["coverage"][item.market]
        assert decision["status"] == "available"
        assert decision["series_ids"] == [item.series_id]
        probe, = decision["probes"]
        assert probe["scope"] == "single_series"
        assert probe["run_id"] != formal["run_id"]
        assert probe["run_id"] not in probe_runs
        probe_runs.add(probe["run_id"])
        expected = {"MName": "川贝母", "MArea": item.market, "MSpec": "松统 四川", "MBID": 100, "MID": item.request.m_id}
        assert probe["identity"] == formal_by_id[item.series_id]["identity"] == expected
        assert probe["result"] == {"exit_code": 0, "requested_series": 1, "successful_series": 1, "failed_series": 0, "skipped_series": 0, "record_count": probe["record_count"]}
        assert probe["record_count"] > 0
        for key in ("quality_sha256", "csv_sha256", "log_sha256", "raw_sha256"):
            assert SHA256.fullmatch(probe[key])
        assert probe["raw_path"].startswith("data/probes/chuanbeimu-20261030/raw/")
        assert datetime.fromisoformat(probe["finished_at"]) <= datetime.fromisoformat(formal["started_at"])
    assert len(formal["requests"]) == 4
    assert all(entry["body"]["years"] == "2020,2021,2022,2023,2024,2025,2026" for entry in formal["requests"])


def test_formal_coverage_reports_real_gap_and_limited_price_changes():
    formal = json.loads(RUNS.read_text(encoding="utf-8"))["runs"]["川贝母"]
    assert formal["record_count"] == sum(entry["record_count"] for entry in formal["series"])
    for entry in formal["series"]:
        assert entry["first_date"] == "2020-01-01"
        assert entry["last_date"] == "2026-10-30"
        assert entry["missing_dates"] == ["2023-01-04"]
        assert entry["missing_days"] == 1
        assert (date.fromisoformat(entry["last_date"])-date.fromisoformat(entry["first_date"])).days + 1 == entry["record_count"] + entry["missing_days"]
        assert sum(entry["year_counts"].values()) == entry["record_count"]
        assert set(entry["year_counts"]) == {str(year) for year in range(2020, 2027)}
        assert 0 < entry["price_changes"] < entry["record_count"]
        assert entry["longest_contiguous_plateau_days"] > 1
        assert entry["unit"] is None and entry["unit_status"] == "unknown"
        assert SHA256.fullmatch(entry["raw_sha256"])
