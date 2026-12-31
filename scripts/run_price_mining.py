"""Freeze a public-primary-series snapshot and mine monthly price behaviour."""
import argparse
from datetime import date, datetime, timezone, timedelta
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sqlite3
from contextlib import closing


PROJECT = Path(__file__).resolve().parents[1]
PACKAGES = ('numpy', 'pandas', 'scipy', 'scikit-learn', 'mlxtend', 'joblib',
            'threadpoolctl', 'fastapi', 'pydantic', 'pydantic_core', 'sqlalchemy')
SELECTED_QUERY = '''
SELECT s.series_code AS series_id, s.id AS api_series_id, h.id AS herb_id,
       d.code AS source, h.name AS herb, m.name AS market, r.name AS origin,
       sp.name AS specification, COALESCE(s.source_unit,'') AS unit, s.unit_status
FROM herb_display_config c
JOIN herb h ON h.id=c.herb_id
JOIN price_series s ON s.id=c.primary_series_id AND s.herb_id=h.id
JOIN data_source d ON d.id=s.source_id
JOIN market m ON m.id=s.market_id
JOIN region r ON r.id=s.origin_region_id
JOIN herb_specification sp ON sp.id=s.specification_id
WHERE c.public_visible=1 AND h.enabled=1 AND s.enabled=1
      AND d.enabled=1 AND m.enabled=1 AND sp.herb_id=h.id
ORDER BY s.series_code
'''
DAILY_QUERY = '''
SELECT s.series_code AS series_id, d.code AS source, h.name AS herb,
       m.name AS market, r.name AS origin, sp.name AS specification,
       COALESCE(p.source_unit,'') AS unit, p.unit_status,
       p.quote_date, p.source_price AS price
FROM price_observation p
JOIN price_series s ON s.id=p.series_id
JOIN herb_display_config c ON c.primary_series_id=s.id AND c.herb_id=s.herb_id
JOIN herb h ON h.id=s.herb_id
JOIN data_source d ON d.id=s.source_id
JOIN market m ON m.id=s.market_id
JOIN region r ON r.id=s.origin_region_id
JOIN herb_specification sp ON sp.id=s.specification_id
WHERE c.public_visible=1 AND h.enabled=1 AND s.enabled=1
      AND d.enabled=1 AND m.enabled=1 AND sp.herb_id=h.id
      AND p.quote_date BETWEEN '2020-01-01' AND ?
ORDER BY s.series_code, p.quote_date
'''


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    Path(path).write_text(text + '\n', encoding='utf-8')


def write_csv(frame, path):
    frame.to_csv(path, index=False, encoding='utf-8-sig', float_format='%.17g', lineterminator='\n')


def source_hashes():
    paths = sorted((PROJECT / 'src/herb_price_pipeline').rglob('*.py'))
    paths += [Path(__file__).resolve(), PROJECT / 'pyproject.toml', PROJECT / 'requirements.lock']
    return {p.relative_to(PROJECT).as_posix(): file_hash(p) for p in paths}


def runtime_versions():
    return {'python': platform.python_version(), 'system': platform.system(),
            'machine': platform.machine(), 'packages': {name: version(name) for name in PACKAGES}}


def verify_reference(path, database, as_of, code_hashes, runtime):
    reference = json.loads(Path(path).read_text(encoding='utf-8'))
    expected = {'status': 'complete', 'as_of': as_of, 'code_sha256': code_hashes,
                'runtime': runtime, 'source_snapshot_sha256': file_hash(database)}
    for field, value in expected.items():
        if reference.get(field) != value:
            raise ValueError(f'reproduction mismatch: {field}')


