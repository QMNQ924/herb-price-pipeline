from __future__ import annotations

import csv
import math
import unicodedata
import warnings
from collections.abc import Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

import pandas as pd

from herb_price_pipeline.storage import CSV_FIELDS, _validate_run_id


PRICE_LAGS = (1, 2, 4, 8, 13)
ROLLING_WINDOWS = (4, 8, 13)

_IDENTITY_FIELDS = ("series_id", "herb", "market", "origin", "specification")
_REQUIRED_FEATURE_FIELDS = (*_IDENTITY_FIELDS, "quote_date", "price")
_AGGREGATE_FIELDS = ("price_close", "price_mean", "price_min", "price_max")
_OUTPUT_COLUMNS = [
    *_IDENTITY_FIELDS,
    "week_end",
    *_AGGREGATE_FIELDS,
    *(f"price_lag_{lag}w" for lag in PRICE_LAGS),
    *(
        field
        for window in ROLLING_WINDOWS
        for field in (
            f"price_rolling_mean_{window}w",
            f"price_rolling_std_{window}w",
        )
    ),
    "weeks_since_last_price_change",
    "target_price_1w",
    "target_price_4w",
]
_NUMERIC_OUTPUT_COLUMNS = [
    column for column in _OUTPUT_COLUMNS if column not in [*_IDENTITY_FIELDS, "week_end"]
]


def _required_identity(value: Any, field: str, row_number: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"row {row_number} {field} must be text")
    if not value or value != value.strip():
        raise ValueError(f"row {row_number} {field} must be non-empty without surrounding whitespace")
    if any(unicodedata.category(character).startswith("C") for character in value):
        raise ValueError(f"row {row_number} {field} contains a control character")
    if field == "series_id":
        try:
            from herb_price_pipeline.storage import _validate_series_id

            _validate_series_id(value)
        except ValueError as exc:
            raise ValueError(f"row {row_number} series_id is invalid: {exc}") from exc
    return value


def _parse_quote_date(value: Any, row_number: int) -> pd.Timestamp:
    parsed: date
    if isinstance(value, pd.Timestamp):
        if pd.isna(value) or value.tzinfo is not None or value != value.normalize():
            raise ValueError(f"row {row_number} quote_date must be an unzoned calendar date")
        parsed = value.date()
    elif isinstance(value, datetime):
        if value.tzinfo is not None or value.time() != datetime.min.time():
            raise ValueError(f"row {row_number} quote_date must be an unzoned calendar date")
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"row {row_number} quote_date is invalid: {value!r}") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"row {row_number} quote_date must use YYYY-MM-DD")
    else:
        raise ValueError(f"row {row_number} quote_date is invalid: {value!r}")
    return pd.Timestamp(parsed)


def _parse_price(value: Any, row_number: int, *, allow_missing: bool) -> float:
    if allow_missing and pd.isna(value):
        return math.nan
    if isinstance(value, bool):
        raise ValueError(f"row {row_number} price is invalid: {value!r}")
    try:
        parsed = Decimal(str(value))
        as_float = float(parsed)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(f"row {row_number} price is invalid: {value!r}") from exc
    if (
        not parsed.is_finite()
        or not math.isfinite(as_float)
        or parsed <= 0
        or as_float <= 0
    ):
        raise ValueError(f"row {row_number} price must be finite and positive: {value!r}")
    if Decimal(str(as_float)) != parsed:
        raise ValueError(
            f"row {row_number} price cannot be represented as float without precision loss"
        )
    return as_float


def _validate_identity_consistency(frame: pd.DataFrame) -> None:
    for series_id, rows in frame.groupby("series_id", sort=False, dropna=False):
        for field in _IDENTITY_FIELDS[1:]:
            if rows[field].nunique(dropna=False) != 1:
                raise ValueError(f"identity changed within series {series_id!r}: {field}")


