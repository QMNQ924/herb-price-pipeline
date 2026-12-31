"""Export actual one-week inference from a frozen, audited LSTM checkpoint."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd

from herb_price_pipeline.training.dataset import IDENTITIES, load_dataset


MODEL_LABELS = {'lstm_price': 'LSTM（价格）', 'lstm_price_weather': 'LSTM（价格＋天气）'}
LOCAL_TIMEZONE = timezone(timedelta(hours=8))


def read_verified(path: Path, expected: str) -> bytes:
    content = path.read_bytes()
    if sha256(content).hexdigest() != expected:
        raise ValueError(f'SHA-256 mismatch: {path.name}')
    return content


def latest_windows(frame: pd.DataFrame, today: date, length: int = 12):
    """Use the last complete calendar week; a missing future label is normal."""
    positions, skipped = _window_indices(frame, today, length)
    return [frame.iloc[index] for index in positions], skipped


def _window_indices(frame: pd.DataFrame, today: date, length: int = 12):
    """Find the last window per series without materializing whole feature rows."""
    if length < 1:
        raise ValueError('window length must be positive')
    if frame.duplicated(['series_id', 'week_end']).any():
        raise ValueError('duplicate series/week')
    prices = frame.price_close.to_numpy(dtype=float)
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError('prices must be finite and positive')
    dimensions = frame.groupby('series_id', observed=True)[list(IDENTITIES[1:])].nunique(dropna=False)
    changed = dimensions.ne(1).any(axis=1)
    if changed.any():
        raise ValueError(f'series identity changed: {changed.idxmax()}')

    # Sunday itself is still in progress at the daily evening collection time.
    codes, labels = pd.factorize(frame.series_id, sort=True)
    week_end = frame.week_end
    if week_end.dt.tz is not None:
        week_end = week_end.dt.tz_localize(None)
    dates = week_end.to_numpy(dtype='datetime64[D]')
    candidates = np.flatnonzero((codes >= 0) & (dates < np.datetime64(today)))
    order = candidates[np.lexsort((dates[candidates], codes[candidates]))]
    counts = np.bincount(codes[order], minlength=len(labels))
    valid = counts >= length
    ends = counts.cumsum()[valid]
    positions = order[ends[:, None] - np.arange(length, 0, -1)]
    selected = dates[positions]
    # The Unix epoch was a Thursday. A Sunday endpoint and seven-day
    # differences guarantee every member is a Sunday, without bridging gaps.
    complete = ((selected[:, -1].astype(np.int64) % 7 == 3)
                & (np.diff(selected) == np.timedelta64(7, 'D')).all(axis=1))
    valid[np.flatnonzero(valid)] = complete
    return positions[complete], labels[~valid].astype(str).tolist()


def _scale(values: np.ndarray, stats: dict) -> np.ndarray:
    center, scale = (np.asarray(stats[key], dtype=float) for key in ('center', 'scale'))
    if (center.shape != (values.shape[-1],) or scale.shape != center.shape
            or not np.isfinite(center).all() or not np.isfinite(scale).all() or (scale <= 0).any()):
        raise ValueError('invalid saved standardization parameters')
    return (values - center) / scale


def prepare_inputs(windows: list[pd.DataFrame], manifest: dict, model_name: str):
    price = np.stack([window.price_close.to_numpy(dtype=float) for window in windows])
    weather = None
    if model_name == 'lstm_price_weather':
        columns = manifest['scaling']['weather_features']
        weather = np.stack([window[columns].to_numpy(dtype=float) for window in windows])
    return _scaled_inputs(price, weather, manifest)


def _batch_inputs(frame: pd.DataFrame, positions: np.ndarray, manifest: dict, model_name: str):
    price = frame.price_close.to_numpy(dtype=float)[positions]
    weather = None
    if model_name == 'lstm_price_weather':
        columns = manifest['scaling']['weather_features']
        weather = np.stack([frame[c].to_numpy(dtype=float)[positions] for c in columns], axis=-1)
    return _scaled_inputs(price, weather, manifest)


def _scaled_inputs(price: np.ndarray, weather: np.ndarray | None, manifest: dict):
    current = price[:, -1]
    values = _scale(np.stack([np.log(price), np.log(price / current[:, None])], axis=-1),
                    manifest['scaling']['price'])
    complete = [False] * len(price)
    if weather is not None:
        if np.isinf(weather).any():
            raise ValueError('infinite weather input')
        missing = np.isnan(weather)
        scaled_weather = _scale(weather, manifest['scaling']['weather'])
        scaled_weather[missing] = 0
        values = np.concatenate([values, scaled_weather, missing], axis=-1)
        complete = np.isfinite(weather).all(axis=(1, 2)).tolist()
    if not np.isfinite(values).all():
        raise ValueError('non-finite inference input')
    return values.astype(np.float32), complete


def _price(value: float) -> str:
    number = Decimal(str(value))
    if not number.is_finite() or number <= 0:
        raise ValueError('inference price must be finite and positive')
    rounded = number.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    if rounded <= 0:
        raise ValueError('price below supported precision')
    return format(rounded, '.4f')


def source_identities(feature_manifest: dict, project_root: Path) -> dict:
    """Recover source/unit evidence from the hash-verified feature inputs."""
    identities = {}
    columns = ['source', 'series_id', 'herb', 'market', 'origin', 'specification', 'unit', 'unit_status']
    project_root = project_root.resolve()
    for item in feature_manifest['inputs']:
        if item['role'] != 'price_csv':
            continue
        path = (project_root / item['path']).resolve()
        if item['path_base'] != 'project_root' or not path.is_relative_to(project_root):
            raise ValueError('unsupported price evidence location')
        content = read_verified(path, item['sha256'])
        rows = pd.read_csv(BytesIO(content), usecols=columns, dtype=str, keep_default_na=False).drop_duplicates()
        for row in rows.to_dict('records'):
            code = row.pop('series_id')
            # This website currently has no physical-unit contract. Do not imply
            # comparability for future verified/converted units without extending it.
            if row['unit_status'] != 'unknown' or row['unit']:
                raise ValueError(f'unsupported source unit: {code}')
            row.pop('unit')
            if code in identities and identities[code] != row:
                raise ValueError(f'source identity changed: {code}')
            identities[code] = row
    return identities


def _infer(manifest: dict, model_name: str, checkpoint: bytes, values: np.ndarray, current):
    import torch

    torch.set_num_threads(1)
    channels = manifest['models'][model_name]['input_channels']
    hidden = manifest['training']['hidden']
    if channels != values.shape[-1] or hidden != 24:
        raise ValueError('unsupported LSTM architecture')

    # State names and forward pass match scripts/run_weekly_lstm.py.
    class PriceLSTM(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = torch.nn.LSTM(channels, hidden, batch_first=True)
            self.output = torch.nn.Linear(hidden, 1)

        def forward(self, features):
            _, (state, _) = self.lstm(features)
            return self.output(state[-1]).squeeze(-1)

    model = PriceLSTM()
    model.load_state_dict(torch.load(BytesIO(checkpoint), weights_only=True, map_location='cpu'))
    model.eval()
    with torch.inference_mode():
        log_return = model(torch.from_numpy(values)).numpy().astype(float)
    with np.errstate(over='raise', invalid='raise'):
        predicted = current * np.exp(log_return)
    if not np.isfinite(predicted).all() or (predicted <= 0).any():
        raise ValueError('invalid model output')
    return predicted


def build_bundle(model_dir: Path, *, project_root: Path, features: Path | None = None,
                 model_name: str = 'lstm_price_weather', generated_at: datetime | None = None):
    if model_name not in MODEL_LABELS:
        raise ValueError('unsupported forecast model')
    model_dir = model_dir.resolve()
    manifest = json.loads((model_dir / 'manifest.json').read_text(encoding='utf-8-sig'))
    if (manifest.get('window_weeks') != 12 or manifest.get('target') != 'target_price_1w'
            or manifest.get('model_target') != 'log(next_price / current_price)'):
        raise ValueError('unsupported model manifest')
    model_hash = manifest['artifacts'][f'{model_name}.pt']
    checkpoint = read_verified(model_dir / f'{model_name}.pt', model_hash)
    metrics = json.loads(read_verified(model_dir / 'metrics.json', manifest['artifacts']['metrics.json']))
    trained_data = load_dataset(Path(manifest['feature_path']))
    if (trained_data.csv_sha256 != manifest['feature_sha256']
            or trained_data.manifest_sha256 != manifest['feature_manifest_sha256']):
        raise ValueError('training feature SHA-256 mismatch')
    data = load_dataset(features, allow_inference=True) if features is not None else trained_data
    known = trained_data.frame[list(IDENTITIES)].drop_duplicates()
    current_ids = data.frame[list(IDENTITIES)].drop_duplicates()
    if len(current_ids.merge(known, on=list(IDENTITIES), how='inner')) != len(current_ids):
        raise ValueError('inference series identity not present in training data')
    issued = generated_at or datetime.now(timezone.utc)
    if issued.tzinfo is None:
        raise ValueError('generated_at requires a timezone')
    positions, skipped = _window_indices(data.frame, issued.astimezone(LOCAL_TIMEZONE).date())
    if not len(positions):
        raise ValueError('no complete inference windows')
    identities = source_identities(data.manifest, project_root)
    values, complete = _batch_inputs(data.frame, positions, manifest, model_name)
    prices = data.frame.price_close.to_numpy(dtype=float)[positions]
    dates = data.frame.week_end.to_numpy(dtype='datetime64[D]')[positions].astype(object)
    current = prices[:, -1]
    predicted = _infer(manifest, model_name, checkpoint, values, current)
    series = []
    latest_rows = data.frame.iloc[positions[:, -1]][list(IDENTITIES)].to_dict('records')
    for i, (latest, value, weather_complete) in enumerate(zip(latest_rows, predicted, complete, strict=True)):
        code = latest['series_id']
        context = identities.get(code)
        if context is None or any(context[key] != latest[key] for key in IDENTITIES[1:]):
            raise ValueError(f'price evidence identity mismatch: {code}')
        as_of = dates[i, -1]
        series.append({
            'series_code': code, **context, 'data_as_of': as_of.isoformat(),
            'baseline_price': _price(current[i]), 'weather_complete': weather_complete,
            'history': [{'date': day.isoformat(), 'price': _price(price)}
                        for day, price in zip(dates[i], prices[i], strict=True)],
            'points': [{'target_date': (as_of + timedelta(days=7)).isoformat(),
                        'predicted_price': _price(value), 'lower_price': None, 'upper_price': None}],
        })
    validation = metrics[model_name]['validation']['overall']
    baseline = metrics['naive']['validation']['overall']
    if validation['n'] != baseline['n'] or validation['naive_mae'] != baseline['mae']:
        raise ValueError('validation cohorts do not match')
    bundle = {
        'schema_version': 1, 'model_name': model_name, 'model_label': MODEL_LABELS[model_name],
        'model_version': manifest['run_id'], 'trained_at': None, 'generated_at': issued.isoformat(),
        'provenance': {'model_sha256': model_hash, 'feature_sha256': data.csv_sha256},
        'validation': {'sample_count': validation['n'], 'mae': validation['mae'],
                       'baseline_mae': baseline['mae'], 'changed_mae': validation['changed_mae'],
                       'baseline_changed_mae': baseline['changed_mae']},
        'series': series,
    }
    from herb_price_pipeline.api.prediction_bundle import PredictionBundle
    PredictionBundle.model_validate_json(json.dumps(bundle, allow_nan=False))
    return bundle, skipped


def write_new_bundle(path: Path, bundle: dict) -> None:
    """Never overwrite an issued forecast, including in repeat/concurrent runs."""
    content = json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(content)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--features', type=Path, help='optional newer audited weekly feature CSV')
    parser.add_argument('--project-root', type=Path, default=Path.cwd())
    parser.add_argument('--model', choices=sorted(MODEL_LABELS), default='lstm_price_weather')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists; issued predictions are immutable')
    bundle, skipped = build_bundle(args.model_dir, project_root=args.project_root,
                                   features=args.features, model_name=args.model)
    write_new_bundle(args.output, bundle)
    print(json.dumps({'output': str(args.output.resolve()), 'series_count': len(bundle['series']),
                      'generated_at': bundle['generated_at'], 'skipped_series': skipped}, ensure_ascii=False))
