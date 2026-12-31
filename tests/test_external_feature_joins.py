from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.external.config import (
    load_policy_events,
    load_production_areas,
    load_production_statistics,
    load_supply_signals,
)
from herb_price_pipeline.external.models import (
    AreaMapping,
    PolicyEvent,
    ProductionArea,
    ProductionStatistic,
    SupplySignal,
)
from herb_price_pipeline.features.slow_variables import (
    PRODUCTION_FEATURES,
    attach_slow_variables,
)
from herb_price_pipeline.features.weather import attach_weather, build_weekly_weather


CONFIG_ROOT = Path(__file__).parents[1] / "config" / "external"
WEATHER_VALUES = {
    "temperature_mean_c": 10.0,
    "temperature_max_c": 14.0,
    "temperature_min_c": 6.0,
    "precipitation_mm": 0.0,
    "relative_humidity_pct": 60.0,
    "wind_speed_m_s": 2.0,
    "solar_radiation_kwh_m2_day": 4.0,
}


def _daily(area_id: str, day: str, **overrides: object) -> dict[str, object]:
    return {"area_id": area_id, "weather_date": day, **WEATHER_VALUES, **overrides}


def _weather_week(
    area_id: str,
    week_end: str,
    *,
    temperature_mean_c: float = 10.0,
    precipitation_mm: float = 0.0,
) -> list[dict[str, object]]:
    sunday = pd.Timestamp(week_end)
    monday = sunday - pd.Timedelta(days=6)
    return [
        _daily(
            area_id,
            (monday + pd.Timedelta(days=offset)).date().isoformat(),
            temperature_mean_c=temperature_mean_c,
            temperature_max_c=temperature_mean_c + 4,
            temperature_min_c=temperature_mean_c - 4,
            precipitation_mm=precipitation_mm,
        )
        for offset in range(7)
    ]


def _prices(*week_ends: str, herb: str = "党参", origin: str = "甘肃") -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "series_id": "series-a",
                "herb": herb,
                "market": "亳州",
                "origin": origin,
                "specification": "统",
                "week_end": pd.Timestamp(week_end),
                "price_close": float(index + 10),
            }
            for index, week_end in enumerate(week_ends)
        ]
    )


def _area(area_id: str, weight: float = 1.0) -> ProductionArea:
    return ProductionArea(
        area_id=area_id,
        province="甘肃省",
        city="定西市",
        county="测试县",
        region_code="CN-GS-TEST",
        latitude=35.0,
        longitude=104.0,
        coordinate_system="WGS84",
        coordinate_source_url="https://example.com/coordinate",
        coordinate_retrieved_at=date(2026, 10, 16),
        weight=weight,
        mapping_precision="county_proxy",
        mapping_basis="test",
        source_url="https://example.com/source",
    )


def _mapping(*areas: ProductionArea, status: str = "resolved") -> dict[tuple[str, str], AreaMapping]:
    return {
        ("党参", "甘肃"): AreaMapping(
            herb="党参",
            origin="甘肃",
            status=status,
            reason=None if status == "resolved" else "unresolved",
            areas=tuple(areas),
        )
    }


def _stat(
    record_id: str,
    *,
    scope: str = "origin_level",
    metric: str = "planted_area",
    value: str = "120000",
    unit: str = "mu",
    period_end: date = date(2023, 12, 31),
    published_at: date = date(2024, 3, 1),
    known_from: date = date(2024, 3, 1),
) -> ProductionStatistic:
    return ProductionStatistic(
        record_id=record_id,
        herb="党参",
        origin="甘肃",
        region_code="CN-GS" if scope == "origin_level" else "CN-GS-DX-WY",
        feature_scope=scope,
        metric=metric,
        value=Decimal(value),
        unit=unit,
        period_start=date(period_end.year, 1, 1),
        period_end=period_end,
        published_at=published_at,
        known_from=known_from,
        source_org="org",
        source_title="title",
        source_url="https://example.com/stat",
    )


def _policy(
    record_id: str,
    *,
    applicability: str = "origin_level",
    known_from: date = date(2024, 3, 1),
    effective_start: date = date(2024, 3, 4),
    effective_end: date | None = None,
    subsidy: str | None = None,
    insurance: bool | None = None,
) -> PolicyEvent:
    return PolicyEvent(
        record_id=record_id,
        herb="党参",
        origin="甘肃",
        region_code="CN-GS",
        applicability=applicability,
        policy_type="planting_subsidy",
        published_at=min(known_from, effective_start),
        known_from=known_from,
        effective_start=effective_start,
        effective_end=effective_end,
        subsidy_yuan_per_mu=None if subsidy is None else Decimal(subsidy),
        budget_yuan=None,
        minimum_area_mu=None,
        insurance_support=insurance,
        evidence_level="explicit_amount" if subsidy else "direction_only",
        source_org="org",
        source_title="title",
        source_url="https://example.com/policy",
    )


