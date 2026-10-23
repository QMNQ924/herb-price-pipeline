from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.features.prices import (
    PRICE_LAGS,
    ROLLING_WINDOWS,
    build_weekly_price_features,
    read_price_runs,
)
from herb_price_pipeline.storage import CSV_FIELDS


RUN_A = "20260101T000000Z"
RUN_B = "20260102T000000Z"


def _row(
    *,
    series_id: str = "series-a",
    herb: str = "党参",
    market: str = "亳州",
    origin: str = "甘肃",
    specification: str = "统",
    quote_date: str = "2024-01-07",
    price: str = "10",
) -> dict[str, str]:
    return {
        "source": "zyctd",
        "series_id": series_id,
        "herb": herb,
        "market": market,
        "origin": origin,
        "specification": specification,
        "quote_date": quote_date,
        "price": price,
        "unit": "",
        "unit_status": "unknown",
        "fetched_at": "2026-01-01T00:00:00+00:00",
        "raw_path": "data/raw/example.json",
        "raw_sha256": "a" * 64,
    }


def _write_run(
    data_root: Path,
    run_id: str,
    rows: list[dict[str, str]],
    *,
    fieldnames: list[str] | None = None,
) -> Path:
    path = data_root / "processed" / run_id / "prices.csv"
    path.parent.mkdir(parents=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames or CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _feature_row(frame: pd.DataFrame, series_id: str, week_end: str) -> pd.Series:
    matched = frame.loc[
        (frame["series_id"] == series_id)
        & (frame["week_end"] == pd.Timestamp(week_end))
    ]
    assert len(matched) == 1
    return matched.iloc[0]


def test_read_price_runs_reads_only_explicit_bom_batches_and_concatenates(tmp_path: Path) -> None:
    _write_run(tmp_path, RUN_A, [_row(quote_date="2024-01-07", price="10.5")])
    _write_run(tmp_path, RUN_B, [_row(quote_date="2024-01-14", price="11")])
    # A malformed unselected batch proves the loader does not scan processed/ implicitly.
    unselected = tmp_path / "processed" / "20260103T000000Z" / "prices.csv"
    unselected.parent.mkdir(parents=True)
    unselected.write_text("not,a,price,file\n", encoding="utf-8")

    result = read_price_runs(tmp_path, [RUN_B, RUN_A])

    assert result["quote_date"].tolist() == [pd.Timestamp("2024-01-14"), pd.Timestamp("2024-01-07")]
    assert result["price"].tolist() == [11.0, 10.5]
    assert list(result.columns) == CSV_FIELDS


def test_read_price_runs_rejects_empty_selection() -> None:
    with pytest.raises(ValueError, match="run_ids.*empty"):
        read_price_runs(Path("unused"), [])


def test_read_price_runs_rejects_missing_or_unsafe_run(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="run_id"):
        read_price_runs(tmp_path, ["../escaped"])
    with pytest.raises(FileNotFoundError, match=RUN_A):
        read_price_runs(tmp_path, [RUN_A])


@pytest.mark.parametrize(
    "fieldnames",
    [
        [field for field in CSV_FIELDS if field != "price"],
        [*CSV_FIELDS, "unexpected"],
        list(reversed(CSV_FIELDS)),
    ],
)
def test_read_price_runs_requires_the_exact_price_csv_contract(
    tmp_path: Path, fieldnames: list[str]
) -> None:
    row = _row()
    materialized = {field: row.get(field, "extra") for field in fieldnames}
    _write_run(tmp_path, RUN_A, [materialized], fieldnames=fieldnames)

    with pytest.raises(ValueError, match="columns"):
        read_price_runs(tmp_path, [RUN_A])


@pytest.mark.parametrize("quote_date", ["2024/01/07", "2024-1-7", "2024-02-30", ""])
def test_read_price_runs_rejects_non_iso_or_invalid_dates(
    tmp_path: Path, quote_date: str
) -> None:
    _write_run(tmp_path, RUN_A, [_row(quote_date=quote_date)])

    with pytest.raises(ValueError, match="quote_date"):
        read_price_runs(tmp_path, [RUN_A])


@pytest.mark.parametrize("price", ["NaN", "Infinity", "-Infinity", "not-a-number", "0", "-1"])
def test_read_price_runs_rejects_non_finite_or_non_positive_prices(
    tmp_path: Path, price: str
) -> None:
    _write_run(tmp_path, RUN_A, [_row(price=price)])

    with pytest.raises(ValueError, match="price"):
        read_price_runs(tmp_path, [RUN_A])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("series_id", ""),
        ("series_id", "../series"),
        ("herb", " "),
        ("market", "亳州 "),
        ("origin", "甘肃\n"),
        ("specification", "\x00统"),
    ],
)
def test_read_price_runs_rejects_empty_or_malformed_identity_fields(
    tmp_path: Path, field: str, value: str
) -> None:
    row = _row()
    row[field] = value
    _write_run(tmp_path, RUN_A, [row])

    with pytest.raises(ValueError, match=field):
        read_price_runs(tmp_path, [RUN_A])


@pytest.mark.parametrize("second_price", ["10", "11"])
def test_read_price_runs_rejects_every_duplicate_series_date_across_batches(
    tmp_path: Path, second_price: str
) -> None:
    _write_run(tmp_path, RUN_A, [_row(price="10")])
    _write_run(tmp_path, RUN_B, [_row(price=second_price)])

    with pytest.raises(ValueError, match="duplicate.*series_id.*quote_date"):
        read_price_runs(tmp_path, [RUN_A, RUN_B])


