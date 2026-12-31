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

import numpy as np
import pandas as pd

from herb_price_pipeline.features.weekly_panel import WeeklyPanel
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
    counts = frame.groupby("series_id", sort=False, dropna=False)[
        list(_IDENTITY_FIELDS[1:])
    ].nunique(dropna=False)
    for series_id, row in counts.loc[counts.gt(1).any(axis=1)].iterrows():
        field = row.gt(1).idxmax()
        raise ValueError(f"identity changed within series {series_id!r}: {field}")


def _nonblank_physical_lines(stream: TextIO, run_id: str) -> Iterator[str]:
    state = "field_start"
    for physical_line_number, line in enumerate(stream, start=1):
        if not line.strip():
            raise ValueError(
                f"price run {run_id} contains a blank physical line at line {physical_line_number}"
            )
        # A plain record cannot enter a quoted field. Let csv.reader handle
        # delimiters directly, keeping the strict scan for quotes and bare CR.
        if state == "field_start" and '"' not in line and ("\r" not in line or line.endswith("\r\n")):
            yield line
            continue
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

    normalized = frame.reset_index(drop=True)
    for field in _IDENTITY_FIELDS:
        seen: set[str] = set()
        for row_number, value in enumerate(normalized[field], start=2):
            if not isinstance(value, str) or value not in seen:
                seen.add(_required_identity(value, field, row_number))

    if allow_missing_prices:
        # The public frame API also accepts mixed numeric and calendar types.
        normalized["quote_date"] = pd.to_datetime([
            _parse_quote_date(value, i) for i, value in enumerate(normalized["quote_date"], 2)
        ])
        normalized["price"] = [
            _parse_price(value, i, allow_missing=True) for i, value in enumerate(normalized["price"], 2)
        ]
    else:
        # The CSV reader produces strings. Parse each distinct spelling, including
        # precision and format checks, before mapping it back to every row.
        dates = normalized["quote_date"].drop_duplicates()
        prices = normalized["price"].drop_duplicates()
        normalized["quote_date"] = normalized["quote_date"].map({
            value: _parse_quote_date(value, i + 2) for i, value in dates.items()
        })
        normalized["price"] = normalized["price"].map({
            value: _parse_price(value, i + 2, allow_missing=False) for i, value in prices.items()
        })
    _validate_price_keys(normalized)
    return normalized


def _validate_price_keys(normalized: pd.DataFrame) -> None:
    duplicates = normalized.duplicated(["series_id", "quote_date"], keep=False)
    if duplicates.any():
        duplicate = normalized.loc[duplicates, ["series_id", "quote_date"]].iloc[0]
        raise ValueError(
            "duplicate series_id/quote_date row: "
            f"{duplicate['series_id']} {duplicate['quote_date'].date().isoformat()}"
        )
    _validate_identity_consistency(normalized)


def read_price_files(sources: Sequence[tuple[str, Path]]) -> pd.DataFrame:
    """Read immutable snapshots of explicitly identified official price batches."""

    if not sources:
        raise ValueError("sources must be a non-empty sequence")
    run_ids = [run_id for run_id, _ in sources]
    if len(set(run_ids)) != len(run_ids):
        raise ValueError("sources contains a duplicate run_id")
    rows: list[list[str]] = []
    for run_id, path in sources:
        _validate_run_id(run_id)
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"price run {run_id} is missing: {path}")
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(
                    _nonblank_physical_lines(stream, run_id),
                    strict=True,
                )
                if next(reader, None) != CSV_FIELDS:
                    raise ValueError(
                        f"price run {run_id} has invalid columns; expected exact CSV_FIELDS order"
                    )
                for line_number, row in enumerate(reader, start=2):
                    if len(row) != len(CSV_FIELDS):
                        raise ValueError(f"price run {run_id} row {line_number} has the wrong column count")
                    rows.append(row)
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
    # The input has an exact seven-day calendar. A gap breaks a run even
    # when the first observation after it equals the price before it.
    values = series.to_numpy(dtype=float)
    positions = np.arange(len(values))
    changed = np.r_[True, values[1:] != values[:-1]]
    start = np.maximum.accumulate(np.where(changed, positions, 0))
    return pd.Series(np.where(np.isnan(values), np.nan, positions - start), index=series.index)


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
        if np.isinf(frame[field].to_numpy(dtype=float)).any():
            raise ValueError(f"derived feature {field} must be finite or missing")


