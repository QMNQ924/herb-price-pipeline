from datetime import date
import json

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training.forecast_export import (
    latest_windows, prepare_inputs, read_verified, write_new_bundle,
)


def weekly_rows():
    dates = pd.date_range('2026-08-16', periods=12, freq='W-SUN')
    return pd.DataFrame({
        'series_id': ['zyctd-a'] * 12, 'herb': ['党参'] * 12,
        'market': ['安国药市'] * 12, 'origin': ['甘肃'] * 12,
        'specification': ['中条'] * 12, 'week_end': dates,
        'price_close': np.arange(40, 52, dtype=float),
        'target_price_1w': [999.0] * 11 + [np.nan],
        'temperature': [np.nan] * 11 + [22.0],
    })


def test_inference_uses_latest_unlabeled_window_and_never_future_targets():
    frame = weekly_rows()
    windows, skipped = latest_windows(frame, date(2026, 11, 5))
    assert skipped == []
    assert len(windows) == 1
    assert windows[0].iloc[-1].week_end == pd.Timestamp('2026-11-01')
    frame['target_price_1w'] = -123456.0
    again, _ = latest_windows(frame, date(2026, 11, 5))
    np.testing.assert_array_equal(windows[0].price_close, again[0].price_close)


def test_sunday_is_not_a_completed_week_until_the_next_local_day():
    frame = weekly_rows()
    windows, skipped = latest_windows(frame, date(2026, 11, 1))
    assert windows == []
    assert skipped == ['zyctd-a']
    windows, skipped = latest_windows(frame, date(2026, 11, 2))
    assert skipped == []
    assert windows[0].iloc[-1].week_end == pd.Timestamp('2026-11-01')


def test_latest_window_does_not_bridge_gaps_or_fall_back_to_an_old_window():
    frame = weekly_rows()
    frame.loc[11, 'week_end'] = pd.Timestamp('2026-11-08')
    windows, skipped = latest_windows(frame, date(2026, 11, 10))
    assert windows == []
    assert skipped == ['zyctd-a']


@pytest.mark.parametrize('mutation', ['identity', 'duplicate', 'negative'])
def test_bad_series_is_rejected(mutation):
    frame = weekly_rows()
    if mutation == 'identity':
        frame.loc[0, 'specification'] = '小条'
    elif mutation == 'duplicate':
        frame.loc[0, 'week_end'] = frame.loc[1, 'week_end']
    else:
        frame.loc[0, 'price_close'] = -1
    with pytest.raises(ValueError):
        latest_windows(frame, date(2026, 11, 5))


def test_saved_scaling_and_weather_masks_are_used_without_refitting():
    manifest = {'scaling': {
        'price': {'center': [0, 0], 'scale': [2, 1]},
        'weather_features': ['temperature'],
        'weather': {'center': [20], 'scale': [2]},
    }}
    values, complete = prepare_inputs([weekly_rows()], manifest, 'lstm_price_weather')
    assert values.shape == (1, 12, 4)
    assert values.dtype == np.float32
    np.testing.assert_allclose(values[0, -1], [np.log(51) / 2, 0, 1, 0])
    np.testing.assert_array_equal(values[0, 0, 2:], [0, 1])
    assert complete == [False]


def test_hash_mismatch_prevents_loading_model_bytes(tmp_path):
    path = tmp_path / 'model.pt'
    path.write_bytes(b'changed checkpoint')
    with pytest.raises(ValueError, match='SHA-256'):
        read_verified(path, '0' * 64)


def test_issued_bundle_cannot_be_overwritten(tmp_path):
    path = tmp_path / 'issued.json'
    write_new_bundle(path, {'schema_version': 1})
    with pytest.raises(FileExistsError):
        write_new_bundle(path, {'schema_version': 2})
    assert json.loads(path.read_text()) == {'schema_version': 1}


@pytest.mark.parametrize("model_name", ["lstm_price", "lstm_price_weather"])
def test_batched_windows_match_legacy_input_contract_for_unsorted_series(model_name):
    from herb_price_pipeline.training.forecast_export import _batch_inputs, _window_indices

    first = weekly_rows()
    second = first.assign(series_id='zyctd-b', price_close=first.price_close + 3, temperature=17.)
    short = first.assign(series_id='zyctd-c').iloc[1:]
    future = first.assign(series_id='zyctd-d', week_end=first.week_end + pd.Timedelta(weeks=26))
    frame = pd.concat([second, short, first, future]).sample(frac=1, random_state=9)
    positions, skipped = _window_indices(frame, date(2026, 11, 4))
    assert skipped == ['zyctd-c', 'zyctd-d']
    for indices, expected in zip(positions, [first, second], strict=True):
        pd.testing.assert_frame_equal(frame.iloc[indices], expected)
    manifest = {'scaling': {
        'price': {'center': [1, 0], 'scale': [2, 1]},
        'weather_features': ['temperature'],
        'weather': {'center': [20], 'scale': [2]},
    }}
    actual, flags = _batch_inputs(frame, positions, manifest, model_name)
    expected, expected_flags = prepare_inputs([first, second], manifest, model_name)
    np.testing.assert_array_equal(actual, expected)
    assert flags == expected_flags


def test_change_in_future_identity_cannot_hide_behind_window_cutoff():
    first = weekly_rows()
    future = first.iloc[[-1]].assign(week_end=pd.Timestamp('2026-11-08'), origin='其他')
    with pytest.raises(ValueError, match='identity changed'):
        latest_windows(pd.concat([first, future]), date(2026, 11, 4))


def test_window_cutoff_preserves_local_calendar_dates():
    frame = weekly_rows()
    frame['week_end'] = frame.week_end.dt.tz_localize('Asia/Shanghai')
    windows, skipped = latest_windows(frame, date(2026, 11, 2))
    assert skipped == []
    pd.testing.assert_frame_equal(windows[0], frame)
