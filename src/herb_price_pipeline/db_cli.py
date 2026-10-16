"""Database import and connectivity commands."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import text

from herb_price_pipeline.database.display_config import (
    DisplayEntry,
    apply_display_config,
)
from herb_price_pipeline.database.importer import import_collection_run
from herb_price_pipeline.database.session import (
    create_database_engine,
    create_session_factory,
)
from herb_price_pipeline.database.settings import DatabaseSettings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="herb-db")
    commands = parser.add_subparsers(dest="command", required=True)
    import_run = commands.add_parser(
        "import-run", help="import a verified collector run"
    )
    import_run.add_argument("--config", type=Path, required=True)
    import_run.add_argument("--csv", type=Path, required=True)
    import_run.add_argument("--report", type=Path, required=True)
    import_run.add_argument("--project-root", type=Path, default=Path("."))
    configure_display = commands.add_parser(
        "configure-display", help="configure homepage herb series"
    )
    configure_display.add_argument("--config", type=Path, required=True)
    commands.add_parser("verify", help="verify database connectivity and revision")
    return parser


def _verify(engine, database_name: str) -> dict[str, str]:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1")).scalar_one()
        revision = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()
    return {"database": database_name, "revision": str(revision), "status": "ok"}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = DatabaseSettings.from_env()
        engine = create_database_engine(settings)
        if args.command == "import-run":
            summary = import_collection_run(
                create_session_factory(engine),
                args.config,
                args.csv,
                args.report,
                args.project_root,
            )
            output = asdict(summary)
        elif args.command == "configure-display":
            document = json.loads(args.config.read_text(encoding="utf-8"))
            entries = [DisplayEntry(**entry) for entry in document["herbs"]]
            output = apply_display_config(
                create_session_factory(engine),
                entries,
            )
        else:
            output = _verify(engine, settings.database)
    except Exception as exc:
        print(f"database command failed ({type(exc).__name__})", file=sys.stderr)
        return 1

    print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