def test_read_price_runs_rejects_identity_changes_within_a_series(tmp_path: Path) -> None:
    _write_run(
        tmp_path,
        RUN_A,
        [
            _row(quote_date="2024-01-07"),
            _row(quote_date="2024-01-14", origin="新疆"),
        ],
    )

    with pytest.raises(ValueError, match="identity.*series-a"):
        read_price_runs(tmp_path, [RUN_A])


def test_build_weekly_price_features_aggregates_and_isolates_series() -> None:
    daily = _frame(
        [
            {**_row(quote_date="2023-12-31", price="10"), "price": 10.0},
            {**_row(quote_date="2024-01-01", price="11"), "price": 11.0},
            {**_row(quote_date="2024-01-06", price="12"), "price": 12.0},
            # The last row of the week is missing; close must remain the last valid value.
            {**_row(quote_date="2024-01-07", price=""), "price": np.nan},
            {**_row(quote_date="2024-01-08", price="13"), "price": 13.0},
            {**_row(quote_date="2024-01-21", price="13"), "price": 13.0},
            {**_row(quote_date="2024-01-28", price="15"), "price": 15.0},
            {**_row(quote_date="2024-02-04", price="16"), "price": 16.0},
            {
                **_row(
                    series_id="series-b",
                    herb="黄芪",
                    quote_date="2023-12-31",
                    price="100",
                ),
                "price": 100.0,
            },
            {
                **_row(
                    series_id="series-b",
                    herb="黄芪",
                    quote_date="2024-01-07",
                    price="110",
                ),
                "price": 110.0,
            },
        ]
    )

    weekly = build_weekly_price_features(daily)

    assert PRICE_LAGS == (1, 2, 4, 8, 13)
    assert ROLLING_WINDOWS == (4, 8, 13)
    assert weekly[["series_id", "week_end"]].values.tolist() == sorted(
        weekly[["series_id", "week_end"]].values.tolist()
    )
    row = _feature_row(weekly, "series-a", "2024-01-07")
    assert row["price_close"] == 12.0
    assert row["price_mean"] == 11.5
    assert row["price_min"] == 11.0
    assert row["price_max"] == 12.0
    assert row["price_lag_1w"] == 10.0
    assert row["price_rolling_mean_4w"] == 11.0
    assert row["price_rolling_std_4w"] == 1.0  # population std, ddof=0
    assert row["target_price_1w"] == 13.0
    assert row["target_price_4w"] == 16.0
    assert _feature_row(weekly, "series-b", "2024-01-07")["price_lag_1w"] == 100.0
    assert _feature_row(weekly, "series-a", "2024-01-21")["weeks_since_last_price_change"] == 1
    assert _feature_row(weekly, "series-a", "2024-01-28")["weeks_since_last_price_change"] == 0


def test_lags_and_targets_require_exact_calendar_week_endpoints() -> None:
    daily = _frame(
        [
            {**_row(quote_date="2024-01-07", price="10"), "price": 10.0},
            {**_row(quote_date="2024-01-21", price="12"), "price": 12.0},
            {**_row(quote_date="2024-02-04", price="14"), "price": 14.0},
        ]
    )

    weekly = build_weekly_price_features(daily)

    first = _feature_row(weekly, "series-a", "2024-01-07")
    middle = _feature_row(weekly, "series-a", "2024-01-21")
    last = _feature_row(weekly, "series-a", "2024-02-04")
    assert pd.isna(first["target_price_1w"])
    assert pd.isna(middle["price_lag_1w"])
    assert middle["price_lag_2w"] == 10.0
    assert first["target_price_4w"] == 14.0
    assert last["price_lag_4w"] == 10.0


def test_long_gap_does_not_create_rows_or_leak_into_lags_targets_or_rolling() -> None:
    daily = _frame(
        [
            {**_row(quote_date="2024-01-07", price="10"), "price": 10.0},
            {**_row(quote_date="2025-08-17", price="20"), "price": 20.0},
        ]
    )

    weekly = build_weekly_price_features(daily)

    assert weekly["week_end"].tolist() == [pd.Timestamp("2024-01-07"), pd.Timestamp("2025-08-17")]
    early = weekly.iloc[0]
    late = weekly.iloc[1]
    assert pd.isna(late["price_lag_1w"])
    assert pd.isna(early["target_price_1w"])
    assert pd.isna(early["target_price_4w"])
    assert late["price_rolling_mean_4w"] == 20.0
    assert late["price_rolling_std_4w"] == 0.0


def test_build_weekly_price_features_drops_all_missing_price_weeks() -> None:
    daily = _frame(
        [
            {**_row(quote_date="2024-01-07", price=""), "price": np.nan},
            {**_row(quote_date="2024-01-14", price="12"), "price": 12.0},
        ]
    )

    weekly = build_weekly_price_features(daily)

    assert weekly["week_end"].tolist() == [pd.Timestamp("2024-01-14")]


def test_build_weekly_price_features_rejects_duplicates_and_identity_changes() -> None:
    duplicate = _frame(
        [
            {**_row(quote_date="2024-01-07", price="10"), "price": 10.0},
            {**_row(quote_date="2024-01-07", price="11"), "price": 11.0},
        ]
    )
    changed = _frame(
        [
            {**_row(quote_date="2024-01-07", price="10"), "price": 10.0},
            {**_row(quote_date="2024-01-14", origin="新疆", price="11"), "price": 11.0},
        ]
    )

    with pytest.raises(ValueError, match="duplicate.*series_id.*quote_date"):
        build_weekly_price_features(duplicate)
    with pytest.raises(ValueError, match="identity.*series-a"):
        build_weekly_price_features(changed)
