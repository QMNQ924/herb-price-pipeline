# MySQL Docker Database Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the MySQL schema, Alembic migrations, idempotent CSV importer, low-memory Docker database service, and backup/restore tooling needed to load the verified eight-series dangshen dataset.

**Architecture:** SQLAlchemy models define normalized dictionaries, series, observations, revisions, ingestion runs, raw evidence, and quality metrics. Alembic owns schema evolution; a transaction-aware importer converts the collector's existing CSV/report/raw artifacts into MySQL without duplicate observations. Docker Compose runs a pinned MySQL 8.4 LTS service bound only to host loopback and tuned for the 2 GiB ECS.

**Tech Stack:** Python 3.13, SQLAlchemy 2, Alembic, PyMySQL, pytest, MySQL 8.4 LTS, Docker Compose.

---

## Scope boundary

This is deployment phase 1. It delivers the database and data-loading foundation. FastAPI endpoints, the scheduled collector service, Nginx, Vue3, uni-app H5, TLS, and model inference are separate implementation plans built on this schema.

## File map

| File | Responsibility |
| --- | --- |
| `pyproject.toml` | Add SQLAlchemy, Alembic and PyMySQL dependencies |
| `.env.example` | Document non-secret database environment variables |
| `alembic.ini` | Alembic command configuration |
| `migrations/env.py` | Connect Alembic to application metadata and `DATABASE_URL` |
| `migrations/versions/20261014_01_initial_market_schema.py` | Create the initial normalized MySQL schema |
| `src/herb_price_pipeline/database/settings.py` | Validate and construct database settings from the environment |
| `src/herb_price_pipeline/database/session.py` | Create SQLAlchemy engines and sessions |
| `src/herb_price_pipeline/database/models.py` | Define ORM models, constraints and indexes |
| `src/herb_price_pipeline/database/importer.py` | Import one collector run idempotently and preserve revisions |
| `src/herb_price_pipeline/db_cli.py` | Expose database import and verification commands |
| `tests/test_db_settings.py` | Test environment validation without exposing secrets |
| `tests/test_db_models.py` | Test schema constraints against SQLite |
| `tests/test_db_importer.py` | Test initial import, repeat import, revision and rollback |
| `tests/test_db_cli.py` | Test command-line parsing and exit behavior |
| `compose.yaml` | Run the loopback-only MySQL 8.4 service |
| `deploy/mysql/my.cnf` | Apply low-memory MySQL settings |
| `scripts/backup_mysql.sh` | Create compressed consistent backups with retention |
| `scripts/restore_mysql.sh` | Restore a selected backup only after explicit confirmation |
| `README.md` | Document local validation and server deployment workflow |

### Task 1: Database dependencies and validated settings

**Files:**
- Modify: `pyproject.toml`
- Create: `.env.example`
- Create: `src/herb_price_pipeline/database/__init__.py`
- Create: `src/herb_price_pipeline/database/settings.py`
- Test: `tests/test_db_settings.py`

- [ ] **Step 1: Write failing settings tests**

Create `tests/test_db_settings.py` with tests that clear database variables, require non-empty passwords, reject a root application user, and build a URL whose password is URL-encoded:

