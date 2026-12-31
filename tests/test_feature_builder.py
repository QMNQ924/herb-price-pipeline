from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.external.storage import WEATHER_FIELDS
from herb_price_pipeline.features.builder import (
    FeatureBuildResult,
    build_weekly_feature_batch,
)
from herb_price_pipeline.features.prices import PRICE_LAGS, ROLLING_WINDOWS
from herb_price_pipeline.features.quality import (
    assert_no_future_information,
    build_feature_quality,
)
from herb_price_pipeline.features.slow_variables import (
    CONTEXT_PRODUCTION_FEATURES,
    PRODUCTION_FEATURES,
)
from herb_price_pipeline.features.weather import WEEKLY_WEATHER_FEATURES
from herb_price_pipeline.storage import CSV_FIELDS, PROJECT_ROOT


PRICE_RUN = "20261020T010203000001Z"
WEATHER_RUN = "20261020T010203000002Z"
OUTPUT_RUN_A = "20261020T010203000003Z"
OUTPUT_RUN_B = "20261020T010203000004Z"

PRODUCTION_HEADERS = (
    "record_id",
    "herb",
    "origin",
    "region_code",
    "feature_scope",
    "metric",
    "value",
    "unit",
    "period_start",
    "period_end",
    "published_at",
    "known_from",
    "source_org",
    "source_title",
    "source_url",
)
POLICY_HEADERS = (
    "record_id",
    "herb",
    "origin",
    "region_code",
    "applicability",
    "policy_type",
    "published_at",
    "known_from",
    "effective_start",
    "effective_end",
    "subsidy_yuan_per_mu",
    "budget_yuan",
    "minimum_area_mu",
    "insurance_support",
    "evidence_level",
    "source_org",
    "source_title",
    "source_url",
)
SUPPLY_HEADERS = (
    "record_id",
    "herb",
    "origin",
    "region_code",
    "signal_date",
    "known_from",
    "metric",
    "value",
    "unit",
    "source_level",
    "source_org",
    "source_title",
    "source_url",
)


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    """Keep raw-evidence fixtures on the project drive on Windows.

    Production raw references are deliberately project-root relative and cannot
    cross drive letters.  Pytest's global temporary root can live on C: while
    the checkout lives on D:, so this module needs a same-drive sandbox.
    """

    root = PROJECT_ROOT / ".codex-tmp" / "feature-builder-tests"
    root.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="case-", dir=root))
    try:
        yield path
    finally:
        shutil.rmtree(path)


@dataclass(frozen=True)
class FixturePaths:
    data_root: Path
    output_root: Path
    areas_path: Path
    production_path: Path
    policy_path: Path
    supply_path: Path
    price_raw_path: Path
    weather_raw_path: Path


def test_features_package_exports_builder_and_quality_api() -> None:
    from herb_price_pipeline import features

    assert features.build_weekly_feature_batch is build_weekly_feature_batch
    assert features.assert_no_future_information is assert_no_future_information


