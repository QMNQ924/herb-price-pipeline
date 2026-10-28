import json
import re
from datetime import datetime, timezone
from pathlib import Path

from herb_price_pipeline.config import load_series


ROOT = Path(__file__).parents[1]
CONFIG_DIR = ROOT / "config" / "herbs"
FIVE_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-15-five-herb-coverage.json"
)
THREE_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-24-three-herb-coverage.json"
)
NEXT_THREE_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-28-next-three-herb-coverage.json"
)
NEXT_FIVE_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-28-next-five-herb-coverage.json"
)
THIRTY_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-29-thirty-herb-coverage.json"
)

FIVE_HERBS = {
    "huangqi.json": "黄芪",
    "danggui.json": "当归",
    "gancao.json": "甘草",
    "baizhu.json": "白术",
    "fuling.json": "茯苓",
}
THREE_HERBS = {
    "danshen.json": "丹参",
    "maidong.json": "麦冬",
    "chuanxiong.json": "川芎",
}
NEXT_THREE_HERBS = {
    "baishao.json": "白芍",
    "huanglian.json": "黄连",
    "jinyinhua.json": "金银花",
}
NEXT_FIVE_HERBS = {
    "banlangen.json": "板蓝根",
    "lianqiao.json": "连翘",
    "huangqin.json": "黄芩",
    "jiegeng.json": "桔梗",
    "cangzhu.json": "苍术",
}
THIRTY_HERBS = {
    "baizhi.json": "白芷",
    "niuxi.json": "牛膝",
    "shanyao.json": "山药",
    "shanzhuyu.json": "山茱萸",
    "zexie.json": "泽泻",
    "mudanpi.json": "牡丹皮",
    "xuanshen.json": "玄参",
    "tianma.json": "天麻",
    "sharen.json": "砂仁",
    "suanzaoren.json": "酸枣仁",
    "gouqizi.json": "枸杞子",
    "honghua.json": "红花",
    "duzhong.json": "杜仲",
}
MARKETS = {"安国药市", "亳州药市", "荷花池药市", "玉林药市"}
RUN_ID = re.compile(r"^\d{8}T\d{12}Z$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _assert_group(
    expected: dict[str, str],
    coverage_path: Path,
    all_series_ids: set[str],
    *,
    require_probes: bool = False,
) -> None:
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    assert coverage["source"] == "https://www.zyctd.com/"
    checked_at = datetime.fromisoformat(coverage["checked_at"])
    assert checked_at.utcoffset() is not None
    assert set(coverage["markets"]) == MARKETS
    assert set(coverage["herbs"]) == set(expected.values())
    probe_run_ids: set[str] = set()
    if require_probes:
        probe_times = [
            datetime.strptime(
                probe["run_id"], "%Y%m%dT%H%M%S%fZ"
            ).replace(tzinfo=timezone.utc)
            for herb in coverage["herbs"].values()
            for decision in herb["coverage"].values()
            for probe in decision["probes"]
        ]
        assert probe_times
        assert max(probe_times) <= checked_at

    for filename, herb in expected.items():
        config_path = CONFIG_DIR / filename
        series = load_series(config_path)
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
        config_by_id = {item.series_id: item for item in series}
        config_ids_by_market: dict[str, set[str]] = {}
        for item in series:
            config_ids_by_market.setdefault(item.market, set()).add(item.series_id)

        covered_ids: set[str] = set()
        for market in MARKETS:
            decision = herb_coverage["coverage"][market]
            assert decision["status"] in {"available", "unavailable"}
            assert isinstance(decision["evidence"], str) and decision["evidence"].strip()
            assert isinstance(decision["series_ids"], list)
            assert len(decision["series_ids"]) == len(set(decision["series_ids"]))
            market_ids = set(decision["series_ids"])
            if decision["status"] == "available":
                assert market_ids
                assert market_ids <= config_ids_by_market.get(market, set())
            else:
                assert not market_ids
            covered_ids.update(market_ids)

            if require_probes:
                probes = decision["probes"]
                assert isinstance(probes, list)
                probe_ids = [probe["series_id"] for probe in probes]
                assert len(probes) == len(market_ids)
                assert set(probe_ids) == market_ids
                for probe in probes:
                    item = config_by_id[probe["series_id"]]
                    run_id = probe["run_id"]
                    assert probe["scope"] == "single_series"
                    assert RUN_ID.fullmatch(run_id)
                    run_at = datetime.strptime(
                        run_id, "%Y%m%dT%H%M%S%fZ"
                    ).replace(tzinfo=timezone.utc)
                    assert run_at <= checked_at
                    assert run_id not in probe_run_ids
                    probe_run_ids.add(run_id)
                    assert probe["quality_report"].endswith(
                        f"/reports/{run_id}/quality.json"
                    )
                    assert f"/{run_id}/" in probe["raw_path"]
                    assert probe["raw_path"].endswith(
                        f"/{probe['series_id']}.json"
                    )
                    assert SHA256.fullmatch(probe["quality_sha256"])
                    assert SHA256.fullmatch(probe["raw_sha256"])
                    assert probe["result"]["exit_code"] == 0
                    assert probe["result"]["requested_series"] == 1
                    assert probe["result"]["successful_series"] == 1
                    assert probe["result"]["failed_series"] == 0
                    assert probe["result"]["record_count"] > 0
                    assert probe["identity"] == {
                        "MName": item.herb,
                        "MArea": item.market,
                        "MSpec": f"{item.specification} {item.origin}",
                        "MBID": int(item.request.tcm_id),
                        "MID": item.request.m_id,
                    }

        assert covered_ids == set(series_ids)

    if require_probes:
        retention = coverage["evidence_retention"]
        assert "data/probes" in retention
        assert "Git" in retention
        assert "SHA-256" in retention
        assert "审计锚点" in retention


