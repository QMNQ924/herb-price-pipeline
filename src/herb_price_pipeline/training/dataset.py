from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from herb_price_pipeline.features.builder import _split_for_week, _stable_output_columns
from herb_price_pipeline.features.prices import PRICE_LAGS, ROLLING_WINDOWS
from herb_price_pipeline.features.quality import assert_no_future_information
from herb_price_pipeline.features.weather import WEEKLY_WEATHER_FEATURES


TARGETS = {"target_price_1w": 1, "target_price_4w": 4}
IDENTITIES = ("series_id", "herb", "market", "origin", "specification")
FEATURE_SETS = ("price", "price_weather", "all")


@dataclass(frozen=True)
class Dataset:
    frame: pd.DataFrame
    manifest: dict
    path: Path
    csv_sha256: str
    manifest_sha256: str


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _read_frame(content: bytes, manifest: dict) -> pd.DataFrame:
    """Keep raw tokens until schema checks finish, including blanks and signed zero."""
    if b'"' not in content and b"\x00" not in content and b"\r" not in content and b"\n" in content:
        # The normal exporter uses plain LF records. Before using pandas' C
        # reader, guard against its short-row padding and duplicate header repair.
        lines = content.removesuffix(b"\n").split(b"\n")
        header = lines[0].decode("utf-8-sig").split(",")
        width = len(header) - 1
        limit = csv.field_size_limit()
        if (width > 0 and len(lines) > 1 and all(header) and len(set(header)) == len(header)
                and header == manifest.get("output_columns")
                and all(len(line) <= limit and line.count(b",") == width for line in lines)):
            if len(lines) - 1 != manifest.get("output_rows"):
                raise ValueError("feature CSV row count does not match manifest or is empty")
            del lines
            return pd.read_csv(io.BytesIO(content), dtype=str, na_filter=False, skip_blank_lines=False,
                               quoting=csv.QUOTE_NONE, encoding="utf-8-sig", engine="c", low_memory=False)
    try:
        records = list(csv.reader(io.StringIO(content.decode("utf-8-sig")), strict=True))
    except csv.Error as exc:
        raise ValueError(f"invalid feature CSV: {exc}") from exc
    if not records or not records[0] or len(set(records[0])) != len(records[0]):
        raise ValueError("feature CSV header is empty or duplicated")
    header, rows = records[0], records[1:]
    if header != manifest.get("output_columns") or any(len(row) != len(header) for row in rows):
        raise ValueError("feature CSV columns do not match manifest")
    if not rows or len(rows) != manifest.get("output_rows"):
        raise ValueError("feature CSV row count does not match manifest or is empty")
    return pd.DataFrame(rows, columns=header)


