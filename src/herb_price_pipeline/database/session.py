from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from herb_price_pipeline.database.settings import DatabaseSettings


def create_database_engine(settings: DatabaseSettings) -> Engine:
    return create_engine(settings.url, pool_pre_ping=True, pool_recycle=1800)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
