import json
import shutil
import sys
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, select, func

from tests.test_daily_market_update import Source, daily_module, market as market
from herb_price_pipeline.database.models import PriceSeries, PriceObservation, PriceRevision, IngestRun
from herb_price_pipeline.database.session import create_session_factory


def test_cli_defaults_to_price_preview(tmp_path, monkeypatch):
    from scripts import sync_market as sync

    calls = []
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr(sync, "send", lambda *args: calls.append(args))
    monkeypatch.setattr(sys, "argv", ["sync_market.py", "--host", "test-host"])
    sync.main()
    assert calls == [(tmp_path, "test-host", False, False)]


def test_send_rejects_old_checkpoint_before_upload(tmp_path):
    from scripts import sync_market as sync

    folder = tmp_path / "data/daily_market"
    folder.mkdir(parents=True)
    (folder / "pipeline_latest.json").write_text('{"collection":{"day":"2000-01-01"}}')
    with pytest.raises(ValueError, match="collection date"):
        sync.send(tmp_path, "test-host", True)


@pytest.mark.parametrize("stale", [False, True])
def test_revision_retains_previous_price_or_rolls_back_entire_run(batch, stale):
    sync, path, factory = batch
    seen = datetime(2099 if stale else 2000, 1, 1)
    with factory.begin() as session:
        last_id = session.scalar(select(func.max(PriceSeries.id)))
        session.add(
            PriceObservation(
                series_id=last_id,
                quote_date=date(2026, 11, 5),
                source_price=52,
                unit_status="unknown",
                first_seen_at=seen,
                last_seen_at=seen,
            )
        )
    if stale:
        with pytest.raises(ValueError, match="stale revision"):
            sync.receive(path, factory, True)
        with factory() as session:
            assert session.scalar(select(func.count()).select_from(PriceObservation)) == 1
            assert session.scalar(select(func.count()).select_from(IngestRun)) == 0
    else:
        result = sync.receive(path, factory, True)
        assert (result["revised"], result["inserted"]) == (1, 3)
        with factory() as session:
            revision = session.scalars(select(PriceRevision)).one()
            assert (revision.old_source_price, revision.new_source_price) == (52, 50)


@pytest.fixture
def batch(market):  # noqa: F811 - shared pytest fixture
    from scripts import sync_market as sync

    args, _ = market
    root = args["project_root"]
    target = root / "target.sqlite3"
    shutil.copyfile(args["database"], target)
    db = create_engine(f"sqlite:///{target.as_posix()}")
    source = Source({"zyctd-dangshen-market-2"})
    partial = daily_module().run_daily_update(**args, client=source)
    with pytest.raises(ValueError):
        sync.package(root, partial, root / "bad")
    source.failures.clear()
    result = daily_module().run_daily_update(**args, client=source)
    assert len(result["price_run_ids"]) == 2
    out = root / "bundle"
    sync.package(root, result, out)
    yield sync, out, create_session_factory(db)
    db.dispose()


def test_resumed_run_is_atomic_idempotent_and_uses_real_dates(batch):
    sync, path, factory = batch
    dry = sync.receive(path, factory, False)
    assert dry["inserted"] == 4 and dry["latest"] == "2026-11-05"
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 0
    assert sync.receive(path, factory, True)["inserted"] == 4
    assert sync.receive(path, factory, True)["inserted"] == 0
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 4
        assert session.scalar(select(func.count()).select_from(IngestRun)) == 2


@pytest.mark.parametrize("issue", ["identity", "raw", "missing", "newer"])
def test_bad_input_cannot_partially_update(batch, issue):
    sync, path, factory = batch
    with factory.begin() as s:
        series = s.scalar(select(PriceSeries).order_by(PriceSeries.id.desc()))
        if issue == "identity":
            series.source_params = {}
        if issue == "missing":
            series.enabled = False
        if issue == "raw":
            next((path / "data/raw").rglob("*.json")).write_bytes(b"broken")
        if issue == "newer":
            s.add(
                PriceObservation(
                    series_id=series.id,
                    quote_date=date(2026, 11, 7),
                    source_price=52,
                    unit_status="unknown",
                    first_seen_at=datetime.now(),
                    last_seen_at=datetime.now(),
                )
            )
    with pytest.raises(ValueError):
        sync.receive(path, factory, True)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(IngestRun)) == 0
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == int(issue == "newer")


def test_forecast_requires_exact_history_and_cannot_replace_same_week():
    from decimal import Decimal
    from tests.api.test_prediction_bundle import bundle_payload
    from scripts import sync_market as sync
    from herb_price_pipeline.api.prediction_bundle import PredictionBundle

    def bundle(payload):
        return PredictionBundle.model_validate_json(json.dumps(payload))

    old = bundle(bundle_payload(data_as_of=date(2026, 10, 18)))
    good = bundle(bundle_payload())
    entry = good.series[0]
    quotes = {(entry.series_code, p.date): Decimal(p.price) for p in entry.history}
    assert sync.validate_forecast(old, good, quotes) == "advance"
    assert sync.validate_forecast(good, good, quotes) == "unchanged"
    for change in ("older", "history", "model", "identity", "same_week"):
        raw = bundle_payload()
        previous = old
        if change == "older":
            raw = bundle_payload(data_as_of=date(2026, 10, 11))
        if change == "history":
            raw["series"][0]["history"][2]["price"] = "600"
        if change == "model":
            raw["provenance"]["model_sha256"] = "c" * 64
        if change == "identity":
            raw["series"][0]["specification"] = "other"
        if change == "same_week":
            previous = good
            raw["series"][0]["points"][0]["predicted_price"] = "600"
        with pytest.raises(ValueError):
            sync.validate_forecast(previous, bundle(raw), quotes)
