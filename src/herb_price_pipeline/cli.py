"""Command line entry point for batch collection."""

import argparse
import re
from datetime import date, datetime
from pathlib import Path

from .client import ZyctdClient
from .external.runner import run_weather_collection
from .external.weather_client import NasaPowerClient
from .runner import run_collection


def _iso_date(value: str) -> date:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="herb-price")
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="collect configured price series")
    collect.add_argument("--config", type=Path, default=Path("config/series.json"))
    collect.add_argument("--data-root", type=Path, default=Path("data"))
    collect.add_argument("--series-id")
    collect.add_argument("--start-year", type=int, default=2020)
    collect.add_argument("--end-year", type=int, default=datetime.now().year)

    external_weather = commands.add_parser(
        "external-weather", help="collect configured external weather areas"
    )
    external_weather_commands = external_weather.add_subparsers(
        dest="external_weather_command", required=True
    )
    weather_collect = external_weather_commands.add_parser(
        "collect", help="collect configured NASA POWER weather areas"
    )
    weather_collect.add_argument(
        "--areas-config",
        type=Path,
        default=Path("config/external/production_areas.json"),
    )
    weather_collect.add_argument(
        "--data-root", type=Path, default=Path("data/external")
    )
    weather_collect.add_argument("--start-date", type=_iso_date, required=True)
    weather_collect.add_argument("--end-date", type=_iso_date, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "collect":
        with ZyctdClient() as client:
            result = run_collection(
                args.config,
                args.data_root,
                args.start_year,
                args.end_year,
                args.series_id,
                client,
            )
        entries = result.report["series"]
        id_field = "series_id"
    elif args.command == "external-weather":
        with NasaPowerClient() as client:
            result = run_weather_collection(
                args.areas_config,
                args.data_root,
                args.start_date,
                args.end_date,
                client,
            )
        entries = result.report["areas"]
        id_field = "area_id"
    else:
        raise AssertionError(f"unhandled command: {args.command}")

    print(result.run_id)
    for entry in entries:
        print(f"{entry[id_field]} {entry['status']}")
    print(result.csv_path)
    print(result.report_path)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