def load_snapshot(snapshot, as_of):
    import pandas as pd
    from herb_price_pipeline.training.monthly_baseline import IDENTITY
    with sqlite3.connect(snapshot.as_uri() + '?mode=ro', uri=True) as connection:
        connection.execute('PRAGMA query_only=ON')
        if connection.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('invalid SQLite snapshot')
        selected = pd.read_sql_query(SELECTED_QUERY, connection)
        expected = connection.execute('SELECT count(*) FROM herb_display_config WHERE public_visible=1').fetchone()[0]
        if len(selected) != expected:
            raise ValueError('invalid public primary series configuration')
        daily = pd.read_sql_query(DAILY_QUERY, connection, params=(as_of,))
        references = pd.read_sql_query('''SELECT DISTINCT a.id,a.relative_path,a.sha256
            FROM raw_artifact a JOIN price_observation p ON p.raw_artifact_id=a.id
            JOIN herb_display_config c ON c.primary_series_id=p.series_id
            WHERE c.public_visible=1 AND p.quote_date BETWEEN '2020-01-01' AND ? ORDER BY a.id''',
            connection, params=(as_of,))
    if selected.empty or selected.herb_id.duplicated().any() or selected.series_id.duplicated().any():
        raise ValueError('expected one public primary series per herb')
    if set(daily.series_id) != set(selected.series_id):
        raise ValueError('a selected series has no prices in the research range')
    identities = daily[IDENTITY].fillna('').drop_duplicates()
    comparison = selected[IDENTITY].fillna('')
    if not identities.sort_values('series_id').reset_index(drop=True).equals(
            comparison.sort_values('series_id').reset_index(drop=True)):
        raise ValueError('daily price identity differs from selected series')
    return daily, selected, references


def run(database, as_of, output, verify_manifest=None):
    output = Path(output).resolve()
    # Never touch an existing directory, including a previously failed batch.
    if output.exists():
        raise FileExistsError(output)
    as_of = date.fromisoformat(as_of).isoformat()
    database = Path(database).resolve()
    code = source_hashes()
    runtime = runtime_versions()
    if verify_manifest:
        verify_reference(verify_manifest, database, as_of, code, runtime)
    output.mkdir(parents=True, exist_ok=False)
    manifest = {'status': 'running', 'as_of': as_of,
                'created_at': datetime.now(timezone.utc).isoformat(),
                'code_sha256': code, 'runtime': runtime}
    write_json(output / 'manifest.json', manifest)
    try:
        snapshot = output / 'source.sqlite3'
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as source:
            with sqlite3.connect(snapshot) as destination:
                source.backup(destination)
        snapshot_hash = file_hash(snapshot)
        manifest['source_snapshot_sha256'] = snapshot_hash
        from herb_price_pipeline.analysis import price_mining
        from herb_price_pipeline.training.monthly_baseline import aggregate_monthly
        expected_module = PROJECT / 'src/herb_price_pipeline/analysis/price_mining.py'
        if Path(price_mining.__file__).resolve() != expected_module.resolve():
            raise ValueError('imported mining source differs from the running script tree')
        if source_hashes() != code:
            raise ValueError('source changed during import')
        daily, selected, raw = load_snapshot(snapshot, as_of)
        monthly = aggregate_monthly(daily, as_of)
        result = price_mining.analyze_monthly(monthly, selected)
        for name, table in {'daily_prices': daily, 'selected_series': selected,
                            'monthly_prices': monthly, 'raw_references': raw, **result['tables']}.items():
            if not name.replace('_', '').isalnum():
                raise ValueError('invalid output table name')
            write_csv(table, output / f'{name}.csv')
        bundle = dict(result['bundle'], batch_id=f'mining-{as_of.replace("-", "")}-{snapshot_hash[:12]}',
                      as_of=as_of, data_as_of=str(daily.quote_date.max()))
        write_json(output / 'analysis.json', bundle)
        write_json(output / 'model.json', result['model'])
        write_json(output / 'protocol.json', {
            'schema_version': bundle['schema_version'], 'method': bundle['method'],
            'discovery_period': bundle['discovery_period'], 'later_period': bundle['later_period'],
            'historical_availability': 'unverified_retrospective_current_revision_snapshot',
            'selected_mapping': 'frozen current public primary series; no cross-series stitching',
            'rule_meaning': 'same-calendar-month co-occurrence, not lead-lag prediction',
            'raw_evidence': 'database artifact references retained; raw file bytes not re-audited in this run',
        })
        (output / 'requirements-mining.lock').write_text(''.join(
            f'{name}=={value}\n' for name, value in sorted(runtime['packages'].items())), encoding='utf-8')
        for name in code:
            target = output / 'code' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((PROJECT / name).read_bytes())
        if source_hashes() != code or file_hash(snapshot) != snapshot_hash:
            raise ValueError('source or frozen input changed during the run')
        manifest.update(status='complete', daily_rows=len(daily), selected_series=len(selected),
                        included_series=sum(row['included'] for row in bundle['coverage']),
                        rule_count=len(bundle['rules']), raw_reference_count=len(raw),
                        artifacts_sha256={p.relative_to(output).as_posix(): file_hash(p)
                            for p in sorted(output.rglob('*')) if p.is_file() and p.name != 'manifest.json'})
        write_json(output / 'manifest.json', manifest)
        return manifest
    except Exception as error:
        manifest.update(status='failed', error_type=type(error).__name__, error=str(error))
        write_json(output / 'manifest.json', manifest)
        raise