def _supply(
    record_id: str,
    *,
    metric: str = "arrival",
    unit: str = "tonne",
    value: str = "82",
    signal_date: date = date(2026, 6, 3),
    known_from: date = date(2026, 6, 4),
    source_level: str = "merchant_report",
) -> SupplySignal:
    return SupplySignal(
        record_id=record_id,
        herb="党参",
        origin="甘肃",
        region_code="CN-GS-DX-MX",
        signal_date=signal_date,
        known_from=known_from,
        metric=metric,
        value=Decimal(value),
        unit=unit,
        source_level=source_level,
        source_org="org",
        source_title="title",
        source_url="https://example.com/supply",
    )


def test_build_weekly_weather_aggregates_all_fields_and_trailing_dry_days() -> None:
    daily = pd.DataFrame(
        [
            _daily(
                "a",
                f"2024-01-0{day}",
                temperature_mean_c=day + 7,
                temperature_max_c=day + 12,
                temperature_min_c=day + 2,
                precipitation_mm=2 if day == 4 else 0,
                relative_humidity_pct=day + 49,
                wind_speed_m_s=day,
                solar_radiation_kwh_m2_day=day + 2,
            )
            for day in range(1, 8)
        ]
    )

    weekly = build_weekly_weather(daily)

    row = weekly.iloc[0]
    assert row["week_end"] == pd.Timestamp("2024-01-07")
    assert row["temperature_mean_c"] == 11
    assert row["temperature_max_c"] == 19
    assert row["temperature_min_c"] == 3
    assert row["precipitation_mm"] == 2
    assert row["relative_humidity_pct"] == 53
    assert row["wind_speed_m_s"] == 4
    assert row["solar_radiation_kwh_m2_day"] == 6
    assert row["rain_day_count"] == 1
    assert row["trailing_dry_day_count"] == 3
    assert row["weather_observed_day_count"] == 7
    assert row["weather_week_complete"]


def test_weather_aggregation_preserves_daily_order_rounding_gaps_and_field_nulls() -> None:
    full = _weather_week("b", "2024-01-07")
    for i, amount in enumerate([0.87, 0.2, 0.3, 4.1, 0.007, 1.3, 0.0]):
        full[i].update(precipitation_mm=amount, wind_speed_m_s=amount / 3)
    full[2]["temperature_max_c"] = None
    partial = _weather_week("a", "2024-01-14")[1:]
    next_week = _weather_week("b", "2024-01-14")
    next_week[4]["precipitation_mm"] = None
    frame = pd.DataFrame((full + next_week + partial)[::-1])
    copy = frame.copy(deep=True)
    weekly = build_weekly_weather(frame)
    pd.testing.assert_frame_equal(frame, copy)
    assert weekly["weather_observed_day_count"].tolist() == [6, 7, 7]
    assert weekly["weather_week_complete"].tolist() == [False, True, True]
    assert pd.isna(weekly.loc[0, "temperature_mean_c"])
    assert pd.isna(weekly.loc[1, "temperature_max_c"])
    assert weekly.loc[1, "wind_speed_m_s"] == pd.DataFrame(full)["wind_speed_m_s"].mean()
    assert weekly.loc[1, "precipitation_mm"] == pd.DataFrame(full)["precipitation_mm"].sum()
    assert weekly.loc[1, "trailing_dry_day_count"] == 1
    assert weekly.loc[2, "temperature_mean_c"] == 10
    for field in ["rain_day_count", "trailing_dry_day_count", "precipitation_mm"]:
        assert pd.isna(weekly.loc[2, field])


def test_weather_anomalies_use_only_current_and_past_and_prior_years() -> None:
    daily = pd.DataFrame(
        [
            *_weather_week("a", "2023-01-08", temperature_mean_c=4, precipitation_mm=8),
            *_weather_week("a", "2024-01-07", temperature_mean_c=10, precipitation_mm=2),
            *_weather_week("a", "2024-01-14", temperature_mean_c=14, precipitation_mm=6),
            *_weather_week("a", "2025-01-05", temperature_mean_c=60, precipitation_mm=100),
        ]
    )

    early = build_weekly_weather(daily.iloc[:21])
    with_future = build_weekly_weather(daily)
    row = with_future.loc[with_future["week_end"] == "2024-01-14"].iloc[0]

    pd.testing.assert_series_equal(
        early.loc[early["week_end"] == "2024-01-14"].iloc[0],
        row,
        check_names=False,
    )
    assert pd.isna(row["temperature_mean_c_anomaly_4w"])
    assert pd.isna(row["precipitation_mm_anomaly_4w"])
    history_row = with_future.loc[with_future["week_end"] == "2024-01-07"].iloc[0]
    assert history_row["temperature_mean_c_anomaly_climatology"] == 6
    assert history_row["precipitation_mm_anomaly_climatology"] == -42
    assert pd.isna(with_future.iloc[0]["temperature_mean_c_anomaly_climatology"])


