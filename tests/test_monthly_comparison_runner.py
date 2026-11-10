from importlib.util import module_from_spec, spec_from_file_location
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest


def runner():
    path = Path(__file__).resolve().parents[1] / 'scripts/run_monthly_comparison.py'
    spec = spec_from_file_location('monthly_comparison_runner', path)
    result = module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_frozen_input_hash_mismatch_is_rejected(tmp_path):
    for name in ('monthly_prices.csv', 'evaluation_pairs.csv', 'selected_series.csv'):
        (tmp_path / name).write_text('value\n1\n', encoding='utf-8')
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    (tmp_path / 'manifest.json').write_text(json.dumps({'artifacts_sha256': hashes}), encoding='utf-8')
    (tmp_path / 'monthly_prices.csv').write_text('value\n2\n', encoding='utf-8')
    with pytest.raises(ValueError, match='hash mismatch'):
        runner().load_inputs(tmp_path)


def test_candidate_with_partial_coverage_cannot_win():
    candidates = pd.DataFrame([
        dict(model='arima', horizon_months=1, candidate_id='partial', complete=False, macro_mape_pct=.1),
        dict(model='arima', horizon_months=1, candidate_id='full', complete=True, macro_mape_pct=3),
    ])
    assert runner().select_candidates(candidates)[('arima', 1)] == 'full'
    with pytest.raises(ValueError, match='complete validation'):
        runner().select_candidates(candidates.iloc[:1])


def test_existing_output_is_never_overwritten(tmp_path):
    marker = tmp_path / 'keep.txt'
    marker.write_text('keep', encoding='utf-8')
    with pytest.raises(FileExistsError):
        runner().create_output(tmp_path)
    assert marker.read_text(encoding='utf-8') == 'keep'


def test_validation_selection_uses_macro_not_pooled_error():
    candidates = pd.DataFrame([
        dict(model='xgboost', horizon_months=3, candidate_id='a', complete=True, macro_mape_pct=4, mae=1),
        dict(model='xgboost', horizon_months=3, candidate_id='b', complete=True, macro_mape_pct=3, mae=9),
    ])
    assert runner().select_candidates(candidates)[('xgboost', 3)] == 'b'


def test_changed_code_during_run_is_rejected(tmp_path):
    code = tmp_path / 'model.py'
    code.write_text('old', encoding='utf-8')
    hashes = {'model.py': hashlib.sha256(code.read_bytes()).hexdigest()}
    code.write_text('new', encoding='utf-8')
    with pytest.raises(ValueError, match='changed during run'):
        runner().verify_unchanged(tmp_path, hashes)
