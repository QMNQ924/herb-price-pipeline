from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, create_engine, event, inspect
from sqlalchemy.exc import IntegrityError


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


def _enable_sqlite_foreign_keys(dbapi_connection, connection_record) -> None:
    del connection_record
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture
def migrated_database(tmp_path: Path, monkeypatch):
    database_path = tmp_path / "migration.sqlite3"
    database_url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    command.upgrade(config, "head")
    engine = create_engine(database_url)
    event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    yield engine, config
    engine.dispose()


def test_migrations_upgrade_and_downgrade_empty_database(migrated_database) -> None:
    engine, config = migrated_database
    assert EXPECTED_TABLES | {"alembic_version"} == set(
        inspect(engine).get_table_names()
    )

    command.downgrade(config, "base")

    assert set(inspect(engine).get_table_names()) == {"alembic_version"}


def test_migration_creates_display_config_constraints(migrated_database) -> None:
    engine, _ = migrated_database
    inspector = inspect(engine)

    foreign_keys = {
        tuple(foreign_key["constrained_columns"]): (
            foreign_key["referred_table"],
            (foreign_key.get("options") or {}).get("ondelete"),
        )
        for foreign_key in inspector.get_foreign_keys("herb_display_config")
    }
    assert foreign_keys == {
        ("herb_id",): ("herb", "CASCADE"),
        ("primary_series_id",): ("price_series", None),
    }
    unique_columns = {
        tuple(constraint["column_names"])
        for constraint in inspector.get_unique_constraints("herb_display_config")
    }
    assert ("primary_series_id",) in unique_columns


def test_migration_creates_prediction_run_status_check(migrated_database) -> None:
    engine, _ = migrated_database
    checks = {
        constraint["name"]: " ".join(constraint["sqltext"].split())
        for constraint in inspect(engine).get_check_constraints("prediction_run")
    }

    assert checks["ck_prediction_run_status"] == (
        "status IN ('draft','published','failed')"
    )


def test_migration_creates_prediction_constraints(migrated_database) -> None:
    engine, _ = migrated_database
    inspector = inspect(engine)

    foreign_keys = {
        tuple(foreign_key["constrained_columns"]): foreign_key["referred_table"]
        for foreign_key in inspector.get_foreign_keys("price_prediction")
    }
    assert foreign_keys == {
        ("run_id",): "prediction_run",
        ("series_id",): "price_series",
    }
    unique_columns = {
        tuple(constraint["column_names"])
        for constraint in inspector.get_unique_constraints("price_prediction")
    }
    assert ("run_id", "series_id", "target_date") in unique_columns
    checks = {
        constraint["name"]: " ".join(constraint["sqltext"].split())
        for constraint in inspector.get_check_constraints("price_prediction")
    }
    assert checks == {
        "ck_prediction_positive": "predicted_price > 0",
        "ck_prediction_lower_positive": "lower_price > 0",
        "ck_prediction_upper_positive": "upper_price > 0",
        "ck_prediction_lower_bound": "lower_price <= predicted_price",
        "ck_prediction_upper_bound": "predicted_price <= upper_price",
    }


def test_migrated_schema_rejects_invalid_prediction_bounds(migrated_database) -> None:
    engine, _ = migrated_database
    metadata = MetaData()
    metadata.reflect(
        engine,
        only=[
            "data_source",
            "herb",
            "market",
            "region",
            "herb_specification",
            "price_series",
            "prediction_run",
            "price_prediction",
        ],
    )

    with engine.begin() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        connection.execute(
            metadata.tables["data_source"].insert(),
            {"id": 1, "code": "source", "name": "Source"},
        )
        connection.execute(
            metadata.tables["herb"].insert(),
            {"id": 1, "code": "dangshen", "name": "党参"},
        )
        connection.execute(
            metadata.tables["market"].insert(),
            {"id": 1, "code": "anguo", "name": "安国药市"},
        )
        connection.execute(
            metadata.tables["region"].insert(),
            {"id": 1, "code": "gansu", "name": "甘肃", "level": "province"},
        )
        connection.execute(
            metadata.tables["herb_specification"].insert(),
            {"id": 1, "herb_id": 1, "name": "中条"},
        )
        connection.execute(
            metadata.tables["price_series"].insert(),
            {
                "id": 1,
                "series_code": "series-1",
                "source_id": 1,
                "herb_id": 1,
                "market_id": 1,
                "origin_region_id": 1,
                "specification_id": 1,
                "source_params": {},
            },
        )
        connection.execute(
            metadata.tables["prediction_run"].insert(),
            {
                "id": 1,
                "model_name": "baseline",
                "model_version": "1",
                "status": "published",
                "generated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                metadata.tables["price_prediction"].insert(),
                {
                    "id": 1,
                    "run_id": 1,
                    "series_id": 1,
                    "target_date": date(2026, 1, 2),
                    "predicted_price": 50,
                    "lower_price": 51,
                    "upper_price": 52,
                },
            )
