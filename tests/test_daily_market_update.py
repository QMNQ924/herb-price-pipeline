import importlib
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from herb_price_pipeline import storage
from herb_price_pipeline.client import FetchError
from herb_price_pipeline.database.models import (
    Base, DataSource, Herb, HerbSpecification, Market, PriceObservation,
    PriceSeries, RawArtifact, Region,
)
from herb_price_pipeline.models import FetchResult


def daily_module():
    assert importlib.util.find_spec("herb_price_pipeline.daily_market") is not None, "daily market updater is not implemented"
    return importlib.import_module("herb_price_pipeline.daily_market")


@pytest.fixture
def market(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "PROJECT_ROOT", tmp_path)
    database = tmp_path / "live" / "market.sqlite3"
    database.parent.mkdir()
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = DataSource(code="zyctd", name="中药材天地网")
        herb = Herb(code="dangshen", name="党参")
        origin = Region(code="gansu", name="甘肃", level="source")
        spec = HerbSpecification(herb=herb, name="中条")
        session.add_all([source, herb, origin, spec])
        for i, name in enumerate(("安国药市", "亳州药市"), 1):
            session.add(PriceSeries(
                series_code=f"zyctd-dangshen-market-{i}", source=source, herb=herb,
                market=Market(code=f"market-{i}", name=name), origin_region=origin,
                specification=spec, source_unit=None, unit_status="unknown",
                source_params={"tcmId": "132", "productId": 7, "areaId": i, "mId": i, "mbsId": 13201},
            ))
        session.commit()
    yield {"database": database, "data_root": tmp_path / "data", "state_root": tmp_path / "state",
           "project_root": tmp_path, "day": date(2026, 11, 6), "start_year": 2026, "end_year": 2026,
           "sleeper": lambda _: None}, engine
    engine.dispose()


class Source:
    def __init__(self, failures=()):
        self.failures = set(failures)
        self.calls = []

    def fetch(self, series, years):
        self.calls.append((series.series_id, years))
        if series.series_id in self.failures:
            raise FetchError("network request failed after four attempts")
        payload = {"code": 0, "data": {
            "TodayPriceInfo": {"MName": series.herb, "MArea": series.market,
                               "MSpec": f"{series.specification} {series.origin}"},
            "ChartPriceList": [{"CreateDate": "2026-11-04", "Price": "50.0"},
                               {"CreateDate": "2026-11-05", "Price": "50.0"}],
        }}
        return FetchResult(json.dumps(payload, ensure_ascii=False).encode("utf-8"), payload)


def test_imports_actual_source_dates_and_raw_evidence_then_skips_same_day(market):
    mod = daily_module()
    args, engine = market
    source = Source()
    result = mod.run_daily_update(**args, client=source)
    assert result["status"] == "success"
    assert result["exit_code"] == 0
    assert result["inserted_observations"] == 4
    assert result["latest_quote_date"] == "2026-11-05"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 4
        assert set(session.scalars(select(PriceObservation.quote_date))) == {date(2026, 11, 4), date(2026, 11, 5)}
        for artifact in session.scalars(select(RawArtifact)):
            import hashlib
            assert hashlib.sha256((args["project_root"] / artifact.relative_path).read_bytes()).hexdigest() == artifact.sha256
    repeated = mod.run_daily_update(**args, client=source)
    assert repeated["status"] == "already_complete"
    assert len(source.calls) == 2


def test_partial_retry_only_fetches_unfinished_series(market):
    mod = daily_module()
    args, engine = market
    source = Source({"zyctd-dangshen-market-2"})
    first = mod.run_daily_update(**args, client=source)
    assert first["status"] == "partial"
    assert first["completed_series"] == 1
    source.failures.clear()
    retried = mod.run_daily_update(**args, client=source)
    assert retried["status"] == "success"
    assert [call[0] for call in source.calls] == ["zyctd-dangshen-market-1", "zyctd-dangshen-market-2", "zyctd-dangshen-market-2"]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 4


def test_total_source_outage_can_be_retried_without_importing_empty_csv(market):
    mod = daily_module()
    args, _ = market
    source = Source({"zyctd-dangshen-market-1", "zyctd-dangshen-market-2"})
    first = mod.run_daily_update(**args, client=source)
    assert first["exit_code"] == 1
    source.failures.clear()
    second = mod.run_daily_update(**args, client=source)
    assert second["status"] == "success"
    assert len(source.calls) == 4
    assert second["inserted_observations"] == 4
    assert len(second["price_run_ids"]) == 1


def test_import_failure_resumes_collected_batch_without_refetch(market, monkeypatch):
    mod = daily_module()
    args, _ = market
    source = Source()
    original_import = mod.import_collection_run
    def unavailable(*args, **kwargs):
        raise RuntimeError("database temporarily unavailable")
    monkeypatch.setattr(mod, "import_collection_run", unavailable)
    failed = mod.run_daily_update(**args, client=source)
    assert failed["status"] == "failed"
    monkeypatch.setattr(mod, "import_collection_run", original_import)
    recovered = mod.run_daily_update(**args, client=source)
    assert recovered["status"] == "success"
    assert recovered["inserted_observations"] == 4
    assert len(source.calls) == 2


def test_next_day_reimport_preserves_unique_rows_and_repeated_prices(market):
    mod = daily_module()
    args, engine = market
    source = Source()
    mod.run_daily_update(**args, client=source)
    result = mod.run_daily_update(**{**args, "day": date(2026, 11, 7)}, client=source)
    assert result["status"] == "success"
    assert result["inserted_observations"] == 0
    assert result["unchanged_observations"] == 4
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 4


def test_force_result_contains_only_current_nonoverlapping_collection_cycle(market):
    mod = daily_module()
    args, _ = market
    source = Source()
    first = mod.run_daily_update(**args, client=source)
    forced = mod.run_daily_update(**args, client=source, force=True)
    assert forced["status"] == "success"
    assert forced["unchanged_observations"] == 4
    assert len(forced["price_run_ids"]) == 1
    assert set(forced["price_run_ids"]).isdisjoint(first["price_run_ids"])
    assert len(source.calls) == 4


@pytest.mark.parametrize("field,value", [("origin", "河北"), ("unit", "元/公斤"), ("request", {"tcmId": "other"})])
def test_explicit_config_must_match_database_identity_before_network(market, field, value):
    mod = daily_module()
    args, _ = market
    document = mod.database_configuration(args["database"])
    document["series"][0][field] = value
    config = args["project_root"] / "bad-config.json"
    config.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    source = Source()
    result = mod.run_daily_update(**args, config_path=config, client=source)
    assert result["status"] == "failed"
    assert source.calls == []


def test_database_scoped_lock_blocks_concurrency_and_releases_after_error(market):
    mod = daily_module()
    args, _ = market
    source = Source()
    with pytest.raises(RuntimeError, match="interrupted"):
        with mod.database_lock(args["database"]):
            blocked = mod.run_daily_update(**args, client=source)
            assert blocked["status"] == "locked"
            assert source.calls == []
            raise RuntimeError("interrupted")
    assert mod.run_daily_update(**args, client=source)["status"] == "success"


def test_archive_database_is_rejected_before_any_write(tmp_path):
    mod = daily_module()
    archive = tmp_path / ".worktrees" / "archive" / "market.sqlite3"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"archive sentinel")
    result = mod.run_daily_update(database=archive, data_root=tmp_path / "data", state_root=tmp_path / "state", client=Source())
    assert result["status"] == "failed"
    assert archive.read_bytes() == b"archive sentinel"
    assert not list(archive.parent.glob("*.lock"))
