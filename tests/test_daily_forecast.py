import copy
import json
from datetime import date

import pytest

from tests.api.test_prediction_bundle import bundle_payload


def test_publication_preserves_issued_file_and_skips_identical_results(tmp_path):
    from herb_price_pipeline.training.daily_forecast import publish_bundle
    current = tmp_path / 'current.json'
    payload = bundle_payload()
    result = publish_bundle(payload, current)
    issued = result['issued_path']
    original = current.read_bytes()
    repeated = copy.deepcopy(payload)
    repeated['generated_at'] = '2026-10-27T10:00:00+08:00'
    assert publish_bundle(repeated, current)['status'] == 'unchanged'
    assert current.read_bytes() == original
    assert issued.read_bytes() == original
    assert len(list((tmp_path / 'issued').glob('*.json'))) == 1


def test_invalid_or_older_results_do_not_replace_working_forecast(tmp_path):
    from herb_price_pipeline.training.daily_forecast import publish_bundle
    current = tmp_path / 'current.json'
    publish_bundle(bundle_payload(), current)
    original = current.read_bytes()
    with pytest.raises(ValueError, match='older'):
        publish_bundle(bundle_payload(data_as_of=date(2026, 10, 18)), current)
    bad = bundle_payload()
    bad['series'][0]['points'][0]['predicted_price'] = '-1'
    with pytest.raises(ValueError):
        publish_bundle(bad, current)
    assert current.read_bytes() == original


def test_missing_series_or_changed_identity_cannot_replace_working_forecast(tmp_path):
    from herb_price_pipeline.training.daily_forecast import publish_bundle
    current = tmp_path / 'current.json'
    publish_bundle(bundle_payload(), current)
    original = current.read_bytes()
    for kind in ('missing', 'identity'):
        bad = bundle_payload()
        if kind == 'missing':
            bad['series'] = []
        else:
            bad['series'][0]['origin'] = 'OTHER'
        with pytest.raises(ValueError):
            publish_bundle(bad, current)
    assert current.read_bytes() == original


def test_new_week_is_published_and_old_week_is_still_available(tmp_path):
    from herb_price_pipeline.training.daily_forecast import publish_bundle
    current = tmp_path / 'current.json'
    first = publish_bundle(bundle_payload(), current)
    new = bundle_payload(data_as_of=date(2026, 11, 1))
    result = publish_bundle(new, current)
    assert result['status'] == 'published'
    assert first['issued_path'].exists()
    assert json.loads(current.read_text(encoding='utf-8'))['series'][0]['data_as_of'] == '2026-11-01'
