"""One local entry point for daily collection, site import and frozen-model inference."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from herb_price_pipeline.daily_market import run_daily_update
from herb_price_pipeline.runtime_lock import file_lock
from herb_price_pipeline.storage import _atomic_write


def main() -> int:
    state = ROOT / 'data/daily_market'
    current = ROOT / 'data/forecasts/current.json'
    receipt = state / 'forecast_refresh.json'
    result = {'started_at': datetime.now(timezone.utc).isoformat()}
    # A separate lock holds the entire pipeline, including model publication.
    with file_lock(state / 'pipeline.lock'):
        collection = run_daily_update(
            database=ROOT / 'data/live/market.sqlite3', data_root=ROOT / 'data',
            state_root=state, project_root=ROOT,
            progress=lambda event: print(json.dumps(event, ensure_ascii=False), flush=True),
        )
        result['collection'] = collection
        exit_code = collection['exit_code']
        if exit_code == 0 and collection.get('price_run_ids'):
            run_ids = collection['price_run_ids']
            previous = json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else {}
            digest = hashlib.sha256(current.read_bytes()).hexdigest() if current.exists() else None
            if previous.get('price_run_ids') == run_ids and digest and previous.get('current_sha256') == digest:
                result['forecast'] = {'status': 'already_refreshed', 'current_path': str(current)}
            else:
                command = [sys.executable, '-B', '-X', 'utf8', str(ROOT / 'scripts/refresh_daily_forecast.py')]
                for run_id in run_ids:
                    command.extend(['--price-run-id', run_id])
                environment = dict(os.environ)
                environment['PYTHONPATH'] = os.pathsep.join([
                    str(ROOT / '.codex-tmp/lstm-runtime-local'), str(ROOT / 'src'),
                ])
                forecast = subprocess.run(command, cwd=ROOT, env=environment, text=True,
                                          encoding='utf-8', capture_output=True, check=False)
                print(forecast.stdout, end='', flush=True)
                if forecast.returncode:
                    print(forecast.stderr, file=sys.stderr, end='', flush=True)
                    result['forecast'] = {'status': 'failed', 'previous_result_preserved': current.exists()}
                    exit_code = forecast.returncode
                else:
                    result['forecast'] = json.loads(forecast.stdout.strip().splitlines()[-1])
                    record = {'price_run_ids': run_ids,
                              'current_sha256': hashlib.sha256(current.read_bytes()).hexdigest(),
                              'forecast': result['forecast']}
                    _atomic_write(receipt, (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
        else:
            result['forecast'] = {'status': 'skipped_incomplete_collection'}
        if collection['exit_code'] == 0 and collection.get('price_run_ids'):
            mining = subprocess.run([sys.executable, '-B', '-X', 'utf8', 'scripts/run_price_mining.py', '--refresh'],
                                    cwd=ROOT, text=True, encoding='utf-8', capture_output=True)
            if mining.returncode:
                print(mining.stderr, file=sys.stderr, flush=True)
                result['mining'] = {'status': 'failed', 'previous_result_preserved': (ROOT / 'data/mining/current.json').exists()}
                exit_code = exit_code or mining.returncode
            else:
                result['mining'] = json.loads(mining.stdout.strip().splitlines()[-1])
                monthly = subprocess.run([sys.executable,'-B','-X','utf8','scripts/build_insights.py'],
                                         cwd=ROOT,text=True,encoding='utf-8',capture_output=True)
                if monthly.returncode:
                    print(monthly.stderr,file=sys.stderr,flush=True)
                    result['monthly'] = {'status':'failed','previous_result_preserved':(ROOT/'data/insights/current.json').exists()}
                    exit_code = exit_code or monthly.returncode
                else:
                    result['monthly'] = json.loads(monthly.stdout.strip().splitlines()[-1])
        result['finished_at'] = datetime.now(timezone.utc).isoformat()
        result['exit_code'] = exit_code
        _atomic_write(state / 'pipeline_latest.json',
                      (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
