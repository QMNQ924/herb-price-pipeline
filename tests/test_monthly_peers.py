from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training import monthly_peers as mp


def quotes():
    rows = []
    for market, close in zip("ABCD", [100., 110., 120., 130.], strict=True):
        for day in pd.date_range("2024-12-01", "2025-03-31"):
            price = close
            if day <= pd.Timestamp("2025-01-17"):
                price /= 1.1
            if day >= pd.Timestamp("2025-02-01"):
                price = 123.
            rows.append(dict(series_id=market, herb="砂仁", origin="进口", specification="壳砂统", market=market,
                             quote_date=day, price=price, source="zyctd", unit="", unit_status="unknown"))
    return pd.DataFrame(rows)


def test_nearby_market_is_relevant_only_for_comparable_prices():
    panel = mp.build_panel(quotes(), "2025-01")
    scored = mp.forecast(panel)
    january = scored.loc[scored.month.eq("2025-01")].set_index("market")
    assert january.loc["A", "prediction"] == pytest.approx(100 + 25 * np.log(1.1))
    assert january.loc["B", "prediction"] > 110
    assert january.loc["D", "prediction"] == 130
    assert january.matched_price.eq(115).all()
    # A distinct origin contributes a relative movement, never a price level.
    separate = quotes()
    separate.loc[separate.market.eq("A"), "origin"] = "云南"
    single = mp.forecast(mp.build_panel(separate, "2025-01"))
    assert single[single.series_id.eq("A")].prediction.iloc[-1] == 100


def test_downward_adjustment_has_a_three_percent_cap():
    data = quotes()
    data.loc[data.quote_date.lt("2025-01-18"), "price"] *= 2
    prediction = mp.forecast(mp.build_panel(data, "2025-01"))
    assert prediction.loc[prediction.series_id.eq("D"), "prediction"].iloc[-1] == pytest.approx(130 * .97)
    assert prediction.loc[prediction.series_id.eq("A"), "prediction"].iloc[-1] == 100


def test_scores_are_identical_with_future_prices_removed_or_changed():
    data = quotes()
    original = mp.forecast(mp.build_panel(data, "2025-01"))
    data.loc[data.quote_date.gt("2025-01-31"), "price"] = 9876
    later = mp.forecast(mp.build_panel(data.sample(frac=1, random_state=2), "2025-03"))
    pd.testing.assert_frame_equal(original.reset_index(drop=True),
                                  later[later.month.le("2025-01")].reset_index(drop=True), check_exact=True)


def test_missing_day_skips_month_and_preserves_exact_horizons():
    daily = quotes()
    data = daily[~(daily.market.eq("A") & daily.quote_date.eq("2025-02-14"))]
    panel = mp.forecast(mp.build_panel(data, "2025-03"))
    pairs = mp.paired(panel)
    january = pairs[pairs.month.eq("2025-01") & pairs.market.eq("A")]
    assert january.horizon.tolist() == [2]
    assert january.actual.tolist() == [123.]
    assert january.baseline.tolist() == [100.]
    assert not pairs.month.eq("2024-12").any()
    assert mp.paired(panel, same_year=False).month.eq("2024-12").any()


@pytest.mark.parametrize("column,value", [("unit", "kg"), ("source", "other"), ("price", 0.),
                                          ("price", np.inf), ("market", "another"), ("specification", "")])
def test_rejects_invalid_price_or_identity(column, value):
    data = quotes()
    data.loc[0, column] = value
    with pytest.raises(ValueError):
        mp.build_panel(data, "2025-03")


def test_duplicate_quotes_are_not_reweighted():
    data = quotes()
    with pytest.raises(ValueError, match="duplicate"):
        mp.build_panel(pd.concat([data, data.iloc[:1]], ignore_index=True), "2025-03")
    data.loc[data.market.eq("D"), "market"] = "B"
    with pytest.raises(ValueError, match="duplicate market"):
        mp.build_panel(data, "2025-03")


def test_model_selection_cannot_use_replay_labels():
    data = mp.build_panel(quotes(), "2025-03")
    data["month"] += 12
    with pytest.raises(ValueError, match="limited"):
        mp.rank_development(data, ["A"])


def test_overlapping_horizons_leave_out_a_whole_origin():
    rows = pd.DataFrame({"month": ["2025-01", "2025-01", "2025-02"],
                         "series_id": ["a", "a", "b"], "herb": ["党参", "党参", "白术"],
                         "actual": [5., 6., 2.], "baseline": [2., 2., 2.], "prediction": [4., 4., 3.]})
    result = mp.summary(rows)
    assert result["wins"] == 2 and result["losses"] == 1
    assert result["flat_mae"] == 1
    assert result["without_best_origin"] == result["without_best_herb"] == -1


def test_forward_scoring_does_not_use_revised_origins_or_missing_months():
    data = quotes()
    january = mp.forecast(mp.build_panel(data, "2025-01"))
    last = pd.Period("2025-01", "M")
    created = pd.Timestamp("2025-02-02 08:00:00+08:00")
    candidates = mp.pending_rows(january, ["A", "B"], last, created)
    assert len(candidates) == 4
    assert sorted(candidates.horizon.unique()) == [2, 3]
    data.loc[data.quote_date.lt("2025-02-01"), "price"] = 500.
    data = data[~(data.market.eq("A") & data.quote_date.eq("2025-03-20"))]
    panel = mp.build_panel(data, "2025-03")
    paired = mp.score_unissued(candidates, panel, pd.Period("2025-03", "M"))
    assert paired.score_status.value_counts().to_dict() == {"unexpired": 2, "missing": 1, "observed": 1}
    scored = paired[paired.score_status.eq("observed")].iloc[0]
    assert (scored.baseline, scored.actual) == (110., 123.)
    with pytest.raises(ValueError, match="issue date"):
        mp.score_unissued(candidates.assign(created_at="2025-03-02T00:00:00Z"), panel, last)
    with pytest.raises(ValueError, match="complete forecast origin"):
        mp.pending_rows(january, ["A", "X"], last, created)
