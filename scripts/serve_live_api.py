"""Serve the local site's continuously updated database on loopback only."""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
import uvicorn
from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.api.live_reads import LiveReads, PublicStats
from herb_price_pipeline.database.session import create_session_factory
from herb_price_pipeline.api.workspace import grant_admin, install
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


def mount_site(app, dist):
    def index():
        return FileResponse(dist / 'index.html', headers={'Cache-Control':'no-cache'})

    app.mount('/assets', StaticFiles(directory=dist / 'assets'), name='assets')
    for path in ('/', '/prices', '/data', '/mining', '/anomalies', '/prediction', '/comparison',
                 '/source-comparison', '/workspace', '/research', '/assistant'):
        app.add_api_route(path,index,methods=['GET'],include_in_schema=False)


def live_engine(database):
    # Synchronous API calls can overlap on reused worker threads. A thread-local
    # SQLite pool can evict a connection while another request is reading it.
    return create_engine(
        'sqlite+pysqlite://',
        creator=lambda: sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, check_same_thread=False),
        poolclass=NullPool,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT / 'data/live/market.sqlite3')
    parser.add_argument('--port', type=int, default=8001)
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--grant-admin', metavar='USERNAME')
    args = parser.parse_args()
    database = args.database.resolve()
    if not database.is_file():
        parser.error(f'live database does not exist: {database}')
    workspace = args.workspace or database.parent.parent / 'workspace'
    if args.grant_admin:
        grant_admin(workspace, args.grant_admin)
        print('已授权，请重新登录')
        return
    os.environ.setdefault('HERB_PREDICTION_BUNDLE', str(ROOT / 'data/forecasts/current.json'))
    os.environ.setdefault('HERB_MINING_BUNDLE', str(ROOT / 'data/mining/current.json'))
    os.environ.setdefault('HERB_RESEARCH_LAB', str(ROOT / 'config/research_lab.json'))
    engine = live_engine(database)
    application = create_app(create_session_factory(engine))
    install(application, workspace, data_root=database.parent.parent, allow_collection=(
        database == ROOT / 'data/live/market.sqlite3' and workspace == ROOT / 'data/workspace'))
    application.state.application_owned_engine = engine
    application.state.public_alerts = PublicStats(database)
    application.state.report_stats = PublicStats(database, entries=64)
    application.add_middleware(
        # Keep SQLite scans and Python row conversion from competing across too
        # many worker threads. Reusable responses do not consume these slots.
        LiveReads, workers=2, database=database, publication=application.state.data_root / 'insights/current.json',
        prediction=os.environ['HERB_PREDICTION_BUNDLE'],
        mining=os.environ['HERB_MINING_BUNDLE'], lab=os.environ['HERB_RESEARCH_LAB'],
    )
    dist = ROOT / 'web/dist'
    if (dist / 'index.html').is_file():
        mount_site(application,dist)
    uvicorn.run(application, host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