def _relative_to_project(path: Path, project_root: Path = PROJECT_ROOT) -> str:
    return Path(os.path.relpath(path.resolve(), project_root.resolve())).as_posix()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(
    path: Path,
    fields: tuple[str, ...] | list[str],
    rows: list[dict[str, str]],
    *,
    bom: bool = True,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = "utf-8-sig" if bom else "utf-8"
    with path.open("w", encoding=encoding, newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_fixture(
    tmp_path: Path,
    *,
    price_dates: tuple[str, ...] = (
        "2024-12-22",
        "2024-12-29",
        "2025-01-05",
        "2025-12-28",
        "2026-01-04",
        "2026-12-27",
    ),
    second_series_dates: tuple[str, ...] = (),
    project_root: Path = PROJECT_ROOT,
) -> FixturePaths:
    data_root = tmp_path / "data"
    output_root = tmp_path / "features"
    config_root = tmp_path / "config"
    price_raw = data_root / "raw" / "2026-10-20" / PRICE_RUN / "dangshen-gansu-test.json"
    weather_raw = (
        data_root
        / "external"
        / "raw"
        / "weather"
        / "2026-10-20"
        / WEATHER_RUN
        / "gansu-weiyuan.json"
    )
    price_raw.parent.mkdir(parents=True)
    weather_raw.parent.mkdir(parents=True)
    price_raw.write_bytes(b'{"kind":"price"}\n')
    weather_raw.write_bytes(b'{"kind":"weather"}\n')
    price_raw_sha = _sha256(price_raw)
    weather_raw_sha = _sha256(weather_raw)

    price_rows: list[dict[str, str]] = []
    for index, quote_date in enumerate(price_dates):
        price_rows.append(
            {
                "source": "fixture",
                "series_id": "dangshen-gansu-test",
                "herb": "党参",
                "market": "亳州",
                "origin": "甘肃",
                "specification": "统",
                "quote_date": quote_date,
                "price": str(10 + index),
                "unit": "元",
                "unit_status": "verified",
                "fetched_at": "2026-10-20T01:02:03+00:00",
                "raw_path": _relative_to_project(price_raw, project_root),
                "raw_sha256": price_raw_sha,
            }
        )
    for index, quote_date in enumerate(second_series_dates):
        second_price_raw = (
            data_root
            / "raw"
            / "2026-10-20"
            / PRICE_RUN
            / "dangshen-gansu-second.json"
        )
        second_price_raw.parent.mkdir(parents=True, exist_ok=True)
        second_price_raw.write_bytes(b'{"kind":"price-second"}\n')
        price_rows.append(
            {
                **price_rows[0],
                "series_id": "dangshen-gansu-second",
                "quote_date": quote_date,
                "price": str(20 + index),
                "raw_path": _relative_to_project(second_price_raw, project_root),
                "raw_sha256": _sha256(second_price_raw),
            }
        )
    _write_csv(
        data_root / "processed" / PRICE_RUN / "prices.csv",
        CSV_FIELDS,
        price_rows,
    )

    weather_rows: list[dict[str, str]] = []
    for week_index, week_end_text in enumerate(price_dates):
        week_end = pd.Timestamp(week_end_text)
        monday = week_end - pd.Timedelta(days=6)
        for day_offset in range(7):
            day = monday + pd.Timedelta(days=day_offset)
            temperature = 10 + week_index
            weather_rows.append(
                {
                    "area_id": "gansu-weiyuan",
                    "weather_date": day.date().isoformat(),
                    "temperature_mean_c": str(temperature),
                    "temperature_max_c": str(temperature + 4),
                    "temperature_min_c": str(temperature - 4),
                    "precipitation_mm": "1" if day_offset == 2 else "0",
                    "relative_humidity_pct": "60",
                    "wind_speed_m_s": "2",
                    "solar_radiation_kwh_m2_day": "4",
                    "fetched_at": "2026-10-20T01:02:03+00:00",
                    "raw_path": _relative_to_project(weather_raw, project_root),
                    "raw_sha256": weather_raw_sha,
                }
            )
    _write_csv(
        data_root / "external" / "processed" / "weather" / WEATHER_RUN / "daily_weather.csv",
        WEATHER_FIELDS,
        weather_rows,
    )

    areas_path = config_root / "production_areas.json"
    areas_path.parent.mkdir(parents=True, exist_ok=True)
    areas_path.write_text(
        json.dumps(
            {
                "mappings": [
                    {
                        "herb": "党参",
                        "origin": "甘肃",
                        "status": "resolved",
                        "reason": None,
                        "areas": [
                            {
                                "area_id": "gansu-weiyuan",
                                "province": "甘肃省",
                                "city": "定西市",
                                "county": "渭源县",
                                "region_code": "CN-GS-DX-WY",
                                "latitude": 35.13649,
                                "longitude": 104.21536,
                                "coordinate_system": "WGS84",
                                "coordinate_source_url": "https://example.com/coordinate",
                                "coordinate_retrieved_at": "2026-10-16",
                                "weight": 1.0,
                                "mapping_precision": "county_proxy",
                                "mapping_basis": "fixture",
                                "source_url": "https://example.com/mapping",
                            }
                        ],
                    },
                    {
                        "herb": "白术",
                        "origin": "安徽",
                        "status": "unresolved",
                        "reason": "公开证据不足",
                        "areas": [],
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    production_path = config_root / "production_statistics.csv"
    _write_csv(
        production_path,
        PRODUCTION_HEADERS,
        [
            {
                "record_id": "prod-dangshen-gansu-2023",
                "herb": "党参",
                "origin": "甘肃",
                "region_code": "CN-GS",
                "feature_scope": "origin_level",
                "metric": "planted_area",
                "value": "1000",
                "unit": "mu",
                "period_start": "2023-01-01",
                "period_end": "2023-12-31",
                "published_at": "2024-03-01",
                "known_from": "2024-03-01",
                "source_org": "fixture",
                "source_title": "fixture",
                "source_url": "https://example.com/production",
            }
        ],
        bom=False,
    )
    policy_path = config_root / "policy_events.csv"
    _write_csv(
        policy_path,
        POLICY_HEADERS,
        [
            {
                "record_id": "policy-dangshen-gansu",
                "herb": "党参",
                "origin": "甘肃",
                "region_code": "CN-GS",
                "applicability": "origin_level",
                "policy_type": "insurance_eligibility",
                "published_at": "2024-01-01",
                "known_from": "2024-01-01",
                "effective_start": "2024-01-01",
                "effective_end": "",
                "subsidy_yuan_per_mu": "",
                "budget_yuan": "",
                "minimum_area_mu": "",
                "insurance_support": "true",
                "evidence_level": "eligibility_only",
                "source_org": "fixture",
                "source_title": "fixture",
                "source_url": "https://example.com/policy",
            }
        ],
        bom=False,
    )
    supply_path = config_root / "supply_signals.csv"
    _write_csv(
        supply_path,
        SUPPLY_HEADERS,
        [
            {
                "record_id": "supply-dangshen-gansu",
                "herb": "党参",
                "origin": "甘肃",
                "region_code": "CN-GS-DX-MX",
                "signal_date": "2025-12-29",
                "known_from": "2026-01-01",
                "metric": "arrival",
                "value": "32",
                "unit": "tonne",
                "source_level": "merchant_report",
                "source_org": "fixture",
                "source_title": "fixture",
                "source_url": "https://example.com/supply",
            }
        ],
        bom=False,
    )
    return FixturePaths(
        data_root=data_root,
        output_root=output_root,
        areas_path=areas_path,
        production_path=production_path,
        policy_path=policy_path,
        supply_path=supply_path,
        price_raw_path=price_raw,
        weather_raw_path=weather_raw,
    )


def _build(
    paths: FixturePaths,
    run_id: str = OUTPUT_RUN_A,
    *,
    price_run_ids: tuple[str, ...] = (PRICE_RUN,),
) -> FeatureBuildResult:
    return build_weekly_feature_batch(
        data_root=paths.data_root,
        weather_run_id=WEATHER_RUN,
        price_run_ids=price_run_ids,
        areas_path=paths.areas_path,
        production_stats_path=paths.production_path,
        policy_events_path=paths.policy_path,
        supply_signals_path=paths.supply_path,
        output_root=paths.output_root,
        run_id=run_id,
    )


def test_build_weekly_feature_batch_is_deterministic_auditable_and_split_safe(
    tmp_path: Path,
) -> None:
    paths = _write_fixture(tmp_path)
    input_snapshots = {
        path: path.read_bytes()
        for path in (
            paths.areas_path,
            paths.production_path,
            paths.policy_path,
            paths.supply_path,
            paths.price_raw_path,
            paths.weather_raw_path,
        )
    }

    first = _build(paths, OUTPUT_RUN_A)
    second = _build(paths, OUTPUT_RUN_B)

    assert first.csv_path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert first.csv_path.read_bytes() == second.csv_path.read_bytes()
    assert first.manifest["output_sha256"] == second.manifest["output_sha256"]
    assert first.manifest["output_sha256"] == _sha256(first.csv_path)
    assert first.manifest["schema"] == "herb-price-weekly-features"
    assert first.manifest["schema_version"] == 1
    assert first.manifest["week_definition"] == "W-SUN"
    assert first.manifest["price_run_ids"] == [PRICE_RUN]
    assert first.manifest["weather_run_id"] == WEATHER_RUN
    assert first.manifest["target_columns"] == ["target_price_1w", "target_price_4w"]
    feature_columns = set(first.manifest["feature_columns"])
    expected_price_features = {
        "price_close",
        "price_mean",
        "price_min",
        "price_max",
        "weeks_since_last_price_change",
        *(f"price_lag_{lag}w" for lag in PRICE_LAGS),
        *(
            field
            for window in ROLLING_WINDOWS
            for field in (f"price_rolling_mean_{window}w", f"price_rolling_std_{window}w")
        ),
    }
    expected_slow_features = {
        *(PRODUCTION_FEATURES.values()),
        *(CONTEXT_PRODUCTION_FEATURES.values()),
        "active_policy_count",
        "policy_subsidy_yuan_per_mu_max",
        "policy_subsidy_yuan_per_mu_sum",
        "policy_insurance_support",
        "policy_weeks_since_latest_effective_start",
        "context_policy_count",
        "context_policy_has_explicit_subsidy",
        "context_policy_insurance_support",
        "supply_arrival_tonne",
        "supply_arrival_tonne_weeks_since_last_record",
    }
    expected_slow_features.update(
        column for column in first.manifest["output_columns"] if column.endswith("_missing")
    )
    assert expected_price_features <= feature_columns
    assert set(WEEKLY_WEATHER_FEATURES) <= feature_columns
    assert expected_slow_features <= feature_columns
    assert set(first.manifest["derived_columns"]) <= feature_columns
    assert not feature_columns.intersection(first.manifest["target_columns"])
    assert "split" not in feature_columns
    assert not feature_columns.intersection(first.manifest["identity_columns"])
    assert not feature_columns.intersection(first.manifest["audit_columns"])
    assert "supply_arrival_tonne_source_level" in first.manifest["audit_columns"]
    assert not any(column.endswith("_known_from") for column in feature_columns)
    assert first.manifest["raw_artifacts"]["count"] == 2
    assert {item["sha256"] for item in first.manifest["raw_artifacts"]["artifacts"]} == {
        _sha256(paths.price_raw_path),
        _sha256(paths.weather_raw_path),
    }
    input_roles = {item["role"] for item in first.manifest["inputs"]}
    assert input_roles == {
        "price_csv",
        "weather_csv",
        "production_areas",
        "production_statistics",
        "policy_events",
        "supply_signals",
    }
    assert all(not Path(item["path"]).is_absolute() for item in first.manifest["inputs"])
    assert all(item["path_base"] == "project_root" for item in first.manifest["inputs"])
    for item in first.manifest["inputs"]:
        assert (PROJECT_ROOT / item["path"]).resolve().is_file()
    assert first.manifest["data_range"] == {
        "start": "2024-12-22",
        "end": "2026-12-27",
    }
    assert first.manifest["code_version"]["package"] == "herb-price-pipeline"
    assert first.manifest["code_version"]["version"] == "0.1.0"
    assert first.manifest["code_version"]["runtime"] == {
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
    }
    source_hash = first.manifest["code_version"]["source_tree_sha256"]
    assert len(source_hash) == 64 and set(source_hash) <= set("0123456789abcdef")
    from herb_price_pipeline.features import builder

    package_root = Path(builder.__file__).resolve().parents[1]
    independent_digest = hashlib.sha256()
    for source_path in sorted(
        package_root.rglob("*.py"),
        key=lambda path: path.relative_to(package_root).as_posix(),
    ):
        relative = source_path.relative_to(package_root).as_posix().encode("utf-8")
        independent_digest.update(len(relative).to_bytes(8, "big"))
        independent_digest.update(relative)
        independent_digest.update(hashlib.sha256(source_path.read_bytes()).digest())
    assert source_hash == independent_digest.hexdigest()

    frame = pd.read_csv(first.csv_path, encoding="utf-8-sig", keep_default_na=False)
    assert frame.columns[:8].tolist() == [
        "series_id",
        "herb",
        "market",
        "origin",
        "specification",
        "production_area_id",
        "week_end",
        "split",
    ]
    assert frame.columns[-2:].tolist() == ["target_price_1w", "target_price_4w"]
    assert set(frame.loc[frame["week_end"] <= "2024-12-29", "split"]) == {"train"}
    assert set(frame.loc[frame["week_end"].between("2025-01-05", "2025-12-28"), "split"]) == {
        "validation"
    }
    assert set(frame.loc[frame["week_end"].between("2026-01-04", "2026-12-27"), "split"]) == {
        "test"
    }
    csv_text = first.csv_path.read_text(encoding="utf-8-sig")
    assert "NaN" not in csv_text and "Infinity" not in csv_text
    assert ",True," not in csv_text and ",False," not in csv_text
    assert ",true," in csv_text or ",false," in csv_text

    assert first.quality["series_count"] == 1
    assert first.quality["row_count"] == 6
    assert first.quality["split_counts"] == {"train": 2, "validation": 2, "test": 2}
    assert first.quality["mapping_counts"] == {"resolved": 1, "unresolved": 1}
    assert first.quality["mapping_warnings"][0]["herb"] == "白术"
    assert first.quality["supply_source_tier_counts"] == {"merchant_report": 1}
    assert first.quality["min_week_end"] == "2024-12-22"
    assert first.quality["max_week_end"] == "2026-12-27"
    assert first.quality["weather_coverage"]["available_rows"] == 6
    assert first.quality["target_availability"]["target_price_1w"]["available"] == 1
    assert first.quality["series_last_price_dates"] == {
        "dangshen-gansu-test": "2026-12-27"
    }
    assert first.quality["external_last_dates"] == {
        "weather": "2026-12-27",
        "production": "2024-03-01",
        "policy": "2024-01-01",
        "supply": "2026-01-01",
    }
    assert set(first.quality["missing_rates"]) == set(frame.columns)
    assert all(path.read_bytes() == content for path, content in input_snapshots.items())


@pytest.mark.parametrize(
    ("transition", "price_dates", "expected_cross_split_sources"),
    [
        (
            "train-to-validation",
            (
                "2024-12-01",
                "2024-12-08",
                "2024-12-22",
                "2024-12-29",
                "2025-01-05",
            ),
            {"target_price_1w": "2024-12-29", "target_price_4w": "2024-12-08"},
        ),
        (
            "validation-to-test",
            (
                "2025-11-30",
                "2025-12-07",
                "2025-12-21",
                "2025-12-28",
                "2026-01-04",
            ),
            {"target_price_1w": "2025-12-28", "target_price_4w": "2025-12-07"},
        ),
    ],
)
def test_builder_masks_targets_that_cross_split_boundaries(
    tmp_path: Path,
    transition: str,
    price_dates: tuple[str, ...],
    expected_cross_split_sources: dict[str, str],
) -> None:
    paths = _write_fixture(tmp_path, price_dates=price_dates)

    result = _build(paths)
    frame = pd.read_csv(result.csv_path, encoding="utf-8-sig")

    for target, source_week in expected_cross_split_sources.items():
        value = frame.loc[frame["week_end"] == source_week, target].iloc[0]
        assert pd.isna(value), f"{transition} leaked through {target}"
    for target in ("target_price_1w", "target_price_4w"):
        assert result.quality["target_availability"][target]["available"] == int(
            frame[target].notna().sum()
        )
        for split in ("train", "validation", "test"):
            subset = frame.loc[frame["split"] == split, target]
            assert result.quality["target_availability"][target]["by_split"][split] == {
                "available": int(subset.notna().sum()),
                "missing": int(subset.isna().sum()),
            }


def test_assert_no_future_information_requires_split_and_rejects_cross_split_target(
    tmp_path: Path,
) -> None:
    paths = _write_fixture(
        tmp_path,
        price_dates=("2024-12-22", "2024-12-29", "2025-01-05"),
    )
    frame = pd.read_csv(_build(paths).csv_path, encoding="utf-8-sig")

    with pytest.raises(ValueError, match="leakage-check columns.*split"):
        assert_no_future_information(frame.drop(columns="split"))

    cross_split = frame.copy()
    future_price = cross_split.loc[
        cross_split["week_end"] == "2025-01-05", "price_close"
    ].iloc[0]
    cross_split.loc[
        cross_split["week_end"] == "2024-12-29", "target_price_1w"
    ] = future_price
    with pytest.raises(ValueError, match="target_price_1w.*same split"):
        assert_no_future_information(cross_split)


def test_builder_rejects_missing_input_run_and_leaves_no_batch(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path)

    with pytest.raises(FileNotFoundError, match="price run"):
        build_weekly_feature_batch(
            data_root=paths.data_root,
            weather_run_id=WEATHER_RUN,
            price_run_ids=("20261020T010203000099Z",),
            areas_path=paths.areas_path,
            production_stats_path=paths.production_path,
            policy_events_path=paths.policy_path,
            supply_signals_path=paths.supply_path,
            output_root=paths.output_root,
            run_id=OUTPUT_RUN_A,
        )

    assert not (paths.output_root / OUTPUT_RUN_A).exists()


@pytest.mark.parametrize(
    "role",
    [
        "price_csv",
        "weather_csv",
        "production_areas",
        "production_statistics",
        "policy_events",
        "supply_signals",
    ],
)
def test_builder_uses_one_private_snapshot_for_each_mutating_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
) -> None:
    paths = _write_fixture(tmp_path)
    clean = _build(paths, OUTPUT_RUN_B)
    from herb_price_pipeline.features import builder

    role_paths = {
        "price_csv": paths.data_root / "processed" / PRICE_RUN / "prices.csv",
        "weather_csv": (
            paths.data_root
            / "external"
            / "processed"
            / "weather"
            / WEATHER_RUN
            / "daily_weather.csv"
        ),
        "production_areas": paths.areas_path,
        "production_statistics": paths.production_path,
        "policy_events": paths.policy_path,
        "supply_signals": paths.supply_path,
    }
    source = role_paths[role]
    snapshotted_bytes = source.read_bytes()
    original_input_record = builder._input_record
    mutated = False

    def mutate_after_snapshot(*args: object, **kwargs: object) -> object:
        nonlocal mutated
        record = original_input_record(*args, **kwargs)
        selected_role = args[0] if args else kwargs["role"]
        selected_path = Path(args[1] if len(args) > 1 else kwargs["path"])
        if selected_role == role and not mutated:
            selected_path.write_bytes(b"invalid source bytes written after snapshot\n")
            mutated = True
        return record

    monkeypatch.setattr(builder, "_input_record", mutate_after_snapshot)

    raced = _build(paths, OUTPUT_RUN_A)

    assert mutated
    assert raced.csv_path.read_bytes() == clean.csv_path.read_bytes()
    manifest_input = next(item for item in raced.manifest["inputs"] if item["role"] == role)
    assert manifest_input["sha256"] == hashlib.sha256(snapshotted_bytes).hexdigest()
    assert set(path.name for path in raced.csv_path.parent.iterdir()) == {
        "weekly_features.csv",
        "manifest.json",
        "quality.json",
    }


def test_builder_cleans_private_snapshots_and_reservation_after_snapshot_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _write_fixture(tmp_path)
    from herb_price_pipeline.features import builder

    original_input_record = builder._input_record

    def fail_after_first_snapshot(*args: object, **kwargs: object) -> object:
        record = original_input_record(*args, **kwargs)
        selected_role = args[0] if args else kwargs["role"]
        if selected_role == "weather_csv":
            raise RuntimeError("injected snapshot failure")
        return record

    monkeypatch.setattr(builder, "_input_record", fail_after_first_snapshot)

    with pytest.raises(RuntimeError, match="injected snapshot failure"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))
    assert not (paths.output_root / ".runs").exists()


def test_builder_rejects_mismatched_raw_hash_and_cleans_temporary_state(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path)
    price_csv = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
    with price_csv.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row["raw_sha256"] = "0" * 64
    _write_csv(price_csv, CSV_FIELDS, rows)

    with pytest.raises(ValueError, match="raw artifact SHA-256 mismatch"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))


@pytest.mark.parametrize("source", ["price", "weather"])
def test_builder_rejects_raw_path_traversal(tmp_path: Path, source: str) -> None:
    paths = _write_fixture(tmp_path)
    if source == "price":
        path = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
        fields = CSV_FIELDS
    else:
        path = (
            paths.data_root
            / "external"
            / "processed"
            / "weather"
            / WEATHER_RUN
            / "daily_weather.csv"
        )
        fields = WEATHER_FIELDS
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[0]["raw_path"] = "../outside.json"
    _write_csv(path, fields, rows)

    with pytest.raises(ValueError, match="raw_path.*selected .* raw root"):
        _build(paths)


@pytest.mark.parametrize(
    ("source", "wrong_component"),
    [
        ("price", "run"),
        ("price", "date"),
        ("price", "series"),
        ("weather", "run"),
        ("weather", "date"),
        ("weather", "area"),
    ],
)
def test_builder_binds_raw_evidence_to_selected_run_date_and_identity(
    tmp_path: Path,
    source: str,
    wrong_component: str,
) -> None:
    paths = _write_fixture(tmp_path)
    if source == "price":
        input_csv = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
        fields = CSV_FIELDS
        run_id = "20261020T010203999991Z" if wrong_component == "run" else PRICE_RUN
        run_date = "2026-10-19" if wrong_component == "date" else "2026-10-20"
        identity = "different-series" if wrong_component == "series" else "dangshen-gansu-test"
        wrong_raw = paths.data_root / "raw" / run_date / run_id / f"{identity}.json"
    else:
        input_csv = (
            paths.data_root
            / "external"
            / "processed"
            / "weather"
            / WEATHER_RUN
            / "daily_weather.csv"
        )
        fields = WEATHER_FIELDS
        run_id = "20261020T010203999992Z" if wrong_component == "run" else WEATHER_RUN
        run_date = "2026-10-19" if wrong_component == "date" else "2026-10-20"
        identity = "different-area" if wrong_component == "area" else "gansu-weiyuan"
        wrong_raw = (
            paths.data_root
            / "external"
            / "raw"
            / "weather"
            / run_date
            / run_id
            / f"{identity}.json"
        )
    wrong_raw.parent.mkdir(parents=True, exist_ok=True)
    wrong_raw.write_bytes(b'{"valid":"but belongs to the wrong identity"}\n')
    with input_csv.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row["raw_path"] = _relative_to_project(wrong_raw)
        row["raw_sha256"] = _sha256(wrong_raw)
    _write_csv(input_csv, fields, rows)

    with pytest.raises(
        ValueError,
        match=rf"raw_path.*selected {source} run/date/.* identity",
    ):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))
    assert not (paths.output_root / ".runs").exists()


@pytest.mark.parametrize("source", ["price", "weather"])
def test_builder_rejects_noncanonical_raw_path_alias(
    tmp_path: Path,
    source: str,
) -> None:
    paths = _write_fixture(tmp_path)
    if source == "price":
        input_csv = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
        fields = CSV_FIELDS
    else:
        input_csv = (
            paths.data_root
            / "external"
            / "processed"
            / "weather"
            / WEATHER_RUN
            / "daily_weather.csv"
        )
        fields = WEATHER_FIELDS
    with input_csv.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    canonical = Path(rows[0]["raw_path"])
    alias_directory = (PROJECT_ROOT / canonical.parent / "alias").resolve()
    alias_directory.mkdir()
    for row in rows:
        row["raw_path"] = (canonical.parent / "alias" / ".." / canonical.name).as_posix()
    _write_csv(input_csv, fields, rows)

    with pytest.raises(ValueError, match="raw_path.*canonical"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))
    assert not (paths.output_root / ".runs").exists()


def test_builder_rejects_noncanonical_raw_path_case_variant(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path)
    input_csv = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
    with input_csv.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    canonical = rows[0]["raw_path"]
    varied = canonical.replace("dangshen-gansu-test.json", "DANGSHEN-GANSU-TEST.JSON")
    assert varied != canonical
    for row in rows:
        row["raw_path"] = varied
    _write_csv(input_csv, CSV_FIELDS, rows)

    with pytest.raises(ValueError, match="raw_path.*canonical"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))
    assert not (paths.output_root / ".runs").exists()


