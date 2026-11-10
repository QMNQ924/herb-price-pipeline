"""Command line entry point for batch collection."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .client import ZyctdClient
from .external.runner import WeatherRunResult, run_weather_collection
from .external.weather_client import NasaPowerClient
from .runner import RunResult, run_collection
from .storage import _validate_run_id

if TYPE_CHECKING:
    from .features.builder import FeatureBuildResult


def _iso_date(value: str) -> date:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from None


def _run_id(value: str) -> str:
    try:
        _validate_run_id(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return value


def _price_run_ids(value: str) -> tuple[str, ...]:
    if value == "":
        raise argparse.ArgumentTypeError(
            "price-runs must contain at least one run ID"
        )
    run_ids = value.split(",")
    if any(run_id == "" for run_id in run_ids):
        raise argparse.ArgumentTypeError("price-runs entries must not be empty")
    if any(run_id != run_id.strip() for run_id in run_ids):
        raise argparse.ArgumentTypeError(
            "price-runs entries must not have leading or trailing whitespace"
        )
    validated_run_ids = tuple(_run_id(run_id) for run_id in run_ids)
    if len(set(validated_run_ids)) != len(validated_run_ids):
        raise argparse.ArgumentTypeError("price-runs entries must be unique")
    return validated_run_ids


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

    features = commands.add_parser(
        "features", help="build model-ready external feature datasets"
    )
    feature_commands = features.add_subparsers(
        dest="features_command", required=True
    )
    build_weekly = feature_commands.add_parser(
        "build-weekly", help="build the weekly feature dataset"
    )
    build_weekly.add_argument("--weather-run", type=_run_id, required=True)
    build_weekly.add_argument("--price-runs", type=_price_run_ids, required=True)
    build_weekly.add_argument("--data-root", type=Path, default=Path("data"))
    build_weekly.add_argument(
        "--output-root", type=Path, default=Path("data/features")
    )
    build_weekly.add_argument(
        "--areas-config",
        type=Path,
        default=Path("config/external/production_areas.json"),
    )
    build_weekly.add_argument(
        "--production-stats",
        type=Path,
        default=Path("config/external/production_statistics.csv"),
    )
    build_weekly.add_argument(
        "--policy-events",
        type=Path,
        default=Path("config/external/policy_events.csv"),
    )
    build_weekly.add_argument(
        "--supply-signals",
        type=Path,
        default=Path("config/external/supply_signals.csv"),
    )
    train = commands.add_parser("train", help="train and evaluate weekly price models locally")
    train.add_argument("--features", type=Path, required=True)
    train.add_argument("--target", choices=("target_price_1w", "target_price_4w"), default="target_price_1w")
    train.add_argument("--model", choices=("baseline", "hist-gradient-boosting", "all"), default="all")
    train.add_argument("--feature-set", choices=("price", "price_weather", "all"), default="all")
    train.add_argument("--output-root", type=Path, default=Path("data/models"))
    train.add_argument("--seed", type=int, default=42)
    train.add_argument("--evaluate-test", action="store_true", help="explicitly evaluate the held-out test split after freezing the model choices")
    train.add_argument("--include-2025", action="store_true", help="merge 2025 into training and evaluate only 2026; requires --evaluate-test")
    return parser


def _print_price_summary(result: RunResult) -> None:
    print(result.run_id)
    for entry in result.report["series"]:
        print(f"{entry['series_id']} {entry['status']}")
    print(result.csv_path)
    print(result.report_path)


def _print_weather_summary(result: WeatherRunResult) -> None:
    print(result.run_id)
    for entry in result.report["areas"]:
        print(f"{entry['area_id']} {entry['status']}")
    print(result.csv_path)
    print(result.report_path)


def _build_weekly_feature_batch(
    *,
    data_root: Path,
    weather_run_id: str,
    price_run_ids: tuple[str, ...],
    areas_path: Path,
    production_stats_path: Path,
    policy_events_path: Path,
    supply_signals_path: Path,
    output_root: Path,
) -> FeatureBuildResult:
    from .features.builder import build_weekly_feature_batch

    return build_weekly_feature_batch(
        data_root=data_root,
        weather_run_id=weather_run_id,
        price_run_ids=price_run_ids,
        areas_path=areas_path,
        production_stats_path=production_stats_path,
        policy_events_path=policy_events_path,
        supply_signals_path=supply_signals_path,
        output_root=output_root,
    )


def _print_feature_summary(result: FeatureBuildResult) -> None:
    print(result.csv_path)
    print(result.manifest_path)
    print(result.quality_path)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "train":
        from .training.runner import train
        try:
            result = train(args.features, target=args.target, model=args.model,
                           feature_set=args.feature_set, output_root=args.output_root,
                           seed=args.seed, evaluate_test=args.evaluate_test, include_2025=args.include_2025)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"训练失败：{exc}", file=sys.stderr)
            return 1
        for path in (result.report_path, result.metrics_path, result.predictions_path, result.manifest_path):
            print(path)
        return 0
    if args.command == "collect":
        with ZyctdClient() as client:
            price_result = run_collection(
                args.config,
                args.data_root,
                args.start_year,
                args.end_year,
                args.series_id,
                client,
            )
        _print_price_summary(price_result)
        return price_result.exit_code
    if args.command == "external-weather":
        if args.start_date > args.end_date:
            parser.error("start-date must not be after end-date")
        with NasaPowerClient() as client:
            weather_result = run_weather_collection(
                args.areas_config,
                args.data_root,
                args.start_date,
                args.end_date,
                client,
            )
        _print_weather_summary(weather_result)
        return weather_result.exit_code
    if args.command == "features":
        feature_result = _build_weekly_feature_batch(
            data_root=args.data_root,
            weather_run_id=args.weather_run,
            price_run_ids=args.price_runs,
            areas_path=args.areas_config,
            production_stats_path=args.production_stats,
            policy_events_path=args.policy_events,
            supply_signals_path=args.supply_signals,
            output_root=args.output_root,
        )
        _print_feature_summary(feature_result)
        return 0
    raise AssertionError(f"unhandled command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