def test_weather_long_gap_does_not_forge_weeks_dry_streak_or_rolling_baseline() -> None:
    daily = pd.DataFrame(
        [
            *_weather_week("a", "2024-01-07", temperature_mean_c=1),
            *_weather_week("a", "2025-08-17", temperature_mean_c=20),
        ]
    )

    weekly = build_weekly_weather(daily)

    assert weekly["week_end"].tolist() == [pd.Timestamp("2024-01-07"), pd.Timestamp("2025-08-17")]
    late = weekly.iloc[1]
    assert pd.isna(late["trailing_dry_day_count"])
    assert pd.isna(late["temperature_mean_c_anomaly_4w"])


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (lambda f: f.drop(columns=["temperature_mean_c"]), "missing"),
        (lambda f: pd.concat([f, f], ignore_index=True), "duplicate"),
        (lambda f: f.assign(area_id=[" "]), "area_id"),
        (lambda f: f.assign(weather_date=["2024/01/07"]), "weather_date"),
        (lambda f: f.assign(temperature_mean_c=[np.inf]), "finite"),
        (lambda f: f.assign(precipitation_mm=["bad"]), "precipitation_mm"),
    ],
)
def test_build_weekly_weather_rejects_invalid_contract(mutator, message: str) -> None:
    frame = pd.DataFrame([_daily("a", "2024-01-07")])
    with pytest.raises(ValueError, match=message):
        build_weekly_weather(mutator(frame))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("precipitation_mm", -0.1),
        ("relative_humidity_pct", 100.1),
        ("wind_speed_m_s", -0.1),
        ("solar_radiation_kwh_m2_day", -0.1),
    ],
)
def test_build_weekly_weather_reuses_daily_quality_bounds(field: str, value: float) -> None:
    frame = pd.DataFrame(_weather_week("a", "2024-01-07"))
    frame.loc[0, field] = value
    with pytest.raises(ValueError, match=field):
        build_weekly_weather(frame)


def test_build_weekly_weather_rejects_temperature_order_violations() -> None:
    frame = pd.DataFrame(_weather_week("a", "2024-01-07"))
    frame.loc[0, ["temperature_min_c", "temperature_mean_c", "temperature_max_c"]] = [
        12,
        10,
        11,
    ]
    with pytest.raises(ValueError, match="temperature order"):
        build_weekly_weather(frame)


def test_precipitation_all_missing_stays_missing_instead_of_zero() -> None:
    weekly = build_weekly_weather(
        pd.DataFrame(
            [
                row | {"precipitation_mm": np.nan}
                for row in _weather_week("a", "2024-01-07")
            ]
        )
    )
    assert pd.isna(weekly.loc[0, "precipitation_mm"])
    assert pd.isna(weekly.loc[0, "rain_day_count"])


def test_weekly_weather_requires_every_calendar_day_and_field_value() -> None:
    missing_tuesday = pd.DataFrame(_weather_week("a", "2024-01-07")).iloc[[0, 2, 3, 4, 5, 6]]
    partial = build_weekly_weather(missing_tuesday)
    assert partial.loc[0, "weather_observed_day_count"] == 6
    assert not partial.loc[0, "weather_week_complete"]
    assert partial.loc[0, list(WEATHER_VALUES)].isna().all()
    assert pd.isna(partial.loc[0, "rain_day_count"])
    assert pd.isna(partial.loc[0, "trailing_dry_day_count"])

    one_missing_field = pd.DataFrame(_weather_week("a", "2024-01-07"))
    one_missing_field.loc[2, "wind_speed_m_s"] = np.nan
    weekly = build_weekly_weather(one_missing_field)
    assert weekly.loc[0, "weather_week_complete"]
    assert pd.isna(weekly.loc[0, "wind_speed_m_s"])
    assert weekly.loc[0, "temperature_mean_c"] == 10


def test_dry_streak_stays_unknown_after_missing_until_rain_resets_it() -> None:
    first = _weather_week("a", "2024-01-07")
    first[1]["precipitation_mm"] = np.nan
    second = _weather_week("a", "2024-01-14")
    second[0]["precipitation_mm"] = 1
    weekly = build_weekly_weather(pd.DataFrame([*first, *second]))

    assert pd.isna(weekly.loc[weekly["week_end"] == "2024-01-07", "trailing_dry_day_count"].iloc[0])
    assert weekly.loc[weekly["week_end"] == "2024-01-14", "trailing_dry_day_count"].iloc[0] == 6

    sunday_missing = _weather_week("b", "2024-01-07")
    sunday_missing[-1]["precipitation_mm"] = np.nan
    sunday_week = build_weekly_weather(pd.DataFrame(sunday_missing))
    assert pd.isna(sunday_week.loc[0, "trailing_dry_day_count"])