def _derive_one_series(series_weekly: pd.DataFrame) -> pd.DataFrame:
    series_weekly = series_weekly.sort_values("week_end", kind="stable").set_index("week_end")
    calendar = pd.date_range(series_weekly.index.min(), series_weekly.index.max(), freq="W-SUN")
    close = series_weekly["price_close"].reindex(calendar)
    derived = {f"price_lag_{lag}w": close.shift(lag) for lag in PRICE_LAGS}
    for window in ROLLING_WINDOWS:
        rolling = close.rolling(window=window, min_periods=1)
        derived[f"price_rolling_mean_{window}w"] = rolling.mean()
        derived[f"price_rolling_std_{window}w"] = rolling.std(ddof=0)
    derived["weeks_since_last_price_change"] = _weeks_since_change(close)
    derived["target_price_1w"] = close.shift(-1)
    derived["target_price_4w"] = close.shift(-4)

    # Align derived values back to observed dates only.
    observed = pd.DataFrame(derived).reindex(series_weekly.index)
    return pd.concat([series_weekly, observed], axis=1).reset_index()


def _derive_panel(weekly: pd.DataFrame, panel: WeeklyPanel) -> pd.DataFrame:
    close = panel.values(weekly.price_close)
    for lag in PRICE_LAGS:
        weekly[f"price_lag_{lag}w"] = panel.observed(close.shift(lag))
    for window in ROLLING_WINDOWS:
        rolling = close.rolling(window=window, min_periods=1)
        weekly[f"price_rolling_mean_{window}w"] = panel.observed(rolling.mean())
        weekly[f"price_rolling_std_{window}w"] = panel.observed(rolling.std(ddof=0))
    # A gap resets each column independently, including when the same price resumes.
    positions = np.arange(len(close))[:, None]
    changed = close.ne(close.shift()).to_numpy()
    reset = np.maximum.accumulate(np.where(changed, positions, 0), axis=0)
    weekly["weeks_since_last_price_change"] = (positions - reset)[panel.rows, panel.columns]
    for horizon in (1, 4):
        weekly[f"target_price_{horizon}w"] = panel.observed(close.shift(-horizon))
    return weekly


def build_weekly_price_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Aggregate daily prices to observed Sunday-ended weeks without leakage.

    A complete calendar-week index is used internally for exact lags, targets,
    and rolling windows. Synthetic gap weeks are removed before returning.
    Rolling standard deviations use the population convention (``ddof=0``).
    """

    normalized = _normalize_prices(frame, allow_missing_prices=True)
    return _aggregate_normalized_prices(normalized)


def _aggregate_normalized_prices(normalized: pd.DataFrame) -> pd.DataFrame:
    """Aggregate the already validated output of read_price_files or _normalize_prices."""
    daily = normalized.loc[normalized["price"].notna(), [*_IDENTITY_FIELDS, "quote_date", "price"]].copy()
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
        panel = WeeklyPanel.for_frame(weekly, "series_id")
        if panel is None:
            derived = [
                _derive_one_series(series_weekly)
                for _, series_weekly in weekly.groupby("series_id", sort=True, observed=True)
            ]
            result = pd.concat(derived, ignore_index=True)
        else:
            result = _derive_panel(weekly, panel)
    result = result.loc[:, _OUTPUT_COLUMNS]
    for field in _NUMERIC_OUTPUT_COLUMNS:
        result[field] = result[field].astype("float64")
    _assert_finite_features(result)
    return result.sort_values(["series_id", "week_end"], kind="stable").reset_index(drop=True)
