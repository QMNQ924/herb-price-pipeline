import argparse
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from herb_price_pipeline import cli


ROOT = Path(__file__).parents[1]
WEATHER_RUN_ID = "20261016T120000000000Z"
PRICE_RUN_ID_ONE = "20261014T104104891034Z"
PRICE_RUN_ID_TWO = "20261015T072242518032Z"


def test_collect_argument_defaults_and_overrides() -> None:
    defaults = cli.build_parser().parse_args(["collect"])
    assert defaults.command == "collect"
    assert defaults.config == Path("config/series.json")
    assert defaults.data_root == Path("data")
    assert defaults.series_id is None
    assert defaults.start_year == 2020
    assert defaults.end_year >= 2020

    custom = cli.build_parser().parse_args(
        ["collect", "--config", "custom.json", "--data-root", "out", "--series-id", "first", "--start-year", "2019", "--end-year", "2021"]
    )
    assert (custom.config, custom.data_root, custom.series_id, custom.start_year, custom.end_year) == (
        Path("custom.json"), Path("out"), "first", 2019, 2021
    )


def test_external_weather_collect_argument_defaults_and_overrides() -> None:
    defaults = cli.build_parser().parse_args(
        [
            "external-weather",
            "collect",
            "--start-date",
            "2020-01-01",
            "--end-date",
            "2026-10-15",
        ]
    )

    assert defaults.command == "external-weather"
    assert defaults.external_weather_command == "collect"
    assert defaults.areas_config == Path("config/external/production_areas.json")
    assert defaults.data_root == Path("data/external")
    assert defaults.start_date == date(2020, 1, 1)
    assert defaults.end_date == date(2026, 10, 15)

    custom = cli.build_parser().parse_args(
        [
            "external-weather",
            "collect",
            "--areas-config",
            "custom-areas.json",
            "--data-root",
            "custom-external",
            "--start-date",
            "2024-02-29",
            "--end-date",
            "2024-03-01",
        ]
    )
    assert (
        custom.areas_config,
        custom.data_root,
        custom.start_date,
        custom.end_date,
    ) == (
        Path("custom-areas.json"),
        Path("custom-external"),
        date(2024, 2, 29),
        date(2024, 3, 1),
    )


def test_external_weather_requires_nested_command() -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(["external-weather"])

    assert exc_info.value.code == 2


def test_feature_build_argument_defaults_and_overrides() -> None:
    defaults = cli.build_parser().parse_args(
        [
            "features",
            "build-weekly",
            "--weather-run",
            WEATHER_RUN_ID,
            "--price-runs",
            f"{PRICE_RUN_ID_ONE},{PRICE_RUN_ID_TWO}",
        ]
    )

    assert defaults.command == "features"
    assert defaults.features_command == "build-weekly"
    assert defaults.weather_run == WEATHER_RUN_ID
    assert defaults.price_runs == (PRICE_RUN_ID_ONE, PRICE_RUN_ID_TWO)
    assert defaults.data_root == Path("data")
    assert defaults.output_root == Path("data/features")
    assert defaults.areas_config == Path("config/external/production_areas.json")
    assert defaults.production_stats == Path(
        "config/external/production_statistics.csv"
    )
    assert defaults.policy_events == Path("config/external/policy_events.csv")
    assert defaults.supply_signals == Path("config/external/supply_signals.csv")

    custom = cli.build_parser().parse_args(
        [
            "features",
            "build-weekly",
            "--weather-run",
            "20261017T010203Z",
            "--price-runs",
            "20261017T010203000004Z",
            "--data-root",
            "custom-data",
            "--output-root",
            "custom-output",
            "--areas-config",
            "custom-areas.json",
            "--production-stats",
            "custom-production.csv",
            "--policy-events",
            "custom-policies.csv",
            "--supply-signals",
            "custom-supply.csv",
        ]
    )
    assert (
        custom.weather_run,
        custom.price_runs,
        custom.data_root,
        custom.output_root,
        custom.areas_config,
        custom.production_stats,
        custom.policy_events,
        custom.supply_signals,
    ) == (
        "20261017T010203Z",
        ("20261017T010203000004Z",),
        Path("custom-data"),
        Path("custom-output"),
        Path("custom-areas.json"),
        Path("custom-production.csv"),
        Path("custom-policies.csv"),
        Path("custom-supply.csv"),
    )