def test_initial_dry_streak_is_unknown_until_rain_then_continues_across_weeks() -> None:
    all_dry = build_weekly_weather(
        pd.DataFrame(_weather_week("a", "2024-01-07", precipitation_mm=0))
    )
    dry_row = all_dry.iloc[0]
    assert dry_row[list(WEATHER_VALUES)].notna().all()
    assert dry_row["rain_day_count"] == 0
    assert pd.isna(dry_row["trailing_dry_day_count"])
    attached = attach_weather(_prices("2024-01-07"), _mapping(_area("a")), all_dry)
    assert attached.loc[0, "weather_missing"]

    first = _weather_week("b", "2024-01-07", precipitation_mm=0)
    first[3]["precipitation_mm"] = 1  # Thursday resets the unknown state.
    second = _weather_week("b", "2024-01-14", precipitation_mm=0)
    continued = build_weekly_weather(pd.DataFrame([*first, *second]))
    assert continued.loc[0, "trailing_dry_day_count"] == 3
    assert continued.loc[1, "trailing_dry_day_count"] == 10


def test_four_week_anomaly_uses_four_prior_exact_calendar_weeks() -> None:
    rows: list[dict[str, object]] = []
    for week_end, temperature, precipitation in (
        ("2024-01-07", 1, 10),
        ("2024-01-14", 2, 20),
        ("2024-01-21", 3, 30),
        ("2024-01-28", 4, 40),
        ("2024-02-04", 10, 100),
    ):
        rows.extend(
            _weather_week(
                "a",
                week_end,
                temperature_mean_c=temperature,
                precipitation_mm=precipitation,
            )
        )
    weekly = build_weekly_weather(pd.DataFrame(rows))

    assert weekly.iloc[:4]["temperature_mean_c_anomaly_4w"].isna().all()
    assert weekly.iloc[4]["temperature_mean_c_anomaly_4w"] == 7.5
    assert weekly.iloc[4]["precipitation_mm_anomaly_4w"] == 525


def test_climatology_matches_iso_week_53_only_to_earlier_week_53() -> None:
    rows = [
        *_weather_week("a", "2021-01-03", temperature_mean_c=5),
        *_weather_week("a", "2027-01-03", temperature_mean_c=9),
    ]
    weekly = build_weekly_weather(pd.DataFrame(rows))
    assert int(weekly.loc[0, "week_end"].isocalendar().week) == 53
    assert int(weekly.loc[1, "week_end"].isocalendar().week) == 53
    assert pd.isna(weekly.loc[0, "temperature_mean_c_anomaly_climatology"])
    assert weekly.loc[1, "temperature_mean_c_anomaly_climatology"] == 4


def test_attach_weather_weights_resolved_areas_and_preserves_input() -> None:
    prices = _prices("2024-01-07")
    original = prices.copy(deep=True)
    mappings = _mapping(_area("a", 0.25), _area("b", 0.75))
    weekly = build_weekly_weather(
        pd.DataFrame(
            [
                *_weather_week("a", "2024-01-07", temperature_mean_c=10),
                *_weather_week("b", "2024-01-07", temperature_mean_c=20),
            ]
        )
    )

    result = attach_weather(prices, mappings, weekly)

    pd.testing.assert_frame_equal(prices, original)
    assert len(result) == 1
    assert result.loc[0, "production_area_id"] == "a|b"
    assert result.loc[0, "temperature_mean_c"] == 17.5
    assert result.loc[0, "weather_missing"]  # anomaly history is not available yet


def test_attach_weather_unresolved_or_incomplete_area_set_is_all_missing() -> None:
    prices = _prices("2024-01-07")
    unresolved = attach_weather(prices, _mapping(status="unresolved"), pd.DataFrame())
    assert pd.isna(unresolved.loc[0, "production_area_id"])
    assert unresolved.loc[0, "weather_missing"]
    assert pd.isna(unresolved.loc[0, "temperature_mean_c"])

    mappings = _mapping(_area("a", 0.5), _area("b", 0.5))
    only_a = build_weekly_weather(pd.DataFrame(_weather_week("a", "2024-01-07")))
    incomplete = attach_weather(prices, mappings, only_a)
    assert incomplete.loc[0, "production_area_id"] == "a|b"
    assert incomplete.loc[0, "weather_missing"]
    assert incomplete.filter(regex="^(temperature|precipitation|relative|wind|solar|rain|trailing)").isna().all(axis=None)


def test_attach_weather_flags_missing_core_measurement_without_erasing_other_fields() -> None:
    prices = _prices("2024-01-07")
    mappings = _mapping(_area("a"))
    weekly = build_weekly_weather(
        pd.DataFrame(
            [
                row | {"precipitation_mm": np.nan}
                for row in _weather_week("a", "2024-01-07")
            ]
        )
    )

    result = attach_weather(prices, mappings, weekly)

    assert result.loc[0, "weather_missing"]
    assert result.loc[0, "temperature_mean_c"] == 10
    assert pd.isna(result.loc[0, "precipitation_mm"])