def test_builder_rejects_conflicting_hash_claims_for_the_same_raw_path(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path)
    path = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[1]["raw_sha256"] = "0" * 64
    _write_csv(path, CSV_FIELDS, rows)

    with pytest.raises(ValueError, match="conflicting SHA-256"):
        _build(paths)


def test_feature_csv_keeps_exact_number_format_and_quoting() -> None:
    from herb_price_pipeline.features.builder import _serialize_csv

    frame = pd.DataFrame({
        "tag": ["a,b", 'c"d', None],
        "amount": [-0.0, 0.1, np.nan],
        "missing": [False, False, True],
    })
    assert _serialize_csv(frame) == (
        'tag,amount,missing\n"a,b",-0,false\n"c""d",0.10000000000000001,false\n,,true\n'
    ).encode("utf-8-sig")
    frame.loc[2, "amount"] = np.inf
    with pytest.raises(ValueError, match="row 4 amount must be finite"):
        _serialize_csv(frame)


@pytest.mark.parametrize("field", ["weather_date", "fetched_at", "wind_speed_m_s"])
def test_builder_rejects_late_malformed_weather_values(tmp_path: Path, field: str) -> None:
    paths = _write_fixture(tmp_path)
    path = paths.data_root / "external" / "processed" / "weather" / WEATHER_RUN / "daily_weather.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[-1][field] = "invalid"
    _write_csv(path, WEATHER_FIELDS, rows)
    with pytest.raises(ValueError, match=f"weather row {len(rows) + 1} {field}"):
        _build(paths)


