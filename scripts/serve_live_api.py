"""Serve the local site's continuously updated database on loopback only."""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from sqlalchemy import create_engine
import uvicorn
from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.database.session import create_session_factory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT / 'data/live/market.sqlite3')
    parser.add_argument('--port', type=int, default=8001)
    args = parser.parse_args()
    database = args.database.resolve()
    if not database.is_file():
        parser.error(f'live database does not exist: {database}')
    os.environ.setdefault('HERB_PREDICTION_BUNDLE', str(ROOT / 'data/forecasts/current.json'))
    engine = create_engine(
        'sqlite+pysqlite://',
        creator=lambda: sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, check_same_thread=False),
        pool_pre_ping=True,
    )
    application = create_app(create_session_factory(engine))
    application.state.application_owned_engine = engine
    uvicorn.run(application, host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