```python
import pytest

from herb_price_pipeline.database.settings import DatabaseSettings, SettingsError


def test_database_settings_require_password(monkeypatch):
    monkeypatch.setenv("MYSQL_HOST", "127.0.0.1")
    monkeypatch.setenv("MYSQL_PORT", "3306")
    monkeypatch.setenv("MYSQL_DATABASE", "herb_market")
    monkeypatch.setenv("MYSQL_USER", "herb_app")
    monkeypatch.delenv("MYSQL_PASSWORD", raising=False)

    with pytest.raises(SettingsError, match="MYSQL_PASSWORD"):
        DatabaseSettings.from_env()


def test_database_settings_reject_root_application_user(monkeypatch):
    monkeypatch.setenv("MYSQL_HOST", "mysql")
    monkeypatch.setenv("MYSQL_PORT", "3306")
    monkeypatch.setenv("MYSQL_DATABASE", "herb_market")
    monkeypatch.setenv("MYSQL_USER", "root")
    monkeypatch.setenv("MYSQL_PASSWORD", "secret")

    with pytest.raises(SettingsError, match="root"):
        DatabaseSettings.from_env()


def test_database_url_encodes_credentials(monkeypatch):
    monkeypatch.setenv("MYSQL_HOST", "mysql")
    monkeypatch.setenv("MYSQL_PORT", "3306")
    monkeypatch.setenv("MYSQL_DATABASE", "herb_market")
    monkeypatch.setenv("MYSQL_USER", "herb_app")
    monkeypatch.setenv("MYSQL_PASSWORD", "p@ss/word")

    settings = DatabaseSettings.from_env()

    assert settings.url.render_as_string(hide_password=False) == (
        "mysql+pymysql://herb_app:p%40ss%2Fword@mysql:3306/herb_market?charset=utf8mb4"
    )
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `python -m pytest tests/test_db_settings.py -v`

Expected: collection fails because `herb_price_pipeline.database.settings` does not exist.

- [ ] **Step 3: Add runtime dependencies**

Add these project dependencies in `pyproject.toml`:

```toml
dependencies = [
  "httpx>=0.28,<0.29",
  "SQLAlchemy>=2.0,<3",
  "alembic>=1.13,<2",
  "PyMySQL>=1.1,<2",
]
```

- [ ] **Step 4: Implement `DatabaseSettings`**

Create an immutable dataclass that reads `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, and `MYSQL_PASSWORD`, validates identifiers with `[A-Za-z0-9_]+`, rejects user `root`, validates port `1..65535`, and returns `sqlalchemy.URL.create("mysql+pymysql", username=user, password=password, host=host, port=port, database=database, query={"charset": "utf8mb4"})`.

- [ ] **Step 5: Add a safe environment template**

Create `.env.example` containing non-secret values and explicit replacement markers:

```dotenv
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_DATABASE=herb_market
MYSQL_USER=herb_app
MYSQL_PASSWORD=replace-with-a-long-random-password
MYSQL_ROOT_PASSWORD=replace-with-a-different-long-random-password
TZ=Asia/Shanghai
```

- [ ] **Step 6: Verify GREEN and commit**

Run: `python -m pytest tests/test_db_settings.py -v`

Expected: all three tests pass.

Commit:

```powershell
git add pyproject.toml .env.example src/herb_price_pipeline/database tests/test_db_settings.py
git commit -m "feat: add validated database settings"
```

### Task 2: Normalized SQLAlchemy schema

**Files:**
- Create: `src/herb_price_pipeline/database/models.py`
- Create: `src/herb_price_pipeline/database/session.py`
- Test: `tests/test_db_models.py`

- [ ] **Step 1: Write failing schema tests**

Create SQLite-backed tests that call `Base.metadata.create_all`, assert the eleven core tables exist, insert one observation, and verify these integrity errors:

```python
EXPECTED_TABLES = {
    "data_source", "herb", "market", "region", "herb_specification",
    "price_series", "ingest_run", "raw_artifact", "price_observation",
    "price_revision", "series_quality",
}


def test_metadata_contains_core_tables(engine):
    Base.metadata.create_all(engine)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())


def test_observation_is_unique_per_series_and_date(session, seeded_series):
    session.add(PriceObservation(series_id=seeded_series.id, quote_date=date(2026, 1, 1), source_price=Decimal("50"), unit_status="unknown"))
    session.commit()
    session.add(PriceObservation(series_id=seeded_series.id, quote_date=date(2026, 1, 1), source_price=Decimal("51"), unit_status="unknown"))
    with pytest.raises(IntegrityError):
        session.commit()
```

Also test unique `series_code`, unique `(herb_id, name)` specifications, unique `(run_id, series_id)` raw artifacts and quality rows, positive prices, and valid status check constraints.

- [ ] **Step 2: Run schema tests and verify RED**

Run: `python -m pytest tests/test_db_models.py -v`

Expected: collection fails because the database models do not exist.

- [ ] **Step 3: Implement the model layer**

Implement `DeclarativeBase` models matching the approved design. Use `BIGINT` primary keys with an `Integer` SQLite variant, `Numeric(12, 4)` prices, `Date` quote dates, `DateTime(timezone=True)` timestamps, `JSON` source parameters and explicit `CheckConstraint` values instead of database-native enums.

Required uniqueness and indexes:

```python
UniqueConstraint("series_id", "quote_date", name="uq_price_observation_series_date")
Index("ix_price_observation_date_series", "quote_date", "series_id")
UniqueConstraint("herb_id", "name", name="uq_herb_specification_herb_name")
UniqueConstraint("run_id", "series_id", name="uq_raw_artifact_run_series")
UniqueConstraint("run_id", "series_id", name="uq_series_quality_run_series")
CheckConstraint("source_price > 0", name="ck_price_observation_positive_source_price")
CheckConstraint("unit_status IN ('unknown','verified','converted')", name="ck_price_observation_unit_status")
```

Use cascading deletes only from a test or abandoned ingestion run to its quality/evidence rows. Do not cascade-delete dictionary, series, observation or revision history.

- [ ] **Step 4: Implement engine and session factories**

`database/session.py` must expose:

```python
def create_database_engine(settings: DatabaseSettings) -> Engine:
    return create_engine(settings.url, pool_pre_ping=True, pool_recycle=1800)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
```

- [ ] **Step 5: Verify GREEN and commit**

Run: `python -m pytest tests/test_db_models.py -v`

Expected: all schema tests pass.

Commit:

```powershell
git add src/herb_price_pipeline/database tests/test_db_models.py
git commit -m "feat: define normalized market database schema"
```

### Task 3: Alembic migration from an empty database

**Files:**
- Create: `alembic.ini`
- Create: `migrations/env.py`
- Create: `migrations/script.py.mako`
- Create: `migrations/versions/20261014_01_initial_market_schema.py`
- Test: `tests/test_migrations.py`

- [ ] **Step 1: Write a failing migration smoke test**

Create a temporary SQLite database, set `DATABASE_URL` to its SQLAlchemy URL, run `alembic upgrade head`, and assert all core tables plus `alembic_version` exist. Then run `alembic downgrade base` and assert only SQLite internal tables remain.

- [ ] **Step 2: Run the migration test and verify RED**

Run: `python -m pytest tests/test_migrations.py -v`

Expected: FAIL because `alembic.ini` and the initial revision do not exist.

- [ ] **Step 3: Configure Alembic**

`migrations/env.py` must import `Base.metadata`, prefer `DATABASE_URL` for tests and migrations, otherwise construct the URL from `DatabaseSettings`, enable `compare_type=True`, and render batch operations only for SQLite.

- [ ] **Step 4: Write the initial migration explicitly**

The revision must create all eleven core tables, foreign keys, check constraints, unique constraints and indexes from Task 2 in dependency order. `downgrade()` must remove them in reverse dependency order. Do not rely on runtime `Base.metadata.create_all()` inside the revision.

- [ ] **Step 5: Verify upgrade, downgrade and metadata consistency**

Run: `python -m pytest tests/test_migrations.py tests/test_db_models.py -v`

Expected: all migration and model tests pass.

- [ ] **Step 6: Commit**

```powershell
git add alembic.ini migrations tests/test_migrations.py
git commit -m "feat: add initial database migration"
```

### Task 4: Idempotent collector-run importer

**Files:**
- Create: `src/herb_price_pipeline/database/importer.py`
- Test: `tests/test_db_importer.py`

- [ ] **Step 1: Build isolated import fixtures**

The test fixture must copy the existing small response fixture into a temporary project-shaped `data/raw/<date>/<run_id>/` directory, generate a two-row UTF-8-SIG CSV with valid SHA-256 references, generate a matching quality report, and create the SQLite schema.

- [ ] **Step 2: Write failing behavior tests**

Cover these observable behaviors with complete test bodies and explicit assertions:

- `test_import_creates_dimensions_series_observations_and_quality`
- `test_reimport_same_run_does_not_duplicate_observations`
- `test_changed_price_creates_revision_and_updates_current_value`
- `test_unknown_unit_keeps_normalized_price_null`
- `test_hash_mismatch_marks_run_failed_without_observations`
- `test_row_identity_not_present_in_config_fails_atomically`

- [ ] **Step 3: Run importer tests and verify RED**

Run: `python -m pytest tests/test_db_importer.py -v`

Expected: collection fails because `database.importer` does not exist.

- [ ] **Step 4: Implement evidence-first import**

Expose:

```python
@dataclass(frozen=True)
class ImportSummary:
    run_id: str
    inserted_observations: int
    unchanged_observations: int
    revised_observations: int
    series_count: int


def import_collection_run(
    session_factory: sessionmaker[Session],
    config_path: Path,
    csv_path: Path,
    report_path: Path,
    project_root: Path,
) -> ImportSummary:
    """Validate and atomically import one collector run."""
```