def test_attach_weather_rejects_bad_weights_duplicate_weather_and_unknown_mapping() -> None:
    prices = _prices("2024-01-07")
    weekly = build_weekly_weather(pd.DataFrame(_weather_week("a", "2024-01-07")))
    with pytest.raises(ValueError, match="weights.*sum"):
        attach_weather(prices, _mapping(_area("a", 0.9)), weekly)
    with pytest.raises(ValueError, match="duplicate.*area_id.*week_end"):
        attach_weather(prices, _mapping(_area("a")), pd.concat([weekly, weekly]))
    with pytest.raises(ValueError, match="mapping"):
        attach_weather(_prices("2024-01-07", herb="黄芪"), _mapping(_area("a")), weekly)


def test_attach_weather_is_complete_only_when_every_training_feature_exists() -> None:
    rows: list[dict[str, object]] = []
    rows.extend(
        _weather_week("a", "2023-02-05", temperature_mean_c=5, precipitation_mm=1)
    )
    for week_end, temperature in (
        ("2024-01-07", 1),
        ("2024-01-14", 2),
        ("2024-01-21", 3),
        ("2024-01-28", 4),
        ("2024-02-04", 10),
    ):
        rows.extend(
            _weather_week("a", week_end, temperature_mean_c=temperature, precipitation_mm=1)
        )
    weekly = build_weekly_weather(pd.DataFrame(rows))

    complete = attach_weather(_prices("2024-02-04"), _mapping(_area("a")), weekly)
    assert not complete.loc[0, "weather_missing"]

    incomplete = attach_weather(_prices("2024-01-07"), _mapping(_area("a")), weekly)
    assert incomplete.loc[0, "weather_missing"]
    assert pd.isna(incomplete.loc[0, "temperature_mean_c_anomaly_4w"])

    audit_partial = weekly.copy()
    target = audit_partial["week_end"] == "2024-02-04"
    audit_partial.loc[target, "weather_observed_day_count"] = 6
    audit_partial.loc[target, "weather_week_complete"] = False
    rejected_partial = attach_weather(
        _prices("2024-02-04"), _mapping(_area("a")), audit_partial
    )
    assert rejected_partial.loc[0, "weather_missing"]
    assert pd.isna(rejected_partial.loc[0, "temperature_mean_c"])


def test_attach_weather_empty_output_has_stable_dtypes() -> None:
    empty_prices = _prices("2024-01-07").iloc[0:0]
    result = attach_weather(empty_prices, {}, pd.DataFrame())
    assert result["production_area_id"].dtype == object
    assert result["weather_missing"].dtype == bool
    assert result["temperature_mean_c"].dtype == np.dtype("float64")


def test_production_asof_scope_metadata_and_future_leakage() -> None:
    prices = _prices("2024-02-25", "2024-03-03")
    direct = _stat("direct")
    context = _stat(
        "context",
        scope="representative_county_context",
        value="130000",
        known_from=date(2024, 3, 2),
        published_at=date(2024, 3, 2),
    )

    result = attach_slow_variables(prices, [direct, context], [], [])

    assert PRODUCTION_FEATURES == {
        ("planted_area", "mu"): "production_area_mu",
        ("production", "tonne"): "production_tonne",
        ("yield", "kg_per_mu"): "production_yield_kg_per_mu",
    }
    before, after = result.iloc[0], result.iloc[1]
    assert before["production_area_mu_missing"]
    assert pd.isna(before["production_area_mu"])
    assert after["production_area_mu"] == 120000
    assert after["production_area_mu_period_end"] == date(2023, 12, 31)
    assert after["production_area_mu_published_at"] == date(2024, 3, 1)
    assert after["production_area_mu_known_from"] == date(2024, 3, 1)
    assert after["context_production_area_mu"] == 130000
    assert after["production_area_mu"] != after["context_production_area_mu"]


def test_production_conflicting_same_period_evidence_is_rejected() -> None:
    prices = _prices("2024-03-03")
    first = _stat("a-record", value="100")
    second = _stat("z-record", value="200")
    with pytest.raises(ValueError, match="conflicting production evidence"):
        attach_slow_variables(prices, [second, first], [], [])
    changed_period_start = replace(second, value=first.value, period_start=date(2023, 2, 1))
    with pytest.raises(ValueError, match="conflicting production evidence"):
        attach_slow_variables(prices, [first, changed_period_start], [], [])


