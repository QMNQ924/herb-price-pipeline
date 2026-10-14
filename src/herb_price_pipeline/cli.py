"""Command line entry point for batch collection."""

import argparse
from datetime import datetime
from pathlib import Path

from .client import ZyctdClient
from .runner import run_collection


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="herb-price")
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="collect configured price series")
    collect.add_argument("--config", type=Path, default=Path("config/series.json"))
    collect.add_argument("--data-root", type=Path, default=Path("data"))
    collect.add_argument("--series-id")
    collect.add_argument("--start-year", type=int, default=2020)
    collect.add_argument("--end-year", type=int, default=datetime.now().year)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    with ZyctdClient() as client:
        result = run_collection(
            args.config,
            args.data_root,
            args.start_year,
            args.end_year,
            args.series_id,
            client,
        )
    print(result.run_id)
    for entry in result.report["series"]:
        print(f"{entry['series_id']} {entry['status']}")
    print(result.csv_path)
    print(result.report_path)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