Implement the function body according to the requirements below.

Implementation requirements:

- Create or reset the `ingest_run` state in its own short transaction.
- Resolve every CSV `raw_path` under `project_root`; reject path traversal.
- Verify every raw file exists and matches `raw_sha256` before writing observations.
- Match CSV identities to the validated `series.json` configuration.
- Create dictionaries and `price_series` with stable codes.
- Create one `raw_artifact` and one `series_quality` row per series and run.
- Prefetch current observations per series and date, then insert new rows in batches of at most 1000.
- For unchanged values, update `last_seen_at` and evidence reference only.
- For changed values, insert `price_revision` before updating the current value.
- Leave `normalized_price` and `normalized_unit` null while `unit_status` is `unknown`.
- On any exception, roll back imported data and update the run to `failed` with a sanitized error summary.
- On success, update run counts and status to `success`.

- [ ] **Step 5: Verify GREEN and commit**

Run: `python -m pytest tests/test_db_importer.py -v`

Expected: all importer tests pass.

Commit:

```powershell
git add src/herb_price_pipeline/database/importer.py tests/test_db_importer.py
git commit -m "feat: import collector runs into mysql schema"
```

### Task 5: Database command-line interface

**Files:**
- Create: `src/herb_price_pipeline/db_cli.py`
- Test: `tests/test_db_cli.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: Write failing CLI tests**

Test parsing and delegated execution for:

```text
herb-db import-run --config config/series.json --csv data/processed/20261014T104104891034Z/prices.csv --report data/reports/20261014T104104891034Z/quality.json --project-root .
herb-db verify
```

The tests must inject a fake session factory and importer; they must not connect to a live database.

- [ ] **Step 2: Run CLI tests and verify RED**

Run: `python -m pytest tests/test_db_cli.py -v`

Expected: collection fails because `herb_price_pipeline.db_cli` does not exist.

- [ ] **Step 3: Implement the CLI**

`import-run` loads settings, creates the engine/session factory, calls `import_collection_run`, prints a JSON summary and returns zero only on success. `verify` executes `SELECT 1`, confirms the Alembic revision table exists, and prints database name plus revision without printing credentials.

Register this script:

```toml
[project.scripts]
herb-price = "herb_price_pipeline.cli:main"
herb-db = "herb_price_pipeline.db_cli:main"
```

- [ ] **Step 4: Verify GREEN and commit**

Run: `python -m pytest tests/test_db_cli.py -v`

Expected: all CLI tests pass.

Commit:

```powershell
git add pyproject.toml src/herb_price_pipeline/db_cli.py tests/test_db_cli.py
git commit -m "feat: add database import cli"
```

### Task 6: Low-memory MySQL Docker service

**Files:**
- Create: `compose.yaml`
- Create: `deploy/mysql/my.cnf`
- Modify: `.gitignore`
- Test: `tests/test_compose_config.py`

- [ ] **Step 1: Write a failing static Compose policy test**

Parse `compose.yaml` and assert:

- image is exactly `mysql:8.4.11`;
- host binding is `127.0.0.1:3306:3306`, never `0.0.0.0`;
- a health check exists;
- restart policy is `unless-stopped`;
- MySQL data uses a named volume;
- secrets are variable references rather than literal passwords;
- `deploy/mysql/my.cnf` configures a 384 MiB buffer pool and 50 maximum connections.

Add `PyYAML>=6,<7` to the `dev` dependency group for this test.

- [ ] **Step 2: Run the Compose policy test and verify RED**

Run: `python -m pytest tests/test_compose_config.py -v`

Expected: FAIL because `compose.yaml` does not exist.

- [ ] **Step 3: Implement the Compose service**

Create `compose.yaml` with one `mysql` service using `mysql:8.4.11`, `.env` substitution, loopback-only port binding, `mysqladmin ping` health check, named `mysql_data` volume, read-only `my.cnf` mount and `unless-stopped` restart policy.

Create `deploy/mysql/my.cnf`:

```ini
[mysqld]
character-set-server=utf8mb4
collation-server=utf8mb4_0900_ai_ci
innodb_buffer_pool_size=384M
innodb_log_buffer_size=16M
max_connections=50
table_open_cache=400
tmp_table_size=32M
max_heap_table_size=32M
slow_query_log=ON
long_query_time=1
```

Add `.env`, `backups/`, and local Docker override files to `.gitignore` without ignoring `.env.example`.

- [ ] **Step 4: Verify Compose syntax and policy**

Run:

```powershell
python -m pytest tests/test_compose_config.py -v
docker compose --env-file .env.example config --quiet
```

Expected: the test passes and Compose exits zero without starting containers.

- [ ] **Step 5: Commit**

```powershell
git add pyproject.toml .gitignore compose.yaml deploy/mysql/my.cnf tests/test_compose_config.py
git commit -m "feat: add low memory mysql compose service"
```

### Task 7: Backup and guarded restore tooling

**Files:**
- Create: `scripts/backup_mysql.sh`
- Create: `scripts/restore_mysql.sh`
- Test: `tests/test_backup_scripts.py`

- [ ] **Step 1: Write failing script policy tests**

Read the scripts as text and assert backup uses `mysqldump --single-transaction --routines --events`, gzip compression, an explicit project `backups/mysql` directory and 7-day retention. Assert restore requires `CONFIRM_RESTORE=herb_market`, validates a `.sql.gz` input file and pipes through `gzip -dc` into the containerized MySQL client.

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m pytest tests/test_backup_scripts.py -v`