def refresh(database, directory):
    """Publish only audited results. Recompute when closed months or identities change."""
    from herb_price_pipeline.runtime_lock import file_lock
    from herb_price_pipeline.storage import _atomic_write
    from herb_price_pipeline.api.mining import MiningBundle, _matching_public_mapping
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from scripts.verify_price_mining import audit
    if not __debug__:
        raise RuntimeError('auditing requires assertions')
    current = directory / 'current.json'
    receipt = directory / 'published.json'
    uri = database.resolve().as_uri() + '?mode=ro'
    with file_lock(directory / 'refresh.lock'):
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute('BEGIN')
            as_of = db.execute('SELECT max(quote_date) FROM price_observation').fetchone()[0]
            month = date.fromisoformat(as_of).replace(day=1).isoformat()
            digest = hashlib.sha256(month.encode())
            rows = db.execute(SELECTED_QUERY).fetchall()
            if not rows or len(rows) != db.execute('SELECT count(*) FROM herb_display_config WHERE public_visible=1').fetchone()[0]:
                raise ValueError('invalid public primary series configuration')
            digest.update(repr(rows).encode())
            closed_end = (date.fromisoformat(month) - timedelta(days=1)).isoformat()
            for row in db.execute(DAILY_QUERY, (closed_end,)):
                digest.update(repr(row).encode())
        if current.exists() and receipt.exists():
            previous = json.loads(receipt.read_text(encoding='utf-8'))
            if previous.get('input') == digest.hexdigest() and previous.get('sha256') == file_hash(current):
                return dict(previous, status='unchanged')
        output = directory / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        manifest = run(database, as_of, output)
        audit(output, output / 'verification.json')
        content = (output / 'analysis.json').read_bytes()
        bundle = MiningBundle.model_validate_json(content)
        engine = create_engine('sqlite://', creator=lambda: sqlite3.connect(uri, uri=True))
        try:
            with Session(engine) as session:
                if not _matching_public_mapping(session, bundle):
                    raise ValueError('public primary series changed before publication')
        finally:
            engine.dispose()
        record = dict(status='published', batch=output.name, as_of=as_of, input=digest.hexdigest(),
                      sha256=hashlib.sha256(content).hexdigest(), included=manifest['included_series'],
                      rules=manifest['rule_count'])
        _atomic_write(current, content)
        _atomic_write(receipt, json.dumps(record).encode())
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=Path('data/live/market.sqlite3'))
    parser.add_argument('--as-of')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--verify-manifest', type=Path)
    args = parser.parse_args()
    if args.refresh:
        if args.as_of or args.verify_manifest:
            parser.error('--refresh uses the latest observation')
        import sys
        sys.path[:0] = [str(PROJECT), str(PROJECT / 'src')]
        print(json.dumps(refresh(args.database, args.output or PROJECT / 'data/mining')))
        return
    if not args.as_of or not args.output:
        parser.error('--as-of and --output are required for a frozen batch')
    metadata = run(args.database, args.as_of, args.output, args.verify_manifest)
    print(json.dumps({key: metadata[key] for key in ['status', 'daily_rows', 'selected_series', 'included_series', 'rule_count']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
