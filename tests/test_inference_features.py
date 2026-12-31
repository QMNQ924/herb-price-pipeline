import hashlib
import json

import pandas as pd
import pytest

from herb_price_pipeline.features.builder import build_weekly_feature_batch
from herb_price_pipeline.training.dataset import load_dataset
from herb_price_pipeline.training.runner import train
from tests.test_feature_builder import PRICE_RUN, WEATHER_RUN, _write_fixture
from tests.test_feature_builder import tmp_path as tmp_path  # Reuse the same-drive raw evidence fixture.
from tests.test_training import write_batch


def build_inference(tmp_path):
    paths = _write_fixture(tmp_path, price_dates=tuple(
        day.date().isoformat() for day in pd.date_range('2026-10-18', periods=14, freq='W-SUN')
    ))
    return build_weekly_feature_batch(
        data_root=paths.data_root, weather_run_id=WEATHER_RUN, price_run_ids=(PRICE_RUN,),
        areas_path=paths.areas_path, production_stats_path=paths.production_path,
        policy_events_path=paths.policy_path, supply_signals_path=paths.supply_path,
        output_root=paths.output_root, purpose='inference',
    )


def reseal(path, frame):
    frame.to_csv(path, index=False, encoding='utf-8-sig', date_format='%Y-%m-%d')
    manifest_path = path.with_name('manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['output_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')


def test_explicit_inference_build_crosses_year_boundary_without_training_labels(tmp_path):
    result = build_inference(tmp_path)
    data = load_dataset(result.csv_path, allow_inference=True)
    assert data.frame.week_end.max() == pd.Timestamp('2027-01-17')
    assert len(data.frame) == 14
    assert set(data.frame.split) == {'inference'}
    assert data.frame[['target_price_1w', 'target_price_4w']].isna().all().all()
    assert result.manifest['purpose'] == 'inference'
    assert result.manifest['split_boundaries']['test']['end'] == '2026-12-27'
    assert result.quality['split_counts'] == {'inference': 14}
    assert result.quality['target_availability']['target_price_1w']['available'] == 0
    assert result.quality['target_availability']['target_price_1w']['by_split'] == {
        'inference': {'available': 0, 'missing': 14},
    }


@pytest.mark.parametrize('options', [{}, {'evaluate_test': True}, {'evaluate_test': True, 'include_2025': True}])
def test_training_entry_rejects_inference_manifest_before_creating_artifacts(tmp_path, options):
    path = write_batch(tmp_path / 'features')
    manifest_path = path.with_name('manifest.json')
    manifest = json.loads(manifest_path.read_text())
    manifest['purpose'] = 'inference'
    manifest_path.write_text(json.dumps(manifest))
    output = tmp_path / 'models'
    with pytest.raises(ValueError, match='inference.*training|training.*inference'):
        train(path, model='baseline', output_root=output, **options)
    assert not output.exists()


def test_legacy_manifest_remains_compatible_and_does_not_require_inference_opt_in(tmp_path):
    path = write_batch(tmp_path)
    old = load_dataset(path)
    explicit = load_dataset(path, allow_inference=True)
    pd.testing.assert_frame_equal(old.frame, explicit.frame)
    assert set(old.frame.split) == {'train', 'validation', 'test'}


@pytest.mark.parametrize('mutation,match', [
    (lambda f: f.__setitem__('target_price_1w', 10.0), 'target_price_1w'),
    (lambda f: f.__setitem__('price_lag_1w', 999.0), 'calendar lag'),
    (lambda f: f.__setitem__('split', 'test'), 'split'),
    (lambda f: f.__setitem__('production_area_mu_known_from', '2099-01-01'), 'future information'),
])
def test_inference_mode_preserves_leakage_and_identity_checks(tmp_path, mutation, match):
    result = build_inference(tmp_path)
    frame = pd.read_csv(result.csv_path)
    mutation(frame)
    reseal(result.csv_path, frame)
    with pytest.raises(ValueError, match=match):
        load_dataset(result.csv_path, allow_inference=True)


def test_default_loader_rejects_real_inference_batch(tmp_path):
    result = build_inference(tmp_path)
    with pytest.raises(ValueError, match='inference.*training|training.*inference'):
        load_dataset(result.csv_path)


def test_unknown_purpose_is_not_accepted_as_training(tmp_path):
    path = write_batch(tmp_path)
    manifest_path = path.with_name('manifest.json')
    manifest = json.loads(manifest_path.read_text())
    manifest['purpose'] = 'future-evaluation'
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='purpose'):
        load_dataset(path, allow_inference=True)