def test_builder_validates_late_changes_to_identity_and_path(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path, second_series_dates=("2024-12-22", "2024-12-29"))
    path = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    # Each identity and each path has already occurred, but never in this pairing.
    rows[-1]["raw_path"] = rows[0]["raw_path"]
    rows[-1]["raw_sha256"] = rows[0]["raw_sha256"]
    _write_csv(path, CSV_FIELDS, rows)
    with pytest.raises(ValueError, match="raw_path.*selected price run/date/series identity"):
        _build(paths)


def test_builder_parses_each_snapshot_once_and_checks_cross_run_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from herb_price_pipeline.features import prices

    paths = _write_fixture(tmp_path)
    second = "20261020T010203000005Z"
    first_path = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
    with first_path.open("r", encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    second_path = first_path.parents[1] / second / "prices.csv"
    second_raw = paths.price_raw_path.parents[1] / second / paths.price_raw_path.name
    second_raw.parent.mkdir()
    second_raw.write_bytes(b'{"kind":"price-next"}\n')
    row.update(quote_date="2024-12-15", raw_path=_relative_to_project(second_raw),
               raw_sha256=_sha256(second_raw))
    _write_csv(second_path, CSV_FIELDS, [row])
    calls = []
    original = prices._nonblank_physical_lines

    def record(stream, run_id):
        calls.append(run_id)
        return original(stream, run_id)

    monkeypatch.setattr(prices, "_nonblank_physical_lines", record)
    result = _build(paths, price_run_ids=(PRICE_RUN, second))
    assert result.manifest["raw_artifacts"]["count"] == 3
    assert calls == [PRICE_RUN, second]
    row["quote_date"] = "2024-12-22"
    _write_csv(second_path, CSV_FIELDS, [row])
    with pytest.raises(ValueError, match="duplicate series_id/quote_date"):
        _build(paths, OUTPUT_RUN_B, price_run_ids=(PRICE_RUN, second))


def test_builder_rejects_existing_output_and_unsafe_run_id(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path)
    existing = paths.output_root / OUTPUT_RUN_A
    existing.mkdir(parents=True)
    sentinel = existing / "sentinel.txt"
    sentinel.write_text("do not overwrite", encoding="utf-8")

    with pytest.raises(FileExistsError, match="output run"):
        _build(paths)
    with pytest.raises(ValueError, match="run_id"):
        _build(paths, "../escape")

    assert sentinel.read_text(encoding="utf-8") == "do not overwrite"


def test_builder_allows_exactly_one_concurrent_build_for_the_same_run_id(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path)

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: _capture_build(paths), range(2)))

    assert sum(isinstance(item, FeatureBuildResult) for item in outcomes) == 1
    errors = [item for item in outcomes if isinstance(item, Exception)]
    assert len(errors) == 1 and isinstance(errors[0], FileExistsError)
    assert (paths.output_root / OUTPUT_RUN_A / "weekly_features.csv").is_file()


