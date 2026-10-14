from pathlib import Path
from types import SimpleNamespace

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