def _nonblank_physical_lines(stream: TextIO, run_id: str) -> Iterator[str]:
    state = "field_start"
    for physical_line_number, line in enumerate(stream, start=1):
        if not line.strip():
            raise ValueError(
                f"price run {run_id} contains a blank physical line at line {physical_line_number}"
            )
        offset = 0
        while offset < len(line):
            character = line[offset]
            is_newline = character == "\n"
            if character == "\r":
                if offset + 1 >= len(line) or line[offset + 1] != "\n":
                    raise ValueError(
                        f"price run {run_id} is not valid CSV near physical line {physical_line_number}"
                    )
                is_newline = True
                offset += 1

            if state == "quoted":
                if character == '"':
                    state = "after_quote"
            elif is_newline:
                state = "field_start"
            elif state == "field_start":
                if character == '"':
                    state = "quoted"
                elif character != ",":
                    state = "unquoted"
            elif state == "unquoted":
                if character == '"':
                    raise ValueError(
                        f"price run {run_id} is not valid CSV near physical line {physical_line_number}"
                    )
                if character == ",":
                    state = "field_start"
            elif state == "after_quote":
                if character == '"':
                    state = "quoted"
                elif character == ",":
                    state = "field_start"
                else:
                    raise ValueError(
                        f"price run {run_id} is not valid CSV near physical line {physical_line_number}"
                    )
            offset += 1
        yield line
    if state == "quoted":
        raise ValueError(f"price run {run_id} is not valid CSV: unterminated quoted field")


def _normalize_prices(frame: pd.DataFrame, *, allow_missing_prices: bool) -> pd.DataFrame:
    missing = [field for field in _REQUIRED_FEATURE_FIELDS if field not in frame.columns]
    if missing:
        raise ValueError(f"price data is missing required columns: {missing}")

    normalized = frame.copy().reset_index(drop=True)
    for row_number, index in enumerate(normalized.index, start=2):
        for field in _IDENTITY_FIELDS:
            normalized.at[index, field] = _required_identity(
                normalized.at[index, field], field, row_number
            )
        normalized.at[index, "quote_date"] = _parse_quote_date(
            normalized.at[index, "quote_date"], row_number
        )
        normalized.at[index, "price"] = _parse_price(
            normalized.at[index, "price"], row_number, allow_missing=allow_missing_prices
        )

    normalized["quote_date"] = pd.to_datetime(normalized["quote_date"])
    normalized["price"] = pd.to_numeric(normalized["price"], errors="raise")
    duplicates = normalized.duplicated(["series_id", "quote_date"], keep=False)
    if duplicates.any():
        duplicate = normalized.loc[duplicates, ["series_id", "quote_date"]].iloc[0]
        raise ValueError(
            "duplicate series_id/quote_date row: "
            f"{duplicate['series_id']} {duplicate['quote_date'].date().isoformat()}"
        )
    _validate_identity_consistency(normalized)
    return normalized


def read_price_files(sources: Sequence[tuple[str, Path]]) -> pd.DataFrame:
    """Read immutable snapshots of explicitly identified official price batches."""

    if not sources:
        raise ValueError("sources must be a non-empty sequence")
    run_ids = [run_id for run_id, _ in sources]
    if len(set(run_ids)) != len(run_ids):
        raise ValueError("sources contains a duplicate run_id")
    rows: list[dict[str, str]] = []
    for run_id, path in sources:
        _validate_run_id(run_id)
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"price run {run_id} is missing: {path}")
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(
                    _nonblank_physical_lines(stream, run_id),
                    strict=True,
                )
                if reader.fieldnames != CSV_FIELDS:
                    raise ValueError(
                        f"price run {run_id} has invalid columns; expected exact CSV_FIELDS order"
                    )
                for line_number, row in enumerate(reader, start=2):
                    if None in row or any(value is None for value in row.values()):
                        raise ValueError(f"price run {run_id} row {line_number} has the wrong column count")
                    rows.append(dict(row))
        except (UnicodeError, csv.Error) as exc:
            raise ValueError(f"price run {run_id} could not be decoded as a valid CSV") from exc

    if not rows:
        raise ValueError("selected price runs contain no data rows")
    normalized = _normalize_prices(pd.DataFrame(rows, columns=CSV_FIELDS), allow_missing_prices=False)
    return normalized.loc[:, CSV_FIELDS]


def read_price_runs(data_root: Path, run_ids: Sequence[str]) -> pd.DataFrame:
    """Read only explicitly selected official price batches.

    The collector's exact CSV contract is required so a schema drift cannot be
    silently interpreted as training data.
    """

    if isinstance(run_ids, (str, bytes)) or not run_ids:
        raise ValueError("run_ids must be a non-empty sequence")
    if len(set(run_ids)) != len(run_ids):
        raise ValueError("run_ids contains a duplicate run_id")
    return read_price_files(
        [
            (run_id, Path(data_root) / "processed" / run_id / "prices.csv")
            for run_id in run_ids
        ]
    )