def load_dataset(path: Path, *, allow_inference: bool = False) -> Dataset:
    """Validate a batch, rejecting inference-only input from training by default."""
    path = Path(path).resolve()
    content = path.read_bytes()
    manifest_content = path.with_name("manifest.json").read_bytes()
    manifest = json.loads(manifest_content.decode("utf-8-sig"))
    if not isinstance(manifest, dict) or (
        manifest.get("schema") != "herb-price-weekly-features"
        or manifest.get("schema_version") != 1
        or manifest.get("week_definition") != "W-SUN"
        or manifest.get("split_column") != "split"
        or manifest.get("target_columns") != list(TARGETS)
    ):
        raise ValueError("unsupported feature manifest schema")
    purpose = manifest.get("purpose", "training")
    if purpose not in ("training", "inference"):
        raise ValueError("unsupported feature manifest purpose")
    inference = purpose == "inference"
    if inference and not allow_inference:
        raise ValueError("inference feature batches cannot be used for training or evaluation")
    digest = sha256(content)
    if digest != manifest.get("output_sha256"):
        raise ValueError("feature CSV SHA-256 does not match manifest")
    if path.name != manifest.get("output_path"):
        raise ValueError("feature CSV name does not match manifest output_path")
    frame = _read_frame(content, manifest)
    required = {*IDENTITIES, "production_area_id", "week_end", "split", "price_close", *TARGETS,
                *(f"price_lag_{lag}w" for lag in PRICE_LAGS),
                *(f"price_rolling_mean_{window}w" for window in ROLLING_WINDOWS)}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"feature CSV is missing required columns: {sorted(missing)}")
    _, expected_features, _ = _stable_output_columns(frame)
    if expected_features != manifest.get("feature_columns"):
        raise ValueError("manifest feature_columns must exclude identities, targets and audit fields")
    for column in IDENTITIES:
        if any(not value or value != value.strip() for value in frame[column].unique()):
            raise ValueError(f"{column} must be non-empty text without surrounding whitespace")
    if not frame.week_end.str.fullmatch(r"\d{4}-\d{2}-\d{2}").all():
        raise ValueError("week_end must use YYYY-MM-DD")
    frame["week_end"] = pd.to_datetime(frame.week_end, format="%Y-%m-%d", errors="raise")
    if inference:
        correct_split = frame["split"].eq("inference")
    else:
        split_by_date = {
            day: _split_for_week(day, i + 2) for i, day in frame.week_end.drop_duplicates().items()
        }
        correct_split = frame["split"].eq(frame.week_end.map(split_by_date))
    if not correct_split.all():
        raise ValueError("split does not match fixed chronological boundaries")
    boolean_fields = {c for c in expected_features if c.endswith("_missing")} | {
        "policy_insurance_support", "context_policy_insurance_support",
        "context_policy_has_explicit_subsidy",
    }
    for column in [*expected_features, *TARGETS]:
        # csv.reader supplies only strings, with "" (never null) for blanks.
        # Parse repeated representations once, then restore every row by code.
        codes, distinct = pd.factorize(frame[column], sort=False)
        values = pd.Series(distinct)
        if column in boolean_fields:
            if not values.isin(["", "true", "false", "True", "False", "0", "1"]).all():
                raise ValueError(f"{column} must be boolean or missing")
            values = values.replace({"true": "1", "false": "0", "True": "1", "False": "0"})
        try:
            numbers = pd.to_numeric(values.where(values.ne(""), np.nan), errors="raise").astype(float)
        except ValueError as exc:
            raise ValueError(f"{column} must be numeric or blank: {exc}") from exc
        if np.isinf(numbers.to_numpy()).any() or (numbers.isna() & values.ne("")).any():
            raise ValueError(f"{column} must be finite or blank")
        frame[column] = numbers.to_numpy()[codes]
    for column in ["price_close", *TARGETS]:
        if (frame[column].dropna() <= 0).any():
            raise ValueError(f"{column} must be positive")
    if frame.price_close.isna().any():
        raise ValueError("price_close must not be missing")
    for column in frame.columns:
        if column.endswith(("_known_from", "_period_end")):
            frame[column] = frame[column].where(frame[column].ne(""), np.nan)
    assert_no_future_information(frame, inference=inference)
    frame = frame.sort_values(["week_end", "series_id"], kind="stable").reset_index(drop=True)
    return Dataset(frame, manifest, path, digest, sha256(manifest_content))


def feature_columns(data: Dataset, feature_set: str) -> list[str]:
    if feature_set not in FEATURE_SETS:
        raise ValueError(f"unknown feature set: {feature_set}")
    columns = data.manifest["feature_columns"]
    if feature_set == "all":
        return list(columns)
    weather = {*WEEKLY_WEATHER_FEATURES, "weather_missing"} if feature_set == "price_weather" else set()
    return [c for c in columns if c.startswith("price_") or c == "weeks_since_last_price_change" or c in weather]


def merge_2025_training(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Merge the validated 2025 holdout and rebuild exact-week labels in memory.

    Never alter the source feature batch. Labels may cross the old 2024/2025
    boundary, but must remain within the effective train or test partition.
    """
    result = frame.copy()
    result.loc[result.split.eq("validation"), "split"] = "train"
    lookup = result.set_index(["series_id", "week_end"])
    restored = {}
    for column, horizon in TARGETS.items():
        keys = pd.MultiIndex.from_arrays([
            result.series_id, result.week_end + pd.to_timedelta(7 * horizon, unit="D"),
        ], names=["series_id", "week_end"])
        future = lookup.reindex(keys)
        same_partition = future["split"].to_numpy() == result["split"].to_numpy()
        values = np.where(same_partition, future.price_close.to_numpy(), np.nan)
        restored[column] = int((result.split.eq("train") & result[column].isna() & pd.notna(values)).sum())
        result[column] = values
    assert_no_future_information(result)
    return result, restored
