import argparse
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from herb_price_pipeline import cli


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
