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
from herb_price_pipeline.api.live_reads import LiveReads
from herb_price_pipeline.database.session import create_session_factory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT / 'data/live/market.sqlite3')
    parser.add_argument('--port', type=int, default=8001)
    parser.add_argument('--local-research', action='store_true',
                        help='Enable read-only research and mining endpoints on loopback')
    args = parser.parse_args()
    database = args.database.resolve()
    if not database.is_file():
        parser.error(f'live database does not exist: {database}')
    os.environ.setdefault('HERB_PREDICTION_BUNDLE', str(ROOT / 'data/forecasts/current.json'))
    if args.local_research:
        os.environ.setdefault('HERB_MINING_BUNDLE', str(ROOT / 'data/mining/current.json'))
        os.environ.setdefault('HERB_RESEARCH_LAB', str(ROOT / 'config/research_lab.json'))
    engine = create_engine(
        'sqlite+pysqlite://',
        creator=lambda: sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, check_same_thread=False),
        # Concurrent worker threads must never evict an in-use SQLite connection.
        poolclass=NullPool,
    )
    application = create_app(create_session_factory(engine), local_research=args.local_research)
    application.state.application_owned_engine = engine
    application.add_middleware(
        LiveReads, workers=2, database=database, publication=ROOT / 'data/insights/current.json',
        prediction=os.environ['HERB_PREDICTION_BUNDLE'],
        mining=os.getenv('HERB_MINING_BUNDLE'), lab=os.getenv('HERB_RESEARCH_LAB'),
    )
    uvicorn.run(application, host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