def _capture_build(paths: FixturePaths) -> FeatureBuildResult | Exception:
    try:
        return _build(paths)
    except Exception as exc:  # noqa: BLE001 - test records the competing outcome
        return exc


def test_builder_rejects_out_of_supported_split_range(tmp_path: Path) -> None:
    paths = _write_fixture(tmp_path, price_dates=("2027-01-03",))

    with pytest.raises(ValueError, match="supported split range"):
        _build(paths)


def test_builder_hashes_each_raw_artifact_once_even_when_many_rows_reference_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _write_fixture(tmp_path)
    from herb_price_pipeline.features import builder

    original = builder._sha256_file
    resolve = builder._resolve_raw_path
    calls: list[Path] = []
    resolutions: list[Path] = []

    def recording_resolve(*args, **kwargs):
        resolved = resolve(*args, **kwargs)
        resolutions.append(resolved[0])
        return resolved

    def recording_hash(path: Path) -> str:
        calls.append(path.resolve())
        return original(path)

    monkeypatch.setattr(builder, "_sha256_file", recording_hash)
    monkeypatch.setattr(builder, "_resolve_raw_path", recording_resolve)

    _build(paths)

    assert calls.count(paths.price_raw_path.resolve()) == 1
    assert calls.count(paths.weather_raw_path.resolve()) == 1
    assert resolutions == [paths.price_raw_path.resolve(), paths.weather_raw_path.resolve()]


