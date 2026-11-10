"""Refresh frozen-model inference from new audited collection batches."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from herb_price_pipeline.api.prediction_bundle import PredictionBundle
from herb_price_pipeline.runtime_lock import file_lock
from herb_price_pipeline.storage import _atomic_write
from herb_price_pipeline.training.forecast_export import build_bundle, read_verified, write_new_bundle


def publish_bundle(payload: dict, current: Path) -> dict:
    """Keep issued artifacts immutable and atomically switch the serving copy."""
    with file_lock(current.with_suffix('.publish.lock')):
        return _publish_locked(payload, current)


def _publish_locked(payload: dict, current: Path) -> dict:
    candidate = PredictionBundle.model_validate_json(json.dumps(payload, allow_nan=False))
    if not candidate.series:
        raise ValueError('cannot publish an empty forecast')
    if current.exists():
        previous = PredictionBundle.model_validate_json(current.read_bytes())
        if (candidate.model_version != previous.model_version
                or candidate.provenance.model_sha256 != previous.provenance.model_sha256):
            raise ValueError('automatic refresh requires the same frozen model')
        old = {entry.series_code: entry for entry in previous.series}
        new = {entry.series_code: entry for entry in candidate.series}
        if not old.keys() <= new.keys():
            raise ValueError('new forecast is missing previously published series')
        dimensions = ('source', 'herb', 'market', 'origin', 'specification', 'unit_status')
        for code, entry in old.items():
            replacement = new[code]
            if any(getattr(entry, key) != getattr(replacement, key) for key in dimensions):
                raise ValueError(f'forecast identity changed: {code}')
            if replacement.data_as_of < entry.data_as_of:
                raise ValueError(f'new forecast is older: {code}')
        if old == new:
            return {'status': 'unchanged', 'current_path': current}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    issued = current.parent / 'issued' / f'{stamp}-{uuid4().hex[:8]}.json'
    write_new_bundle(issued, payload)
    _atomic_write(current, issued.read_bytes())
    return {'status': 'published', 'current_path': current, 'issued_path': issued}


def refresh_forecast(root: Path, price_run_ids: tuple[str, ...], model_dir: Path, current: Path) -> dict:
    from herb_price_pipeline.features.builder import build_weekly_feature_batch

    model = json.loads((model_dir / 'manifest.json').read_text(encoding='utf-8-sig'))
    trained_manifest = Path(model['feature_path']).with_name('manifest.json')
    original = json.loads(read_verified(trained_manifest, model['feature_manifest_sha256']))
    configs = {}
    for item in original['inputs']:
        if item['role'] not in ('production_areas', 'production_statistics', 'policy_events', 'supply_signals'):
            continue
        path = (root / item['path']).resolve()
        if item['path_base'] != 'project_root' or not path.is_relative_to(root.resolve()):
            raise ValueError('external input must stay within the project')
        read_verified(path, item['sha256'])
        configs[item['role']] = path
    feature = build_weekly_feature_batch(
        data_root=root / 'data', weather_run_id=original['weather_run_id'],
        price_run_ids=price_run_ids, areas_path=configs['production_areas'],
        production_stats_path=configs['production_statistics'],
        policy_events_path=configs['policy_events'], supply_signals_path=configs['supply_signals'],
        output_root=root / 'data/features', purpose='inference',
    )
    payload, skipped = build_bundle(model_dir, project_root=root, features=feature.csv_path)
    if skipped:
        raise ValueError(f'incomplete weekly windows; keeping previous forecast: {skipped}')
    result = publish_bundle(payload, current)
    return {**result, 'feature_path': feature.csv_path, 'series_count': len(payload['series']),
            'data_as_of': sorted({entry['data_as_of'] for entry in payload['series']}),
            'weather_run_id': original['weather_run_id']}


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[3]
    parser.add_argument('--price-run-id', action='append', required=True)
    parser.add_argument('--model-dir', type=Path, default=root / 'data/models/20261104T080245193771Z')
    parser.add_argument('--current', type=Path, default=root / 'data/forecasts/current.json')
    args = parser.parse_args()
    result = refresh_forecast(root, tuple(args.price_run_id), args.model_dir.resolve(), args.current.resolve())
    print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