def test_features_requires_nested_command(capsys) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(["features"])

    assert exc_info.value.code == 2
    assert "{build-weekly}" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "missing_option"),
    [
        (["--price-runs", PRICE_RUN_ID_ONE], "--weather-run"),
        (["--weather-run", WEATHER_RUN_ID], "--price-runs"),
    ],
)
def test_feature_build_requires_run_arguments(
    arguments: list[str], missing_option: str, capsys
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(["features", "build-weekly", *arguments])

    assert exc_info.value.code == 2
    assert missing_option in capsys.readouterr().err


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("", "price-runs must contain at least one run ID"),
        (",", "price-runs entries must not be empty"),
        (f"{PRICE_RUN_ID_ONE},", "price-runs entries must not be empty"),
        (f",{PRICE_RUN_ID_ONE}", "price-runs entries must not be empty"),
        (
            f"{PRICE_RUN_ID_ONE}, {PRICE_RUN_ID_TWO}",
            "price-runs entries must not have leading or trailing whitespace",
        ),
        (
            f" {PRICE_RUN_ID_ONE}",
            "price-runs entries must not have leading or trailing whitespace",
        ),
        (
            f"{PRICE_RUN_ID_ONE},{PRICE_RUN_ID_ONE}",
            "price-runs entries must be unique",
        ),
    ],
)
def test_feature_build_rejects_invalid_price_run_lists(
    value: str, message: str, capsys
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(
            [
                "features",
                "build-weekly",
                "--weather-run",
                WEATHER_RUN_ID,
                "--price-runs",
                value,
            ]
        )

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err


@pytest.mark.parametrize(
    ("option", "value", "message"),
    [
        (
            "--weather-run",
            "bad",
            "run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ",
        ),
        (
            "--weather-run",
            "20260230T120000000000Z",
            "run_id must contain a valid calendar timestamp",
        ),
        (
            "--weather-run",
            "../20261016T120000000000Z",
            "run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ",
        ),
        (
            "--weather-run",
            "20261016T120000000000Z\n",
            "run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ",
        ),
        (
            "--price-runs",
            "bad",
            "run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ",
        ),
        (
            "--price-runs",
            "20261301T120000000000Z",
            "run_id must contain a valid calendar timestamp",
        ),
        (
            "--price-runs",
            "20261016T120000000000Z/child",
            "run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ",
        ),
        (
            "--price-runs",
            "20261016T120000000000Z\x00",
            "run_id must match YYYYMMDDTHHMMSSZ or YYYYMMDDTHHMMSSffffffZ",
        ),
    ],
)
def test_feature_build_rejects_unsafe_run_ids_before_side_effects(
    option: str, value: str, message: str, monkeypatch, capsys
) -> None:
    def fail_builder(**_):
        pytest.fail("invalid run IDs must not call the feature builder")

    monkeypatch.setattr(cli, "_build_weekly_feature_batch", fail_builder)
    arguments = [
        "features",
        "build-weekly",
        "--weather-run",
        WEATHER_RUN_ID,
        "--price-runs",
        PRICE_RUN_ID_ONE,
    ]
    arguments[arguments.index(option) + 1] = value

    with pytest.raises(SystemExit) as exc_info:
        cli.main(arguments)

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
    assert "Traceback" not in captured.err


def test_run_id_adapter_uses_stable_argparse_error() -> None:
    with pytest.raises(
        argparse.ArgumentTypeError,
        match=(
            "^run_id must contain a valid calendar timestamp$"
        ),
    ):
        cli._run_id("20260230T120000000000Z")


def test_feature_build_main_dispatches_and_prints_artifact_paths(
    monkeypatch, capsys
) -> None:
    calls = []

    def fake_build(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            csv_path=Path("data/features/run/weekly_features.csv"),
            manifest_path=Path("data/features/run/manifest.json"),
            quality_path=Path("data/features/run/quality.json"),
        )

    monkeypatch.setattr(cli, "_build_weekly_feature_batch", fake_build)
    monkeypatch.setattr(
        cli,
        "NasaPowerClient",
        lambda: pytest.fail("feature build must not create NasaPowerClient"),
    )
    monkeypatch.setattr(
        cli,
        "ZyctdClient",
        lambda: pytest.fail("feature build must not create ZyctdClient"),
    )

    exit_code = cli.main(
        [
            "features",
            "build-weekly",
            "--weather-run",
            WEATHER_RUN_ID,
            "--price-runs",
            f"{PRICE_RUN_ID_ONE},{PRICE_RUN_ID_TWO}",
            "--data-root",
            "custom-data",
            "--output-root",
            "custom-output",
            "--areas-config",
            "custom-areas.json",
            "--production-stats",
            "custom-production.csv",
            "--policy-events",
            "custom-policies.csv",
            "--supply-signals",
            "custom-supply.csv",
        ]
    )

    assert exit_code == 0
    assert calls == [
        {
            "data_root": Path("custom-data"),
            "weather_run_id": WEATHER_RUN_ID,
            "price_run_ids": (PRICE_RUN_ID_ONE, PRICE_RUN_ID_TWO),
            "areas_path": Path("custom-areas.json"),
            "production_stats_path": Path("custom-production.csv"),
            "policy_events_path": Path("custom-policies.csv"),
            "supply_signals_path": Path("custom-supply.csv"),
            "output_root": Path("custom-output"),
        }
    ]
    assert capsys.readouterr().out.splitlines() == [
        str(Path("data/features/run/weekly_features.csv")),
        str(Path("data/features/run/manifest.json")),
        str(Path("data/features/run/quality.json")),
    ]


def test_feature_build_invalid_price_runs_stop_before_builder_side_effects(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        cli,
        "_build_weekly_feature_batch",
        lambda **_: pytest.fail("invalid arguments must not call the builder"),
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.main(
            [
                "features",
                "build-weekly",
                "--weather-run",
                WEATHER_RUN_ID,
                "--price-runs",
                f"{PRICE_RUN_ID_ONE},{PRICE_RUN_ID_ONE}",
            ]
        )

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "price-runs entries must be unique" in captured.err


def test_cli_import_and_existing_commands_do_not_load_feature_stack() -> None:
    script = """
import sys
from pathlib import Path
from types import SimpleNamespace

from herb_price_pipeline import cli

for module_name in ("herb_price_pipeline.features.builder", "pandas"):
    assert module_name not in sys.modules, module_name

class Client:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

cli.ZyctdClient = Client
cli.NasaPowerClient = Client
cli.run_collection = lambda *_: SimpleNamespace(
    run_id="20261016T120000000000Z",
    exit_code=0,
    csv_path=Path("prices.csv"),
    report_path=Path("price-quality.json"),
    report={"series": []},
)
cli.run_weather_collection = lambda *_: SimpleNamespace(
    run_id="20261016T120000000000Z",
    exit_code=0,
    csv_path=Path("daily_weather.csv"),
    report_path=Path("weather-quality.json"),
    report={"areas": []},
)

assert cli.main(["collect"]) == 0
for module_name in ("herb_price_pipeline.features.builder", "pandas"):
    assert module_name not in sys.modules, module_name

assert cli.main([
    "external-weather",
    "collect",
    "--start-date",
    "2026-10-14",
    "--end-date",
    "2026-10-15",
]) == 0
for module_name in ("herb_price_pipeline.features.builder", "pandas"):
    assert module_name not in sys.modules, module_name
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(ROOT / "src"), environment.get("PYTHONPATH", "")]
    )

    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr


def test_readme_documents_actual_weather_artifact_layout() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert (
        "raw/weather/<采集日期>/<weather_run_id>/<production_area_id>.json"
        in readme
    )
    assert "processed/weather/<weather_run_id>/daily_weather.csv" in readme
    assert "raw/<采集日期>/<weather_run_id>/<production_area_id>.json" not in readme
    assert "processed/<weather_run_id>/daily_weather.csv" not in readme


@pytest.mark.parametrize(
    "value",
    [
        "20200101",
        "2020-01-01T00:00:00",
        "2020-02-30",
        "2020-1-01",
    ],
)
def test_external_weather_invalid_date_exits_through_argparse(
    value: str, capsys
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(
            [
                "external-weather",
                "collect",
                "--start-date",
                value,
                "--end-date",
                "2026-10-15",
            ]
        )

    assert exc_info.value.code == 2
    assert "date must use YYYY-MM-DD" in capsys.readouterr().err


def test_iso_date_raises_argparse_error_with_stable_message() -> None:
    with pytest.raises(
        argparse.ArgumentTypeError,
        match="^date must use YYYY-MM-DD$",
    ):
        cli._iso_date("20200101")


def test_main_prints_summary_returns_exit_and_closes_client(monkeypatch, capsys) -> None:
    events = []

    class OwnedClient:
        def __enter__(self):
            events.append("enter")
            return self

        def __exit__(self, *_):
            events.append("close")

    def fake_run(config_path, data_root, start_year, end_year, series_id, client):
        events.append((config_path, data_root, start_year, end_year, series_id, client))
        return SimpleNamespace(
            run_id="20261014T123456123456Z",
            exit_code=1,
            csv_path=Path("out/prices.csv"),
            report_path=Path("out/quality.json"),
            report={"series": [{"series_id": "first", "status": "success"}, {"series_id": "second", "status": "failed", "error": "bad secret"}]},
        )

    monkeypatch.setattr(cli, "ZyctdClient", OwnedClient)
    monkeypatch.setattr(
        cli,
        "NasaPowerClient",
        lambda: pytest.fail("price collection must not create NasaPowerClient"),
    )
    monkeypatch.setattr(cli, "run_collection", fake_run)

    exit_code = cli.main(["collect", "--config", "custom.json", "--data-root", "out", "--start-year", "2020", "--end-year", "2021"])

    assert exit_code == 1
    assert events[0] == "enter" and events[-1] == "close"
    assert events[1][:5] == (Path("custom.json"), Path("out"), 2020, 2021, None)
    assert isinstance(events[1][5], OwnedClient)
    output = capsys.readouterr().out
    for value in ("20261014T123456123456Z", "first success", "second failed", str(Path("out/prices.csv")), str(Path("out/quality.json"))):
        assert value in output
    assert "bad secret" not in output


def test_weather_main_dispatches_prints_safe_summary_and_closes_client(
    monkeypatch, capsys
) -> None:
    events = []

    class OwnedWeatherClient:
        def __enter__(self):
            events.append("weather-enter")
            return self

        def __exit__(self, *_):
            events.append("weather-close")

    def fake_run(
        areas_path, data_root, start_date, end_date, client
    ):
        events.append(
            (areas_path, data_root, start_date, end_date, client)
        )
        return SimpleNamespace(
            run_id="20261023T123456123456Z",
            exit_code=1,
            csv_path=Path("out/daily_weather.csv"),
            report_path=Path("out/quality.json"),
            report={
                "areas": [
                    {"area_id": "gansu-minxian", "status": "success"},
                    {
                        "area_id": "gansu-weiyuan",
                        "status": "failed",
                        "error": "secret response body",
                        "request_url": "https://example.invalid/private",
                    },
                ]
            },
        )

    monkeypatch.setattr(cli, "NasaPowerClient", OwnedWeatherClient)
    monkeypatch.setattr(
        cli,
        "ZyctdClient",
        lambda: pytest.fail("weather collection must not create ZyctdClient"),
    )
    monkeypatch.setattr(cli, "run_weather_collection", fake_run)

    exit_code = cli.main(
        [
            "external-weather",
            "collect",
            "--areas-config",
            "custom-areas.json",
            "--data-root",
            "out",
            "--start-date",
            "2020-01-01",
            "--end-date",
            "2026-10-15",
        ]
    )

    assert exit_code == 1
    assert events[0] == "weather-enter" and events[-1] == "weather-close"
    assert events[1][:4] == (
        Path("custom-areas.json"),
        Path("out"),
        date(2020, 1, 1),
        date(2026, 10, 15),
    )
    assert isinstance(events[1][4], OwnedWeatherClient)
    assert capsys.readouterr().out.splitlines() == [
        "20261023T123456123456Z",
        "gansu-minxian success",
        "gansu-weiyuan failed",
        str(Path("out/daily_weather.csv")),
        str(Path("out/quality.json")),
    ]


def test_weather_main_rejects_descending_date_range_before_side_effects(
    monkeypatch, capsys
) -> None:
    calls = []

    def create_client():
        calls.append("client")
        pytest.fail("invalid date range must not create NasaPowerClient")

    def fake_run(*_):
        calls.append("runner")
        pytest.fail("invalid date range must not call run_weather_collection")

    monkeypatch.setattr(cli, "NasaPowerClient", create_client)
    monkeypatch.setattr(cli, "run_weather_collection", fake_run)

    with pytest.raises(SystemExit) as exc_info:
        cli.main(
            [
                "external-weather",
                "collect",
                "--start-date",
                "2026-10-16",
                "--end-date",
                "2026-10-15",
            ]
        )

    captured = capsys.readouterr()
    assert exc_info.value.code == 2
    assert calls == []
    assert captured.out == ""
    assert "start-date must not be after end-date" in captured.err
    assert "Traceback" not in captured.err


def test_weather_main_closes_client_and_propagates_runner_exception(
    monkeypatch, capsys
) -> None:
    events = []
    failure = RuntimeError("runner failed")

    class OwnedWeatherClient:
        def __enter__(self):
            events.append("enter")
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            events.append(("exit", exc_type, exc_value, traceback))

    def fake_run(*args):
        events.append(("run", args[-1]))
        raise failure

    monkeypatch.setattr(cli, "NasaPowerClient", OwnedWeatherClient)
    monkeypatch.setattr(cli, "run_weather_collection", fake_run)

    with pytest.raises(RuntimeError) as exc_info:
        cli.main(
            [
                "external-weather",
                "collect",
                "--start-date",
                "2026-10-14",
                "--end-date",
                "2026-10-15",
            ]
        )

    assert exc_info.value is failure
    assert events[0] == "enter"
    assert events[1][0] == "run"
    assert isinstance(events[1][1], OwnedWeatherClient)
    assert events[2][0:3] == ("exit", RuntimeError, failure)
    assert capsys.readouterr().out == ""


def test_weather_main_propagates_client_close_exception_without_summary(
    monkeypatch, capsys
) -> None:
    events = []
    close_failure = RuntimeError("close failed")

    class FailingCloseClient:
        def __enter__(self):
            events.append("enter")
            return self

        def __exit__(self, *_):
            events.append("exit")
            raise close_failure

    def fake_run(*args):
        events.append(("run", args[-1]))
        return SimpleNamespace(
            run_id="20261023T123456123456Z",
            exit_code=0,
            csv_path=Path("out/daily_weather.csv"),
            report_path=Path("out/quality.json"),
            report={"areas": []},
        )

    monkeypatch.setattr(cli, "NasaPowerClient", FailingCloseClient)
    monkeypatch.setattr(cli, "run_weather_collection", fake_run)

    with pytest.raises(RuntimeError) as exc_info:
        cli.main(
            [
                "external-weather",
                "collect",
                "--start-date",
                "2026-10-14",
                "--end-date",
                "2026-10-15",
            ]
        )

    assert exc_info.value is close_failure
    assert events[0] == "enter"
    assert events[1][0] == "run"
    assert isinstance(events[1][1], FailingCloseClient)
    assert events[2] == "exit"
    assert capsys.readouterr().out == ""
