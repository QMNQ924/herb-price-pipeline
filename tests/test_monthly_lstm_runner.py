from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import hashlib
import json
import sys

import pandas as pd
import pytest


def runner():
    scripts = Path(__file__).resolve().parents[1] / 'scripts'
    sys.path.insert(0, str(scripts))
    try:
        spec = spec_from_file_location('monthly_lstm_runner', scripts / 'run_monthly_lstm.py')
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(scripts))


def test_reference_batch_requires_complete_and_intact_artifacts(tmp_path):
    artifact = tmp_path / 'values.csv'
    artifact.write_text('value\n1\n')
    manifest = {'status': 'complete', 'artifacts_sha256': {
        artifact.name: hashlib.sha256(artifact.read_bytes()).hexdigest()}}
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
    assert set(runner().verify_source(tmp_path)) == {'values.csv', 'manifest.json'}
    artifact.write_text('value\n2\n')
    with pytest.raises(ValueError, match='hash'):
        runner().verify_source(tmp_path)
    manifest['status'] = 'failed'
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='complete'):
        runner().verify_source(tmp_path)


def test_reference_manifest_cannot_copy_files_outside_batch(tmp_path):
    (tmp_path / 'manifest.json').write_text(json.dumps({
        'status': 'complete', 'artifacts_sha256': {'../outside': 'x'}}))
    with pytest.raises(ValueError, match='path'):
        runner().verify_source(tmp_path)


def test_prediction_csv_preserves_double_precision(tmp_path):
    import csv
    value = 1.2345678901234567
    runner().write_csv(tmp_path, 'precision', pd.DataFrame({'prediction': [value]}))
    with (tmp_path / 'precision.csv').open(encoding='utf-8-sig') as stream:
        assert float(next(csv.DictReader(stream))['prediction']) == value


def test_common_contract_rejects_missing_sample_and_changed_label():
    from test_monthly_models import fixture
    from herb_price_pipeline.training.monthly_models import prepare_samples
    monthly, pairs, selected = fixture()
    samples = prepare_samples(monthly, pairs, selected)
    common = samples[samples.eligible & samples.split.isin(['validation', 'test'])].copy()
    runner().validate_common(samples, common)
    with pytest.raises(ValueError, match='keys'):
        runner().validate_common(samples, common.iloc[1:])
    common.iloc[0, common.columns.get_loc('actual')] += 1
    with pytest.raises(ValueError, match='actual'):
        runner().validate_common(samples, common)


def test_ablation_reports_full_model_improvement_over_matched_ablation():
    frame = pd.DataFrame([
        dict(model=model, split='test', horizon_months=1, n=72,
             mae=mae, macro_mape_pct=mae * 2, direction_accuracy_pct=direction)
        for model, mae, direction in [('lstm_multivariate', 2., 60.),
                                      ('lstm_peer_ablation', 4., 40.)]
    ])
    row = runner().ablation_table(frame).iloc[0]
    assert row.mae_improvement_pct == 50
    assert row.direction_gain_pp == 20
    assert row.n == 72
    assert row.full_mae == 2
    assert row.ablation_mae == 4


def test_imported_source_must_match_script_and_import_time_hash(tmp_path, monkeypatch):
    import herb_price_pipeline
    project = Path(__file__).resolve().parents[1]
    module = runner()
    module.verify_loaded_source(project)
    with pytest.raises(ValueError, match='imported package'):
        module.verify_loaded_source(tmp_path)
    monkeypatch.setattr(herb_price_pipeline, 'IMPORTED_SOURCE_TREE_SHA256', 'different')
    with pytest.raises(ValueError, match='after import'):
        module.verify_loaded_source(project)


def test_formal_weight_reload_checks_the_saved_file(tmp_path, monkeypatch):
    import torch
    from herb_price_pipeline.training import monthly_lstm
    from herb_price_pipeline.training.monthly_models import KEY_COLUMNS
    module = runner()
    sample = dict(series_id='a', split='test', origin_month='2026-01',
                  target_month='2026-02', horizon_months=1)
    monkeypatch.setattr(monthly_lstm, 'fit_predict', lambda *args: {
        'prediction': 1., 'diagnostic': {}, 'checkpoint': {'value': 1.}})
    monkeypatch.setattr(monthly_lstm, 'predict_checkpoint', lambda saved: saved['value'])
    monkeypatch.setattr(torch, 'load', lambda *args, **kwargs: {'value': 2.})
    diagnostics = []
    key = tuple(sample[name] for name in KEY_COLUMNS)
    result = module.predict_batch({key: None}, pd.DataFrame([sample]), 'lstm_univariate',
                                  'candidate', {}, tmp_path, diagnostics)
    assert result.empty
    assert diagnostics[0]['status'] == 'failed'
    assert 'reloaded prediction mismatch' in diagnostics[0]['error']


@pytest.mark.parametrize("workers", [0, -1, 5])
def test_worker_limit_precedes_output_creation(tmp_path, workers):
    with pytest.raises(ValueError, match="workers"):
        runner().run(tmp_path / "missing", tmp_path / "unused", workers=workers)
    assert not (tmp_path / "unused").exists()


def test_parallel_fits_match_serial_order_seeds_and_checkpoint_hashes(tmp_path, monkeypatch):
    from test_monthly_lstm import fixture, samples_for
    from herb_price_pipeline.training.monthly_lstm import prepare_lstm_batch

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import run_monthly_lstm as module

    monthly, selected = fixture()
    samples = samples_for(monthly, selected)
    rows = samples[(samples.series_id == "a") & (samples.horizon_months == 1)
                   & samples.origin_month.isin(["2025-04", "2025-06", "2025-09"])].iloc[::-1]
    data = prepare_lstm_batch(monthly, samples, rows, {"a": ["b", "c"]})
    params = dict(hidden_size=4, epochs=2, lr=0.01, seed=42)
    args = data, rows, "lstm_multivariate", "test", params
    serial, parallel = [], []
    normal = module.predict_batch(*args, tmp_path / "single", serial)
    with module.training_pool(2) as pool:
        actual = module.predict_batch(*args, tmp_path / "parallel", parallel, pool=pool)
    assert len(actual) == len(rows)
    pd.testing.assert_frame_equal(actual, normal, check_exact=True)
    assert serial == parallel