def test_assert_no_future_information_checks_known_dates_exact_lags_and_targets(
    tmp_path: Path,
) -> None:
    paths = _write_fixture(tmp_path)
    result = _build(paths)
    frame = pd.read_csv(result.csv_path, encoding="utf-8-sig")

    assert_no_future_information(frame)

    future = frame.copy()
    future.loc[0, "production_area_mu_known_from"] = "2025-01-01"
    with pytest.raises(ValueError, match="future information"):
        assert_no_future_information(future)

    bad_lag = frame.copy()
    bad_lag.loc[2, "price_lag_1w"] = 999
    with pytest.raises(ValueError, match="price_lag_1w"):
        assert_no_future_information(bad_lag)

    bad_target = frame.copy()
    bad_target.loc[0, "target_price_1w"] = 999
    with pytest.raises(ValueError, match="target_price_1w"):
        assert_no_future_information(bad_target)


def test_portable_input_path_is_a_real_project_relative_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from herb_price_pipeline.features import builder

    project_root = tmp_path / "project"
    source = tmp_path / "outside" / "source.csv"
    source.parent.mkdir(parents=True)
    source.write_text("evidence", encoding="utf-8")
    project_root.mkdir()
    monkeypatch.setattr(builder, "PROJECT_ROOT", project_root)

    portable = builder._portable_input_path(source)

    assert portable.startswith("../")
    assert (project_root / portable).resolve() == source.resolve()


