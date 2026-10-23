import csv
import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from herb_price_pipeline.database.importer import (
    ImportValidationError,
    import_collection_run,
)
from herb_price_pipeline.database.display_config import DisplayEntry, apply_display_config
from herb_price_pipeline.database.models import (
    Base,
    DataSource,
    Herb,
    IngestRun,
    Market,
    PriceObservation,
    PriceRevision,
    PriceSeries,
    RawArtifact,
    Region,
    SeriesQuality,
)
from herb_price_pipeline.database.session import create_session_factory
from herb_price_pipeline.storage import CSV_FIELDS


RUN_ID = "20261014T000000Z"
SERIES_ID = "zyctd-dangshen-anguo-gansu-zhongtiao"


@dataclass
class ImportFixture:
    project_root: Path
    config_path: Path
    csv_path: Path
    report_path: Path
    raw_path: Path
    session_factory: sessionmaker[Session]


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


@pytest.fixture
def import_fixture(tmp_path: Path) -> ImportFixture:
    project_root = tmp_path / "project"
    raw_path = (
        project_root
        / "data"
        / "raw"
        / "2026-10-14"
        / RUN_ID
        / f"{SERIES_ID}.json"
    )
    raw_path.parent.mkdir(parents=True)
    sample_path = Path(__file__).parent / "fixtures" / "get_spec_price_sample.json"
    shutil.copy2(sample_path, raw_path)
    raw_sha256 = hashlib.sha256(raw_path.read_bytes()).hexdigest()

    config_path = project_root / "config" / "series.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps(
            {
                "series": [
                    {
                        "series_id": SERIES_ID,
                        "herb": "党参",
                        "market": "安国药市",
                        "origin": "甘肃",
                        "specification": "中条",
                        "unit": None,
                        "request": {
                            "tcmId": "132",
                            "productId": 7,
                            "areaId": 130699,
                            "mId": 11306990001320100,
                            "mbsId": 13201,
                        },
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    csv_path = project_root / "data" / "processed" / RUN_ID / "prices.csv"
    common = {
        "source": "zyctd",
        "series_id": SERIES_ID,
        "herb": "党参",
        "market": "安国药市",
        "origin": "甘肃",
        "specification": "中条",
        "unit": "",
        "unit_status": "unknown",
        "fetched_at": "2026-10-14T00:00:00+00:00",
        "raw_path": raw_path.relative_to(project_root).as_posix(),
        "raw_sha256": raw_sha256,
    }
    _write_csv(
        csv_path,
        [
            {**common, "quote_date": "2026-10-13", "price": "50.0"},
            {**common, "quote_date": "2026-10-14", "price": "51.5"},
        ],
    )

    report_path = project_root / "data" / "reports" / RUN_ID / "quality.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(
        json.dumps(
            {
                "run_id": RUN_ID,
                "requested_series": 1,
                "successful_series": 1,
                "failed_series": 0,
                "skipped_series": 0,
                "series": [
                    {
                        "series_id": SERIES_ID,
                        "status": "success",
                        "record_count": 2,
                        "first_date": "2026-10-13",
                        "last_date": "2026-10-14",
                        "missing_days": 0,
                        "max_gap_days": 0,
                        "duplicate_count": 0,
                        "conflict_count": 0,
                        "isolated_count": 0,
                        "distinct_prices": 2,
                        "price_changes": 1,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return ImportFixture(
        project_root=project_root,
        config_path=config_path,
        csv_path=csv_path,
        report_path=report_path,
        raw_path=raw_path,
        session_factory=create_session_factory(engine),
    )


def _import(fixture: ImportFixture):
    return import_collection_run(
        fixture.session_factory,
        fixture.config_path,
        fixture.csv_path,
        fixture.report_path,
        fixture.project_root,
    )


def test_import_creates_dimensions_series_observations_and_quality(
    import_fixture: ImportFixture,
) -> None:
    summary = _import(import_fixture)

    assert summary.run_id == RUN_ID
    assert summary.series_count == 1
    assert summary.inserted_observations == 2
    assert summary.unchanged_observations == 0
    assert summary.revised_observations == 0
    with import_fixture.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(DataSource)) == 1
        assert session.scalar(select(func.count()).select_from(Herb)) == 1
        assert session.scalar(select(func.count()).select_from(Market)) == 1
        assert session.scalar(select(func.count()).select_from(Region)) == 1
        assert session.scalar(select(func.count()).select_from(PriceSeries)) == 1
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 2
        assert session.scalar(select(func.count()).select_from(RawArtifact)) == 1
        assert session.scalar(select(func.count()).select_from(SeriesQuality)) == 1
        run = session.scalar(select(IngestRun))
        assert run is not None
        assert run.status == "success"
        assert run.inserted_observation_count == 2


def test_reimport_same_run_does_not_duplicate_observations(
    import_fixture: ImportFixture,
) -> None:
    _import(import_fixture)

    summary = _import(import_fixture)

    assert summary.inserted_observations == 0
    assert summary.unchanged_observations == 2
    assert summary.revised_observations == 0
    with import_fixture.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 2
        assert session.scalar(select(func.count()).select_from(PriceRevision)) == 0
        assert session.scalar(select(func.count()).select_from(RawArtifact)) == 1
        assert session.scalar(select(func.count()).select_from(SeriesQuality)) == 1


def test_reimport_reuses_herb_after_public_display_code_is_applied(
    import_fixture: ImportFixture,
) -> None:
    _import(import_fixture)
    apply_display_config(
        import_fixture.session_factory,
        [DisplayEntry("dangshen", SERIES_ID, 1)],
    )

    summary = _import(import_fixture)

    assert summary.inserted_observations == 0
    assert summary.unchanged_observations == 2
    with import_fixture.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Herb)) == 1
        herb = session.scalar(select(Herb))
        assert herb is not None
        assert herb.code == "dangshen"


def test_reimport_still_rejects_changed_series_identity(
    import_fixture: ImportFixture,
) -> None:
    _import(import_fixture)
    config = json.loads(import_fixture.config_path.read_text(encoding="utf-8"))
    config["series"][0]["herb"] = "黄芪"
    import_fixture.config_path.write_text(
        json.dumps(config, ensure_ascii=False),
        encoding="utf-8",
    )
    rows = _read_rows(import_fixture.csv_path)
    for row in rows:
        row["herb"] = "黄芪"
    _write_csv(import_fixture.csv_path, rows)

    with pytest.raises(ImportValidationError, match="dimensions changed"):
        _import(import_fixture)

    with import_fixture.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Herb)) == 1
        assert session.scalar(select(func.count()).select_from(PriceSeries)) == 1


def test_changed_price_creates_revision_and_updates_current_value(
    import_fixture: ImportFixture,
) -> None:
    _import(import_fixture)
    rows = _read_rows(import_fixture.csv_path)
    rows[0]["price"] = "55.0"
    _write_csv(import_fixture.csv_path, rows)

    summary = _import(import_fixture)

    assert summary.revised_observations == 1
    assert summary.unchanged_observations == 1
    with import_fixture.session_factory() as session:
        observation = session.scalar(
            select(PriceObservation).where(
                PriceObservation.quote_date == rows[0]["quote_date"]
            )
        )
        revision = session.scalar(select(PriceRevision))
        assert observation is not None
        assert str(observation.source_price) == "55.0000"
        assert revision is not None
        assert str(revision.old_source_price) == "50.0000"
        assert str(revision.new_source_price) == "55.0000"


def test_unknown_unit_keeps_normalized_price_null(import_fixture: ImportFixture) -> None:
    _import(import_fixture)

    with import_fixture.session_factory() as session:
        observations = session.scalars(select(PriceObservation)).all()
        assert observations
        assert all(item.source_unit is None for item in observations)
        assert all(item.normalized_price is None for item in observations)
        assert all(item.normalized_unit is None for item in observations)
        assert all(item.unit_status == "unknown" for item in observations)


def test_hash_mismatch_marks_run_failed_without_observations(
    import_fixture: ImportFixture,
) -> None:
    import_fixture.raw_path.write_bytes(b"tampered")

    with pytest.raises(ImportValidationError, match="SHA-256"):
        _import(import_fixture)

    with import_fixture.session_factory() as session:
        run = session.scalar(select(IngestRun))
        assert run is not None
        assert run.status == "failed"
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 0


def test_row_identity_not_present_in_config_fails_atomically(
    import_fixture: ImportFixture,
) -> None:
    rows = _read_rows(import_fixture.csv_path)
    rows[1]["series_id"] = "zyctd-unknown-series"
    _write_csv(import_fixture.csv_path, rows)

    with pytest.raises(ImportValidationError, match="configuration"):
        _import(import_fixture)

    with import_fixture.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 0
        assert session.scalar(select(func.count()).select_from(PriceSeries)) == 0
        assert session.scalar(select(IngestRun)).status == "failed"


def test_raw_path_cannot_escape_project_root(import_fixture: ImportFixture) -> None:
    rows = _read_rows(import_fixture.csv_path)
    rows[0]["raw_path"] = "../outside.json"
    _write_csv(import_fixture.csv_path, rows)

    with pytest.raises(ImportValidationError, match="project root"):
        _import(import_fixture)

    with import_fixture.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PriceObservation)) == 0
