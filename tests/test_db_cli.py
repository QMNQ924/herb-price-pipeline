import json
from pathlib import Path
from types import SimpleNamespace

from herb_price_pipeline import db_cli
from herb_price_pipeline.database.display_config import DisplayEntry
from herb_price_pipeline.database.importer import ImportSummary


def test_database_cli_parses_import_and_verify_commands() -> None:
    parser = db_cli.build_parser()
    imported = parser.parse_args(
        [
            "import-run",
            "--config",
            "config/custom.json",
            "--csv",
            "data/prices.csv",
            "--report",
            "data/quality.json",
            "--project-root",
            "workspace",
        ]
    )
    verified = parser.parse_args(["verify"])
    configured = parser.parse_args(
        ["configure-display", "--config", "config/display.json"]
    )

    assert imported.command == "import-run"
    assert imported.config == Path("config/custom.json")
    assert imported.csv == Path("data/prices.csv")
    assert imported.report == Path("data/quality.json")
    assert imported.project_root == Path("workspace")
    assert verified.command == "verify"
    assert configured.command == "configure-display"
    assert configured.config == Path("config/display.json")


def test_configure_display_loads_json_delegates_and_prints_result(
    monkeypatch, capsys, tmp_path
) -> None:
    config_path = tmp_path / "display.json"
    config_path.write_text(
        json.dumps(
            {
                "herbs": [
                    {
                        "herb_code": "dangshen",
                        "primary_series_code": "series-1",
                        "display_order": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    settings = SimpleNamespace(database="herb_market")
    engine = object()
    session_factory = object()
    calls = []
    monkeypatch.setattr(db_cli.DatabaseSettings, "from_env", lambda: settings)
    monkeypatch.setattr(db_cli, "create_database_engine", lambda value: engine)
    monkeypatch.setattr(
        db_cli, "create_session_factory", lambda value: session_factory
    )

    def fake_apply(factory, entries):
        calls.append((factory, entries))
        return {"configured": len(entries)}

    monkeypatch.setattr(db_cli, "apply_display_config", fake_apply)

    exit_code = db_cli.main(
        ["configure-display", "--config", str(config_path)]
    )

    assert exit_code == 0
    assert calls == [
        (
            session_factory,
            [
                DisplayEntry(
                    herb_code="dangshen",
                    primary_series_code="series-1",
                    display_order=1,
                )
            ],
        )
    ]
    assert json.loads(capsys.readouterr().out) == {"configured": 1}


def test_configure_display_rejects_malformed_json_without_exposing_contents(
    monkeypatch, capsys, tmp_path
) -> None:
    config_path = tmp_path / "display.json"
    config_path.write_text(
        '{"herbs": [password=top-secret]}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        db_cli.DatabaseSettings,
        "from_env",
        lambda: SimpleNamespace(database="herb_market"),
    )
    monkeypatch.setattr(db_cli, "create_database_engine", lambda _: object())

    exit_code = db_cli.main(
        ["configure-display", "--config", str(config_path)]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "JSONDecodeError" in captured.err
    assert "top-secret" not in captured.err
    assert captured.out == ""


def test_import_command_delegates_and_prints_json(monkeypatch, capsys) -> None:
    settings = SimpleNamespace(database="herb_market")
    engine = object()
    session_factory = object()
    calls = []
    monkeypatch.setattr(db_cli.DatabaseSettings, "from_env", lambda: settings)
    monkeypatch.setattr(db_cli, "create_database_engine", lambda value: engine)
    monkeypatch.setattr(
        db_cli, "create_session_factory", lambda value: session_factory
    )

    def fake_import(factory, config_path, csv_path, report_path, project_root):
        calls.append((factory, config_path, csv_path, report_path, project_root))
        return ImportSummary(
            run_id="20261014T000000Z",
            inserted_observations=2,
            unchanged_observations=0,
            revised_observations=0,
            series_count=1,
        )

    monkeypatch.setattr(db_cli, "import_collection_run", fake_import)

    exit_code = db_cli.main(
        [
            "import-run",
            "--config",
            "config/custom.json",
            "--csv",
            "data/prices.csv",
            "--report",
            "data/quality.json",
            "--project-root",
            "workspace",
        ]
    )

    assert exit_code == 0
    assert calls == [
        (
            session_factory,
            Path("config/custom.json"),
            Path("data/prices.csv"),
            Path("data/quality.json"),
            Path("workspace"),
        )
    ]
    assert json.loads(capsys.readouterr().out) == {
        "inserted_observations": 2,
        "revised_observations": 0,
        "run_id": "20261014T000000Z",
        "series_count": 1,
        "unchanged_observations": 0,
    }


def test_verify_command_checks_connection_and_revision(monkeypatch, capsys) -> None:
    statements = []

    class Result:
        def __init__(self, value):
            self.value = value

        def scalar_one(self):
            return self.value

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def execute(self, statement):
            sql = str(statement)
            statements.append(sql)
            return Result(1 if sql == "SELECT 1" else "20261014_01")

    class Engine:
        def connect(self):
            return Connection()

    monkeypatch.setattr(
        db_cli.DatabaseSettings,
        "from_env",
        lambda: SimpleNamespace(database="herb_market"),
    )
    monkeypatch.setattr(db_cli, "create_database_engine", lambda _: Engine())

    exit_code = db_cli.main(["verify"])

    assert exit_code == 0
    assert statements == ["SELECT 1", "SELECT version_num FROM alembic_version"]
    assert json.loads(capsys.readouterr().out) == {
        "database": "herb_market",
        "revision": "20261014_01",
        "status": "ok",
    }


def test_database_cli_returns_nonzero_without_printing_credentials(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        db_cli.DatabaseSettings,
        "from_env",
        lambda: (_ for _ in ()).throw(ValueError("password=top-secret")),
    )

    exit_code = db_cli.main(["verify"])

    assert exit_code == 1
    assert "top-secret" not in capsys.readouterr().err