def _weeks_since_change(series: pd.Series) -> pd.Series:
    result = pd.Series(index=series.index, dtype="float64")
    previous_price: float | None = None
    latest_change: pd.Timestamp | None = None
    for week_end, value in series.items():
        if pd.isna(value):
            previous_price = None
            latest_change = None
            continue
        current_price = float(value)
        if previous_price is None or current_price != previous_price:
            latest_change = pd.Timestamp(week_end)
        if latest_change is None:  # pragma: no cover - guarded by the branch above
            raise AssertionError("latest change must exist for an observed price")
        result.at[week_end] = (pd.Timestamp(week_end) - latest_change).days // 7
        previous_price = current_price
    return result


def _empty_weekly_features() -> pd.DataFrame:
    columns: dict[str, pd.Series] = {
        field: pd.Series(dtype="object") for field in _IDENTITY_FIELDS
    }
    columns["week_end"] = pd.Series(dtype="datetime64[ns]")
    columns.update(
        {
            field: pd.Series(dtype="float64")
            for field in _NUMERIC_OUTPUT_COLUMNS
        }
    )
    return pd.DataFrame(columns).loc[:, _OUTPUT_COLUMNS]


def _assert_finite_features(frame: pd.DataFrame) -> None:
    for field in _NUMERIC_OUTPUT_COLUMNS:
        values = frame[field]
        invalid = values.notna() & ~values.map(math.isfinite)
        if invalid.any():
            raise ValueError(f"derived feature {field} must be finite or missing")


def _derive_one_series(series_weekly: pd.DataFrame) -> pd.DataFrame:
    series_weekly = series_weekly.sort_values("week_end", kind="stable").set_index("week_end")
    calendar = pd.date_range(series_weekly.index.min(), series_weekly.index.max(), freq="W-SUN")
    complete = series_weekly.reindex(calendar)
    complete.index.name = "week_end"
    observed = complete["price_close"].notna()

    for lag in PRICE_LAGS:
        complete[f"price_lag_{lag}w"] = complete["price_close"].shift(lag)
    for window in ROLLING_WINDOWS:
        rolling = complete["price_close"].rolling(window=window, min_periods=1)
        complete[f"price_rolling_mean_{window}w"] = rolling.mean()
        complete[f"price_rolling_std_{window}w"] = rolling.std(ddof=0)
    complete["weeks_since_last_price_change"] = _weeks_since_change(complete["price_close"])
    complete["target_price_1w"] = complete["price_close"].shift(-1)
    complete["target_price_4w"] = complete["price_close"].shift(-4)

    identity = series_weekly.iloc[0]
    for field in _IDENTITY_FIELDS:
        complete[field] = identity[field]
    return complete.loc[observed].reset_index()


def build_weekly_price_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Aggregate daily prices to observed Sunday-ended weeks without leakage.

    A complete calendar-week index is used internally for exact lags, targets,
    and rolling windows. Synthetic gap weeks are removed before returning.
    Rolling standard deviations use the population convention (``ddof=0``).
    """

    normalized = _normalize_prices(frame, allow_missing_prices=True)
    daily = normalized.loc[normalized["price"].notna()].copy()
    if daily.empty:
        return _empty_weekly_features()
    daily = daily.sort_values(["series_id", "quote_date"], kind="stable")
    grouped = daily.groupby(
        [
            "series_id",
            "herb",
            "market",
            "origin",
            "specification",
            pd.Grouper(key="quote_date", freq="W-SUN"),
        ],
        sort=True,
        observed=True,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        weekly = grouped["price"].agg(
            price_close="last",
            price_mean="mean",
            price_min="min",
            price_max="max",
        ).reset_index()
    weekly = weekly.rename(columns={"quote_date": "week_end"})

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        derived = [
            _derive_one_series(series_weekly)
            for _, series_weekly in weekly.groupby("series_id", sort=True, observed=True)
        ]
    result = pd.concat(derived, ignore_index=True)
    result = result.loc[:, _OUTPUT_COLUMNS]
    for field in _NUMERIC_OUTPUT_COLUMNS:
        result[field] = result[field].astype("float64")
    _assert_finite_features(result)
    return result.sort_values(["series_id", "week_end"], kind="stable").reset_index(drop=True)