def test_herb_config_directory_has_exactly_twenty_nine_verified_files() -> None:
    assert {path.name for path in CONFIG_DIR.glob("*.json")} == (
        set(FIVE_HERBS) | set(THREE_HERBS) | set(NEXT_THREE_HERBS)
        | set(NEXT_FIVE_HERBS) | set(THIRTY_HERBS)
    )


def test_five_herb_configs_match_verified_coverage_manifest() -> None:
    all_series_ids = {
        item.series_id for item in load_series(ROOT / "config" / "series.json")
    }
    _assert_group(FIVE_HERBS, FIVE_HERB_COVERAGE_PATH, all_series_ids)


def test_three_herb_configs_match_verified_coverage_manifest() -> None:
    all_series_ids = {
        item.series_id for item in load_series(ROOT / "config" / "series.json")
    }
    _assert_group(FIVE_HERBS, FIVE_HERB_COVERAGE_PATH, all_series_ids)
    _assert_group(
        THREE_HERBS,
        THREE_HERB_COVERAGE_PATH,
        all_series_ids,
        require_probes=True,
    )


def test_next_three_herb_configs_match_verified_coverage_manifest() -> None:
    all_series_ids = {
        item.series_id for item in load_series(ROOT / "config" / "series.json")
    }
    _assert_group(FIVE_HERBS, FIVE_HERB_COVERAGE_PATH, all_series_ids)
    _assert_group(
        THREE_HERBS,
        THREE_HERB_COVERAGE_PATH,
        all_series_ids,
        require_probes=True,
    )
    _assert_group(
        NEXT_THREE_HERBS,
        NEXT_THREE_HERB_COVERAGE_PATH,
        all_series_ids,
        require_probes=True,
    )
    coverage = json.loads(NEXT_THREE_HERB_COVERAGE_PATH.read_text(encoding="utf-8"))
    for herb in coverage["herbs"].values():
        for decision in herb["coverage"].values():
            assert len(decision["series_ids"]) <= 1
            for probe in decision["probes"]:
                assert probe["result"]["skipped_series"] == 0


def test_next_five_herb_configs_match_verified_coverage_manifest() -> None:
    all_series_ids = {
        item.series_id for item in load_series(ROOT / "config" / "series.json")
    }
    _assert_group(FIVE_HERBS, FIVE_HERB_COVERAGE_PATH, all_series_ids)
    _assert_group(
        THREE_HERBS, THREE_HERB_COVERAGE_PATH, all_series_ids,
        require_probes=True,
    )
    _assert_group(
        NEXT_THREE_HERBS, NEXT_THREE_HERB_COVERAGE_PATH, all_series_ids,
        require_probes=True,
    )
    _assert_group(
        NEXT_FIVE_HERBS, NEXT_FIVE_HERB_COVERAGE_PATH, all_series_ids,
        require_probes=True,
    )
    coverage = json.loads(NEXT_FIVE_HERB_COVERAGE_PATH.read_text(encoding="utf-8"))
    for herb in coverage["herbs"].values():
        for decision in herb["coverage"].values():
            assert len(decision["series_ids"]) <= 1
            for probe in decision["probes"]:
                assert probe["result"]["skipped_series"] == 0


def test_thirty_herb_configs_match_verified_coverage_manifest() -> None:
    all_series_ids = {
        item.series_id for item in load_series(ROOT / "config" / "series.json")
    }
    for expected, path in (
        (FIVE_HERBS, FIVE_HERB_COVERAGE_PATH),
        (THREE_HERBS, THREE_HERB_COVERAGE_PATH),
        (NEXT_THREE_HERBS, NEXT_THREE_HERB_COVERAGE_PATH),
        (NEXT_FIVE_HERBS, NEXT_FIVE_HERB_COVERAGE_PATH),
        (THIRTY_HERBS, THIRTY_HERB_COVERAGE_PATH),
    ):
        _assert_group(
            expected, path, all_series_ids,
            require_probes=expected != FIVE_HERBS,
        )
    coverage = json.loads(THIRTY_HERB_COVERAGE_PATH.read_text(encoding="utf-8"))
    for herb in coverage["herbs"].values():
        for decision in herb["coverage"].values():
            assert len(decision["series_ids"]) <= 1
            for probe in decision["probes"]:
                assert probe["result"]["skipped_series"] == 0
