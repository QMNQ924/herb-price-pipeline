import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training.weekly_follow import follow_four


def panel(direction=1):
    rows = []
    dates = pd.date_range("2025-12-14", periods=5, freq="W-SUN")
    # For both directions A follows part of the gap, B is capped, C leads,
    # and D only moved once. All four markets end above/below the first week.
    for market, changes in {
        "A": [0, 2, 2, 5, 5],
        "B": [0, 0, 1, 1, 2],
        "C": [0, 5, 10, 10, 14],
        "D": [0, 0, 4, 4, 4],
    }.items():
        for day, change in zip(dates, changes, strict=True):
            rows.append(dict(series_id=f"series-{market}", herb="黄连", origin="重庆",
                             specification="鸡爪统", market=market, week_end=day,
                             price_close=100.0 + change * direction))
    return pd.DataFrame(rows)


@pytest.mark.parametrize("direction,expected", [
    (1, [108.6, 106.08, 114., 104.]),
    (-1, [91.4, 94.08, 86., 96.]),
])
def test_follow_both_directions_caps_and_preserves_shuffled_index(direction, expected):
    frame = panel(direction).sample(frac=1, random_state=23)
    original = frame.copy()
    out = follow_four(frame)
    pd.testing.assert_frame_equal(frame, original)
    assert list(out.columns) == ["prediction", "eligible"]
    assert out.index.equals(frame.index)
    assert out.eligible.dtype == bool
    assert out.loc[[4, 9, 14, 19], "eligible"].tolist() == [True, True, True, False]
    assert out.loc[[4, 9, 14, 19], "prediction"].tolist() == expected
    early = frame.week_end < frame.week_end.max()
    assert not out.loc[early, "eligible"].any()
    np.testing.assert_array_equal(out.loc[early, "prediction"], frame.loc[early, "price_close"])


@pytest.mark.parametrize("field", ["origin", "specification", "herb"])
def test_distinct_quotes_cannot_fill_a_missing_market(field):
    frame = panel()
    frame.loc[frame.market == "D", field] = "其他"
    assert not follow_four(frame).eligible.any()


def test_market_count_and_calendar_gaps():
    frame = panel()
    assert not follow_four(frame.drop(index=15)).eligible.any()  # missing fourth lag
    assert not follow_four(frame.drop(index=19)).eligible.any()  # missing current quote
    fifth = frame[frame.market == "D"].assign(market="E", series_id="other")
    assert not follow_four(pd.concat([frame, fifth], ignore_index=True)).eligible.any()
    gap = follow_four(frame.drop(index=2))
    assert not gap.loc[4, "eligible"]
    assert gap.loc[9, "eligible"]


@pytest.mark.parametrize("last", [99., 100.])
def test_one_opposite_or_flat_market_prevents_adjustment(last):
    frame = panel()
    frame.loc[19, "price_close"] = last
    assert not follow_four(frame).eligible.any()


def test_two_rises_with_one_reversal_are_not_two_net_rises():
    frame = panel()
    frame.loc[1:4, "price_close"] = [102., 101., 105., 105.]
    assert not follow_four(frame).loc[4, "eligible"]


def test_duplicate_market_rejected():
    frame = panel()
    duplicate = frame.iloc[[-1]].assign(series_id="other")
    with pytest.raises(ValueError, match="duplicate"):
        follow_four(pd.concat([frame, duplicate], ignore_index=True))


def test_future_quotes_and_labels_cannot_affect_prior_predictions():
    frame = panel()
    future = frame.iloc[[4, 9, 14, 19]].assign(week_end=pd.Timestamp("2026-01-18"), price_close=999.)
    extended = pd.concat([frame, future], ignore_index=True)
    extended["target_price_4w"] = -1
    extended["split"] = "inference"
    pd.testing.assert_frame_equal(follow_four(frame), follow_four(extended).iloc[:len(frame)])


@pytest.mark.parametrize("end,prices,expected,signals", [
    ("2025-07-20", [[350, 310, 310, 310, 300], [350, 320, 320, 320, 300],
                    [360, 330, 330, 330, 330], [320, 310, 310, 310, 275]],
     [290., 290., 330., 275.], [True, True, False, True]),
    ("2026-07-19", [[370, 330, 330, 330, 330], [340, 340, 328, 320, 320],
                    [370, 360, 350, 350, 335], [340, 340, 340, 340, 300]],
     [330., 312., 321.6, 300.], [False, True, True, False]),
])
def test_replay_matches_validation_and_retrospective_examples(end, prices, expected, signals):
    # Five observed closes from batch 20261104T073631888000Z. No target data.
    frame = panel()
    frame["week_end"] = np.tile(pd.date_range(end=end, periods=5, freq="W-SUN"), 4)
    frame["market"] = np.repeat(["亳州药市", "安国药市", "玉林药市", "荷花池药市"], 5)
    frame["price_close"] = np.asarray(prices).ravel()
    result = follow_four(frame).loc[frame.week_end == pd.Timestamp(end)]
    assert result.prediction.tolist() == expected
    assert result.eligible.tolist() == signals