def test_identical_production_evidence_is_deterministic_and_invalid_decimal_is_rejected() -> None:
    prices = _prices("2024-03-03")
    first = _stat("a-record", value="100")
    second = _stat("z-record", value="100")
    left = attach_slow_variables(prices, [second, first], [], [])
    right = attach_slow_variables(prices, [first, second], [], [])
    pd.testing.assert_frame_equal(left, right)
    assert left.loc[0, "production_area_mu"] == 100
    assert left.loc[0, "production_area_mu_record_id"] == "z-record"

    too_precise = replace(first, value=Decimal("1.00000000000000000000000000001"))
    with pytest.raises(ValueError, match="precision"):
        attach_slow_variables(prices, [too_precise], [], [])


def test_production_rejects_future_periods_and_negative_values() -> None:
    prices = _prices("2024-03-03")
    future_period = _stat(
        "future-period",
        period_end=date(2024, 12, 31),
        published_at=date(2024, 3, 1),
        known_from=date(2024, 3, 1),
    )
    with pytest.raises(ValueError, match="period_end.*known_from"):
        attach_slow_variables(prices, [future_period], [], [])
    with pytest.raises(ValueError, match="non-negative"):
        attach_slow_variables(prices, [_stat("negative", value="-1")], [], [])


def test_policy_requires_known_and_effective_dates_and_separates_context() -> None:
    prices = _prices("2024-03-03", "2024-03-10", "2024-03-17")
    future_effective = _policy("future-effective", subsidy="100", insurance=True)
    context = _policy(
        "context",
        applicability="context_only",
        effective_start=date(2024, 3, 1),
        subsidy="500",
        insurance=True,
    )
    late_known = _policy(
        "late-known",
        known_from=date(2024, 3, 15),
        effective_start=date(2024, 2, 1),
        subsidy="200",
        insurance=False,
    )

    result = attach_slow_variables(prices, [], [future_effective, context, late_known], [])

    first, second, third = (result.iloc[index] for index in range(3))
    assert first["active_policy_count"] == 0
    assert not first["active_policy_count_missing"]
    assert first["context_policy_count"] == 1
    assert not first["context_policy_count_missing"]
    assert first["context_policy_has_explicit_subsidy"]
    assert not first["context_policy_has_explicit_subsidy_missing"]
    assert first["context_policy_insurance_support"]
    assert not first["context_policy_insurance_support_missing"]
    assert pd.isna(first["policy_subsidy_yuan_per_mu_max"])
    assert pd.isna(first["policy_insurance_support"])
    assert second["active_policy_count"] == 1
    assert second["policy_subsidy_yuan_per_mu_max"] == 100
    assert second["policy_subsidy_yuan_per_mu_sum"] == 100
    assert second["policy_insurance_support"]
    assert second["policy_weeks_since_latest_effective_start"] == 0
    assert third["active_policy_count"] == 2
    assert third["policy_subsidy_yuan_per_mu_sum"] == 300
    assert third["policy_insurance_support"]


def test_policy_expiry_and_unknown_values_remain_null() -> None:
    prices = _prices("2024-03-10", "2024-03-17")
    event = _policy(
        "brief",
        effective_start=date(2024, 3, 1),
        effective_end=date(2024, 3, 10),
    )
    result = attach_slow_variables(prices, [], [event], [])
    assert result.loc[0, "active_policy_count"] == 1
    assert pd.isna(result.loc[0, "policy_subsidy_yuan_per_mu_sum"])
    assert result.loc[0, "policy_subsidy_yuan_per_mu_missing"]
    assert pd.isna(result.loc[0, "policy_insurance_support"])
    assert result.loc[1, "active_policy_count"] == 0
    assert not result.loc[1, "active_policy_count_missing"]


def test_policy_rejects_invalid_evidence_and_negative_money() -> None:
    prices = _prices("2024-03-10")
    non_explicit_subsidy = replace(
        _policy("non-explicit", subsidy="100"), evidence_level="direction_only"
    )
    with pytest.raises(ValueError, match="evidence_level.*subsidy"):
        attach_slow_variables(prices, [], [non_explicit_subsidy], [])
    with pytest.raises(ValueError, match="evidence_level"):
        attach_slow_variables(
            prices,
            [],
            [replace(_policy("invalid-level"), evidence_level="hearsay")],
            [],
        )
    for field in ("subsidy_yuan_per_mu", "budget_yuan", "minimum_area_mu"):
        invalid = replace(_policy(f"negative-{field}"), **{field: Decimal("-1")})
        with pytest.raises(ValueError, match="non-negative"):
            attach_slow_variables(prices, [], [invalid], [])