def test_builder_accepts_same_drive_external_data_root_raw_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from herb_price_pipeline.features import builder

    project_root = tmp_path / "checkout"
    project_root.mkdir()
    paths = _write_fixture(tmp_path, project_root=project_root)
    monkeypatch.setattr(builder, "PROJECT_ROOT", project_root)

    result = _build(paths)

    assert result.csv_path.is_file()
    for artifact in result.manifest["raw_artifacts"]["artifacts"]:
        assert artifact["path"].startswith("../")
        assert (project_root / artifact["path"]).resolve().is_file()


@pytest.mark.parametrize("source", ["price", "weather"])
def test_builder_rejects_raw_artifact_outside_selected_data_raw_root(
    tmp_path: Path, source: str
) -> None:
    paths = _write_fixture(tmp_path)
    unrelated_raw = tmp_path / "unrelated-evidence" / f"{source}.json"
    unrelated_raw.parent.mkdir(parents=True)
    unrelated_raw.write_bytes(b'{"not":"selected-data-root"}\n')
    if source == "price":
        input_csv = paths.data_root / "processed" / PRICE_RUN / "prices.csv"
        fields = CSV_FIELDS
    else:
        input_csv = (
            paths.data_root
            / "external"
            / "processed"
            / "weather"
            / WEATHER_RUN
            / "daily_weather.csv"
        )
        fields = WEATHER_FIELDS
    with input_csv.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row["raw_path"] = _relative_to_project(unrelated_raw)
        row["raw_sha256"] = _sha256(unrelated_raw)
    _write_csv(input_csv, fields, rows)

    with pytest.raises(ValueError, match="raw_path.*selected .* raw root"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()


def test_cross_drive_manifest_path_failure_cleans_reserved_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from herb_price_pipeline.features import builder

    paths = _write_fixture(tmp_path)
    monkeypatch.setattr(builder, "PROJECT_ROOT", Path("Z:/different-project"))

    with pytest.raises(ValueError, match="project-root relative"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))


