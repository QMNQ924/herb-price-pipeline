import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest


def runner():
    path = Path(__file__).resolve().parents[1] / 'scripts/run_price_mining.py'
    spec = importlib.util.spec_from_file_location('mining_runner_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_existing_output_is_never_overwritten(tmp_path):
    module = runner()
    output = tmp_path / 'existing'
    output.mkdir()
    sentinel = output / 'keep.txt'
    sentinel.write_text('keep')
    with pytest.raises(FileExistsError):
        module.run(tmp_path / 'missing.sqlite3', '2026-11-12', output)
    assert sentinel.read_text() == 'keep'


def test_failed_run_leaves_a_failed_manifest(tmp_path):
    module = runner()
    database = tmp_path / 'empty.sqlite3'
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE unrelated (id INTEGER)')
    output = tmp_path / 'failed'
    with pytest.raises(Exception):
        module.run(database, '2026-11-12', output)
    assert json.loads((output / 'manifest.json').read_text())['status'] == 'failed'


@pytest.mark.parametrize('field', ['status', 'as_of', 'runtime', 'code_sha256', 'source_snapshot_sha256'])
def test_reference_mismatch_is_rejected(tmp_path, field):
    module = runner()
    database = tmp_path / 'source.sqlite3'
    database.write_bytes(b'input')
    reference = {'status': 'complete', 'as_of': '2026-11-12', 'runtime': {'python': 'test'},
                 'code_sha256': {'core.py': 'same'}, 'source_snapshot_sha256': module.file_hash(database)}
    reference[field] = 'different'
    path = tmp_path / 'manifest.json'
    path.write_text(json.dumps(reference))
    with pytest.raises(ValueError):
        module.verify_reference(path, database, '2026-11-12', {'core.py': 'same'}, {'python': 'test'})


def test_csv_round_trips_double_precision(tmp_path):
    import pandas as pd
    module = runner()
    path = tmp_path / 'values.csv'
    value = 1.2345678901234567
    module.write_csv(pd.DataFrame({'value': [value]}), path)
    assert pd.read_csv(path, float_precision='round_trip').value.iloc[0] == value


def test_nonfinite_json_is_rejected(tmp_path):
    module = runner()
    with pytest.raises(ValueError):
        module.write_json(tmp_path / 'invalid.json', {'value': float('nan')})


@pytest.mark.parametrize('invalid', ['source_disabled', 'market_disabled', 'wrong_spec_herb'])
def test_snapshot_rejects_nonpublic_or_mismatched_primary_identity(tmp_path, invalid):
    from datetime import date, datetime, timezone
    from decimal import Decimal
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from herb_price_pipeline.database.models import (Base, DataSource, Herb, HerbDisplayConfig,
        HerbSpecification, Market, PriceObservation, PriceSeries, Region)
    module = runner()
    database = tmp_path / 'primary.sqlite3'
    engine = create_engine('sqlite+pysqlite:///' + database.as_posix())
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        source = DataSource(code='source', name='source', enabled=invalid != 'source_disabled')
        market = Market(code='market', name='market', enabled=invalid != 'market_disabled')
        herb = Herb(code='herb', name='herb')
        other = Herb(code='other', name='other')
        specification = HerbSpecification(herb=other if invalid == 'wrong_spec_herb' else herb, name='spec')
        series = PriceSeries(series_code='s', source=source, herb=herb, market=market,
            origin_region=Region(code='origin', name='origin', level='province'), specification=specification,
            source_params={}, unit_status='unknown')
        valid = Herb(code='valid', name='valid')
        second = PriceSeries(series_code='s2', source=DataSource(code='d2', name='d2'),
            herb=valid, market=Market(code='m2', name='m2'), origin_region=series.origin_region,
            specification=HerbSpecification(herb=valid, name='spec'), source_params={}, unit_status='unknown')
        session.add_all([series, other, second])
        session.flush()
        session.add(HerbDisplayConfig(herb_id=valid.id, primary_series_id=second.id, public_visible=True, display_order=2))
        session.add(PriceObservation(series_id=second.id, quote_date=date(2024,1,1), source_price=Decimal('90'),
            unit_status='unknown', first_seen_at=datetime.now(timezone.utc), last_seen_at=datetime.now(timezone.utc)))
        session.add(HerbDisplayConfig(herb_id=herb.id, primary_series_id=series.id, public_visible=True, display_order=1))
        session.add(PriceObservation(series_id=series.id, quote_date=date(2024,1,1), source_price=Decimal('100'),
            unit_status='unknown', first_seen_at=datetime.now(timezone.utc), last_seen_at=datetime.now(timezone.utc)))
    engine.dispose()
    with pytest.raises(ValueError, match='public primary'):
        module.load_snapshot(database.resolve(), '2026-11-12')


def test_refresh_preserves_last_good_bundle_when_inputs_fail(tmp_path):
    module = runner()
    current = tmp_path / 'current.json'
    current.write_bytes(b'previous')
    with pytest.raises(sqlite3.OperationalError):
        module.refresh(tmp_path / 'missing.sqlite3', tmp_path)
    assert current.read_bytes() == b'previous'