def test_policy_counts_distinguish_unknown_evidence_from_known_inactive_evidence() -> None:
    prices = _prices("2024-03-03", "2024-03-10", "2024-03-17")
    future_direct = _policy(
        "future-direct",
        known_from=date(2024, 3, 15),
        effective_start=date(2024, 3, 20),
        subsidy="100",
        insurance=True,
    )
    future_context = _policy(
        "future-context",
        applicability="context_only",
        known_from=date(2024, 3, 8),
        effective_start=date(2024, 3, 20),
        subsidy="500",
        insurance=True,
    )

    empty = attach_slow_variables(prices.iloc[[0]], [], [], [])
    assert pd.isna(empty.loc[0, "active_policy_count"])
    assert empty.loc[0, "active_policy_count_missing"]
    assert pd.isna(empty.loc[0, "context_policy_count"])
    assert empty.loc[0, "context_policy_count_missing"]
    assert pd.isna(empty.loc[0, "context_policy_has_explicit_subsidy"])
    assert empty.loc[0, "context_policy_has_explicit_subsidy_missing"]
    assert pd.isna(empty.loc[0, "context_policy_insurance_support"])
    assert empty.loc[0, "context_policy_insurance_support_missing"]

    result = attach_slow_variables(prices, [], [future_direct, future_context], [])
    before_all_known, context_known, both_known = (result.iloc[index] for index in range(3))
    assert pd.isna(before_all_known["active_policy_count"])
    assert before_all_known["active_policy_count_missing"]
    assert pd.isna(before_all_known["context_policy_count"])
    assert before_all_known["context_policy_count_missing"]

    assert pd.isna(context_known["active_policy_count"])
    assert context_known["active_policy_count_missing"]
    assert context_known["context_policy_count"] == 0
    assert not context_known["context_policy_count_missing"]
    assert not context_known["context_policy_has_explicit_subsidy"]
    assert not context_known["context_policy_has_explicit_subsidy_missing"]
    assert pd.isna(context_known["context_policy_insurance_support"])
    assert context_known["context_policy_insurance_support_missing"]

    assert both_known["active_policy_count"] == 0
    assert not both_known["active_policy_count_missing"]
    assert both_known["context_policy_count"] == 0
    assert not both_known["context_policy_count_missing"]


def test_known_expired_context_policy_has_zero_count_and_unknown_active_flags() -> None:
    prices = _prices("2024-03-17")
    expired = _policy(
        "expired-context",
        applicability="context_only",
        effective_start=date(2024, 3, 1),
        effective_end=date(2024, 3, 10),
        subsidy="500",
        insurance=False,
    )

    result = attach_slow_variables(prices, [], [expired], [])

    assert result.loc[0, "context_policy_count"] == 0
    assert not result.loc[0, "context_policy_count_missing"]
    assert not result.loc[0, "context_policy_has_explicit_subsidy"]
    assert not result.loc[0, "context_policy_has_explicit_subsidy_missing"]
    assert pd.isna(result.loc[0, "context_policy_insurance_support"])
    assert result.loc[0, "context_policy_insurance_support_missing"]


def test_supply_availability_week_asof_sum_units_staleness_and_source_level() -> None:
    prices = _prices("2026-05-31", "2026-06-07", "2026-06-14")
    signals = [
        _supply("a", value="32"),
        _supply("b", value="8"),
        _supply("c", unit="kg", value="3", source_level="official"),
    ]

    result = attach_slow_variables(prices, [], [], signals)

    assert result.loc[0, "supply_arrival_tonne_missing"]
    assert pd.isna(result.loc[0, "supply_arrival_tonne"])
    assert result.loc[1, "supply_arrival_tonne"] == 40
    assert result.loc[1, "supply_arrival_kg"] == 3
    assert result.loc[1, "supply_arrival_tonne_source_level"] == "merchant_report"
    assert result.loc[1, "supply_arrival_tonne_weeks_since_last_record"] == 0
    assert result.loc[2, "supply_arrival_tonne"] == 40
    assert result.loc[2, "supply_arrival_tonne_weeks_since_last_record"] == 1


def test_supply_source_tiers_are_stably_merged_with_same_week_decimal_sum() -> None:
    prices = _prices("2026-06-07")
    signals = [
        _supply("official", value="0.1", source_level="official"),
        _supply("merchant", value="0.2", source_level="merchant_report"),
    ]
    left = attach_slow_variables(prices, [], [], signals)
    right = attach_slow_variables(prices, [], [], list(reversed(signals)))
    pd.testing.assert_frame_equal(left, right)
    assert left.loc[0, "supply_arrival_tonne"] == 0.3
    assert left.loc[0, "supply_arrival_tonne_source_level"] == "merchant_report|official"


def test_supply_rejects_duplicate_records_and_slug_collisions() -> None:
    prices = _prices("2026-06-07")
    record = _supply("same")
    with pytest.raises(ValueError, match="duplicate.*record_id"):
        attach_slow_variables(prices, [], [], [record, record])
    with pytest.raises(ValueError, match="slug collision"):
        attach_slow_variables(
            prices,
            [],
            [],
            [_supply("a", metric="arrival-rate"), _supply("b", metric="arrival rate")],
        )