def test_feature_quality_reports_sorted_series_and_external_last_dates() -> None:
    frame = pd.DataFrame(
        [
            {
                "series_id": series_id,
                "week_end": pd.Timestamp("2025-01-05"),
                "split": "validation",
                "weather_missing": False,
                "target_price_1w": None,
                "target_price_4w": None,
                "temperature_mean_c": 10.0,
                "temperature_max_c": 14.0,
                "temperature_min_c": 6.0,
                "precipitation_mm": 1.0,
                "relative_humidity_pct": 60.0,
                "wind_speed_m_s": 2.0,
                "solar_radiation_kwh_m2_day": 4.0,
            }
            for series_id in ("series-b", "series-a")
        ]
    )

    quality = build_feature_quality(
        frame,
        {},
        {},
        series_last_price_dates={
            "series-b": date(2025, 1, 4),
            "series-a": date(2024, 12, 31),
        },
        external_last_dates={
            "weather": date(2025, 1, 5),
            "production": None,
            "policy": date(2024, 12, 20),
            "supply": None,
        },
    )

    assert list(quality["series_last_price_dates"]) == ["series-a", "series-b"]
    assert quality["series_last_price_dates"] == {
        "series-a": "2024-12-31",
        "series-b": "2025-01-04",
    }
    assert quality["external_last_dates"] == {
        "policy": "2024-12-20",
        "production": None,
        "supply": None,
        "weather": "2025-01-05",
    }


def test_builder_uses_each_series_true_last_daily_quote_date(tmp_path: Path) -> None:
    paths = _write_fixture(
        tmp_path,
        second_series_dates=("2024-12-26", "2025-01-03"),
    )

    quality = _build(paths).quality

    assert quality["series_last_price_dates"] == {
        "dangshen-gansu-second": "2025-01-03",
        "dangshen-gansu-test": "2026-12-27",
    }


def test_code_version_prefers_the_checked_out_pyproject_over_installed_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from herb_price_pipeline.features import builder

    monkeypatch.setattr(builder.importlib.metadata, "version", lambda _: "9.9.9")

    assert builder._package_version() == "0.1.0"


def test_builder_rejects_source_tree_changes_during_build_and_cleans_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _write_fixture(tmp_path)
    from herb_price_pipeline.features import builder

    hashes = iter(("1" * 64, "2" * 64))
    monkeypatch.setattr(builder, "_IMPORTED_SOURCE_TREE_SHA256", "1" * 64)
    monkeypatch.setattr(builder, "_source_tree_sha256", lambda: next(hashes))

    with pytest.raises(ValueError, match="source tree changed during feature build"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))
    assert not (paths.output_root / ".runs").exists()


def test_builder_rejects_source_tree_changed_since_package_import(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _write_fixture(tmp_path)
    from herb_price_pipeline.features import builder

    monkeypatch.setattr(builder, "_IMPORTED_SOURCE_TREE_SHA256", "1" * 64)
    monkeypatch.setattr(builder, "_source_tree_sha256", lambda: "2" * 64)

    with pytest.raises(ValueError, match="source tree changed since package import"):
        _build(paths)

    assert not (paths.output_root / OUTPUT_RUN_A).exists()
    assert not list(paths.output_root.glob(f".{OUTPUT_RUN_A}*"))
    assert not (paths.output_root / ".runs").exists()
