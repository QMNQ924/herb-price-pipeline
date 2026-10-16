from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from herb_price_pipeline.database.session import (
    create_database_engine,
    create_session_factory,
)
from herb_price_pipeline.database.settings import DatabaseSettings


def get_db_session(request: Request) -> Generator[Session, None, None]:
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        with request.app.state.session_factory_lock:
            session_factory = getattr(request.app.state, "session_factory", None)
            if session_factory is None:
                settings = DatabaseSettings.from_env()
                engine = create_database_engine(settings)
                session_factory = create_session_factory(engine)
                request.app.state.application_owned_engine = engine
                request.app.state.session_factory = session_factory

    session = session_factory()
    try:
        yield session
    finally:
        session.close()