def test_supply_rejects_negative_values_invalid_tiers_and_generated_column_collisions() -> None:
    prices = _prices("2026-06-07")
    with pytest.raises(ValueError, match="non-negative"):
        attach_slow_variables(prices, [], [], [_supply("negative", value="-1")])
    with pytest.raises(ValueError, match="source_level"):
        attach_slow_variables(
            prices, [], [], [_supply("bad-tier", source_level="government_report")]
        )
    with pytest.raises(ValueError, match="column collision"):
        attach_slow_variables(
            prices,
            [],
            [],
            [_supply("a"), _supply("b", unit="tonne missing")],
        )
    with pytest.raises(ValueError, match="column collision"):
        attach_slow_variables(
            prices.assign(supply_arrival_tonne=123.0),
            [],
            [],
            [_supply("a")],
        )


def test_decimal_sums_are_exact_before_float_conversion() -> None:
    prices = _prices("2026-06-07")
    supply = attach_slow_variables(
        prices,
        [],
        [],
        [_supply("a", value="0.1"), _supply("b", value="0.2")],
    )
    assert supply.loc[0, "supply_arrival_tonne"] == 0.3

    policy = attach_slow_variables(
        _prices("2024-03-10"),
        [],
        [_policy("a", subsidy="0.1"), _policy("b", subsidy="0.2")],
        [],
    )
    assert policy.loc[0, "policy_subsidy_yuan_per_mu_sum"] == 0.3

    with pytest.raises(ValueError, match="precision"):
        attach_slow_variables(
            prices,
            [],
            [],
            [
                _supply("large", value="9007199254740992"),
                _supply("one", value="1"),
            ],
        )
    with pytest.raises(ValueError, match="finite|represented"):
        attach_slow_variables(
            prices,
            [],
            [],
            [_supply("huge-a", value="1e308"), _supply("huge-b", value="1e308")],
        )
    with pytest.raises(ValueError, match="precision"):
        attach_slow_variables(
            _prices("2024-03-10"),
            [],
            [
                _policy("large", subsidy="9007199254740992"),
                _policy("one", subsidy="1"),
            ],
            [],
        )
    with pytest.raises(ValueError, match="finite|represented"):
        attach_slow_variables(
            _prices("2024-03-10"),
            [],
            [_policy("huge-a", subsidy="1e308"), _policy("huge-b", subsidy="1e308")],
            [],
        )


def test_slow_variable_join_preserves_price_rows_order_and_key_uniqueness() -> None:
    prices = pd.concat(
        [
            _prices("2024-03-10"),
            _prices("2024-03-03").assign(series_id="series-b"),
        ],
        ignore_index=True,
    )
    original = prices.copy(deep=True)
    result = attach_slow_variables(prices, [_stat("direct")], [], [])
    pd.testing.assert_frame_equal(prices, original)
    assert result[["series_id", "week_end"]].values.tolist() == original[["series_id", "week_end"]].values.tolist()
    assert len(result) == len(prices)
    assert not result.duplicated(["series_id", "week_end"]).any()


def test_slow_variables_reuse_only_the_same_herb_origin_and_week():
    first = _prices("2024-03-10", "2024-03-03")
    second = first.assign(series_id="series-b", market="安国", price_close=70.0)
    third = first.assign(series_id="series-c", origin="其他产地", price_close=40.0)
    args = ([_stat("direct")], [_policy("policy")], [])
    parts = [first, second, third]
    expected = pd.concat([attach_slow_variables(part, *args) for part in parts], ignore_index=True)
    result = attach_slow_variables(pd.concat(parts), *args)
    pd.testing.assert_frame_equal(result, expected, check_exact=True)


def test_feature_joins_intentionally_return_stable_range_index_for_nonunique_input_index() -> None:
    prices = pd.concat(
        [_prices("2024-03-03"), _prices("2024-03-10").assign(series_id="series-b")],
        ignore_index=True,
    )
    prices.index = [7, 7]
    slow = attach_slow_variables(prices, [], [], [])
    assert slow.index.equals(pd.RangeIndex(2))

    weather = attach_weather(prices, _mapping(_area("a")), pd.DataFrame())
    assert weather.index.equals(pd.RangeIndex(2))


def test_curated_external_rows_smoke_without_cross_scope_contamination() -> None:
    stats = load_production_statistics(CONFIG_ROOT / "production_statistics.csv")
    policies = load_policy_events(CONFIG_ROOT / "policy_events.csv")
    supplies = load_supply_signals(CONFIG_ROOT / "supply_signals.csv")
    mappings = load_production_areas(CONFIG_ROOT / "production_areas.json")
    prices = _prices("2026-06-07", herb="茯苓", origin="云南")

    result = attach_slow_variables(prices, stats, policies, supplies)

    assert result.loc[0, "production_area_mu"] == 64472
    assert result.loc[0, "production_tonne"] == 35290.6
    assert result.loc[0, "context_production_area_mu"] == 132000
    assert result.loc[0, "context_fresh_production_sales_tonne"] == 28600
    assert result.loc[0, "active_policy_count"] == 1
    assert ("茯苓", "云南") in mappings
