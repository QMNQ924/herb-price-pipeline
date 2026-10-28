import json
import re
from datetime import datetime, timezone
from pathlib import Path

from herb_price_pipeline.config import load_series


ROOT = Path(__file__).parents[1]
LEDGER = ROOT / "docs/data/2026-10-28-next-three-herb-runs.json"
EXPECTED = {"白芍": "baishao", "黄连": "huanglian", "金银花": "jinyinhua"}


def test_next_three_herb_runs_record_unique_formal_collection_batches() -> None:
    assert LEDGER.is_file(), "accepted next-three-herb run ledger is missing"
    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert ledger["period"] == {"start_year": 2020, "end_year": 2026}
    assert set(ledger["runs"]) == set(EXPECTED)
    checked_at = datetime.fromisoformat(ledger["checked_at"])
    assert checked_at.utcoffset() is not None
    coverage = json.loads(
        (ROOT / "docs/data/2026-10-28-next-three-herb-coverage.json").read_text(
            encoding="utf-8"
        )
    )
    probes = {
        probe["run_id"]
        for herb in coverage["herbs"].values()
        for market in herb["coverage"].values()
        for probe in market["probes"]
    }
    seen = set()
    for herb, code in EXPECTED.items():
        run = ledger["runs"][herb]
        assert run["config"] == f"config/herbs/{code}.json"
        assert re.fullmatch(r"\d{8}T\d{12}Z", run["run_id"])
        instant = datetime.strptime(run["run_id"], "%Y%m%dT%H%M%S%fZ").replace(
            tzinfo=timezone.utc
        )
        assert instant <= checked_at
        assert run["run_id"] not in seen | probes
        seen.add(run["run_id"])
        assert type(run["series_count"]) is int
        assert run["series_count"] == len(load_series(ROOT / run["config"])) == 4
        assert type(run["record_count"]) is int and run["record_count"] > 0
        for field in ("quality_sha256", "csv_sha256"):
            assert re.fullmatch(r"[0-9a-f]{64}", run[field])
