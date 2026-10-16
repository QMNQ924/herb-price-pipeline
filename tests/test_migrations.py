from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


EXPECTED_TABLES = {
    "data_source",
    "herb",
    "market",
    "region",
    "herb_specification",
    "price_series",
    "ingest_run",
    "raw_artifact",
    "price_observation",
    "price_revision",
    "series_quality",
    "herb_display_config",
    "prediction_run",
    "price_prediction",
}


def test_migrations_upgrade_and_downgrade_empty_database(
    tmp_path: Path, monkeypatch
) -> None:
    database_path = tmp_path / "migration.sqlite3"
    database_url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))

    command.upgrade(config, "head")

    engine = create_engine(database_url)
    assert EXPECTED_TABLES | {"alembic_version"} == set(
        inspect(engine).get_table_names()
    )

    command.downgrade(config, "base")

    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
