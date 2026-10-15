import json
from pathlib import Path

from herb_price_pipeline.config import load_series


ROOT = Path(__file__).parents[1]
CONFIG_DIR = ROOT / "config" / "herbs"
COVERAGE_PATH = ROOT / "docs" / "data" / "2026-10-15-five-herb-coverage.json"

EXPECTED = {
    "huangqi.json": "黄芪",
    "danggui.json": "当归",
    "gancao.json": "甘草",
    "baizhu.json": "白术",
    "fuling.json": "茯苓",
}
MARKETS = {"安国药市", "亳州药市", "荷花池药市", "玉林药市"}


def test_five_herb_configs_match_verified_coverage_manifest() -> None:
    config_paths = {path.name: path for path in CONFIG_DIR.glob("*.json")}
    assert set(config_paths) == set(EXPECTED)

    coverage = json.loads(COVERAGE_PATH.read_text(encoding="utf-8"))
    assert coverage["source"] == "https://www.zyctd.com/"
    assert set(coverage["markets"]) == MARKETS
    assert set(coverage["herbs"]) == set(EXPECTED.values())

    existing_ids = {item.series_id for item in load_series(ROOT / "config" / "series.json")}
    all_series_ids = set(existing_ids)
    for filename, herb in EXPECTED.items():
        series = load_series(config_paths[filename])
        series_ids = [item.series_id for item in series]
        assert series
        assert all(item.herb == herb for item in series)
        assert {item.market for item in series} <= MARKETS
        assert all(item.unit is None for item in series)
        assert len(series_ids) == len(set(series_ids))
        assert all_series_ids.isdisjoint(series_ids)
        all_series_ids.update(series_ids)

        herb_coverage = coverage["herbs"][herb]
        assert herb_coverage["config"] == f"config/herbs/{filename}"
        assert set(herb_coverage["coverage"]) == MARKETS
        config_ids_by_market: dict[str, set[str]] = {}
        for item in series:
            config_ids_by_market.setdefault(item.market, set()).add(item.series_id)

        covered_ids: set[str] = set()
        for market in MARKETS:
            decision = herb_coverage["coverage"][market]
            assert decision["status"] in {"available", "unavailable"}
            assert isinstance(decision["evidence"], str) and decision["evidence"].strip()
            assert isinstance(decision["series_ids"], list)
            market_ids = set(decision["series_ids"])
            if decision["status"] == "available":
                assert market_ids
                assert market_ids <= config_ids_by_market.get(market, set())
            else:
                assert not market_ids
            covered_ids.update(market_ids)

        assert covered_ids == set(series_ids)