Expected: FAIL because the scripts do not exist.

- [ ] **Step 3: Implement backup and restore scripts**

Both scripts must use `set -euo pipefail`, resolve the repository root from the script location, create or read only `backups/mysql`, invoke `docker compose exec -T mysql`, avoid echoing passwords, and produce clear non-secret diagnostics. Restore must exit before connecting unless `CONFIRM_RESTORE` exactly matches the configured database name.

- [ ] **Step 4: Verify GREEN and commit**

Run: `python -m pytest tests/test_backup_scripts.py -v`

Expected: all script policy tests pass.

Commit:

```powershell
git add scripts tests/test_backup_scripts.py
git commit -m "feat: add mysql backup and restore tooling"
```

### Task 8: Documentation and local end-to-end acceptance

**Files:**
- Modify: `README.md`
- Generate locally: MySQL Docker volume and imported database rows

- [ ] **Step 1: Document exact deployment commands**

Add sections covering:

```powershell
Copy-Item .env.example .env
# Replace both sample passwords before continuing.
docker compose up -d mysql
python -m alembic upgrade head
herb-db import-run --config config/series.json --csv data/processed/20261014T104104891034Z/prices.csv --report data/reports/20261014T104104891034Z/quality.json --project-root .
herb-db verify
```

Also document Alibaba Cloud security-group policy, 2 GiB Swap prerequisite, backup cron command, off-host copy requirement, and the fact that port 3306 binds only to loopback.

- [ ] **Step 2: Run the complete automated suite**

Run: `python -m pytest -v`

Expected: all legacy and new tests pass.

- [ ] **Step 3: Start MySQL and apply migrations**

Create a local `.env` with generated development-only passwords, then run:

```powershell
docker compose up -d mysql
docker compose ps
python -m alembic upgrade head
```

Expected: MySQL reports healthy and Alembic reaches `20261014_01`.

- [ ] **Step 4: Import the verified dangshen run twice**

Run the documented `herb-db import-run` command twice against run `20261014T104104891034Z`.

Expected for both runs: 8 series and 19,239 current observations after completion; the second import inserts zero additional observations and creates no revisions.

- [ ] **Step 5: Verify database counts and constraints**

Run `herb-db verify` plus read-only SQL that asserts:

```sql
SELECT COUNT(*) FROM price_series;       -- 8
SELECT COUNT(*) FROM price_observation;  -- 19239
SELECT COUNT(*) FROM raw_artifact;       -- 8
SELECT COUNT(*) FROM series_quality;     -- 8
SELECT COUNT(*) FROM price_revision;     -- 0
```

- [ ] **Step 6: Exercise backup creation**

Run `bash scripts/backup_mysql.sh` and verify the generated `.sql.gz` is non-empty and `gzip -t` succeeds. Do not perform a destructive restore into the accepted database; restore testing uses a temporary database in a later deployment-hardening plan.

- [ ] **Step 7: Commit documentation and perform final verification**

```powershell
git add README.md
git commit -m "docs: document mysql deployment and import"
python -m pytest -v
git status --short --branch
```

Expected: all tests pass and no tracked changes remain.
