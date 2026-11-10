import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location(
    "maidong_timeline", Path(__file__).resolve().parents[1] / "scripts" / "compare_maidong_snapshots.py"
)
timeline = importlib.util.module_from_spec(spec)
with pytest.MonkeyPatch.context() as path:
    path.syspath_prepend(str(Path(spec.origin).parent))
    spec.loader.exec_module(timeline)


def day(number, prices):
    return date(2026, 11, number), {market: {"source_display_price": Decimal(price)}
                                    for market, price in zip(timeline.MARKETS, prices, strict=True)}


def test_compares_dates_and_flags_changes_across_a_missing_day():
    daily = dict([day(4, [60, 60, 60, 65]), day(5, [60, 61, 60, 66]), day(7, [62, 61, 60, 66])])
    rows, summary = timeline.build_timeline(daily)
    assert len(rows) == 12
    assert summary["complete_days"] == 3
    assert summary["missing_days_between_complete_observations"] == 1
    assert summary["days_with_multiple_markets_changing"] == 1
    assert summary["first_observed_change_by_market"][timeline.MARKETS[0]] == "2026-11-07"
    anguo_gap = next(row for row in rows if row["day"] == "2026-11-07" and row["market"] == timeline.MARKETS[0])
    assert anguo_gap["status"] == "changed_after_gap"
    assert anguo_gap["previous_complete_day"] == "2026-11-05"


def test_first_day_is_a_baseline_not_a_price_change():
    rows, summary = timeline.build_timeline(dict([day(4, [60, 60, 60, 65])]))
    assert {row["status"] for row in rows} == {"baseline"}
    assert summary["changed_market_observations"] == 0
    assert set(summary["first_observed_change_by_market"].values()) == {None}
