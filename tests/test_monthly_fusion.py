from importlib import import_module
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def f():
    return import_module("herb_price_pipeline.training.monthly_fusion")


def test_monthly_report_has_real_cutoff_and_release(f):
    html = """<div class="zixun-item-box"><a href="https://www.zyctd.com/jiedu/123.html">
    <span> 2023年7月综合200指数解读 </span></a>
    <p>截止2023年7月28日，中药材综合200指数报收于3570.18点</p>
    <span> 2023-08-03 15:11 </span></div>"""
    (row,) = f.parse_reports(html)
    assert row["as_of"] == "2023-07-28" and row["published"] == "2023-08-03"
    assert row["value"] == 3570.18
    with pytest.raises(ValueError):
        f.parse_reports(html.replace("7月28日", "8月28日"))


def test_index_requires_released_consecutive_reports(f):
    r = pd.DataFrame(
        {
            "as_of": ["2024-01-29", "2024-02-29", "2024-04-30"],
            "published": ["2024-02-03", "2024-03-15", "2024-05-03"],
            "value": [100, 120, 150],
        }
    )
    dates = pd.period_range("2024-01", "2024-05", freq="M")
    idx = f.index_change(r, dates)
    assert np.isclose(idx.iloc[2], np.log(1.2))
    assert idx.dropna().index.tolist() == [dates[2]]
    r.loc[1, "published"] = "2024-04-01"
    assert f.index_change(r, dates).isna().all()


def test_no_cross_spec_or_missing_month_return(f):
    df = pd.DataFrame(
        {
            "code": list("aaabb"),
            "month": ["2024-01", "2024-02", "2024-04", "2024-02", "2024-03"],
            "price": [10.0, 12.0, 13.0, 500.0, 450.0],
            "herb": "H",
            "source": "s",
        }
    )
    t = f.source_returns(df)
    assert np.isclose(t.loc[("s", "H", "2024-02"), "change"], np.log(1.2))
    assert np.isclose(t.loc[("s", "H", "2024-03"), "change"], np.log(0.9))
    assert ("s", "H", "2024-04") not in t.index
    with pytest.raises(ValueError):
        f.source_returns(pd.concat([df, df]))


def test_context_is_not_province_support(f):
    t = pd.DataFrame(
        [
            dict(
                herb="A",
                origin="X",
                applicability="context_only",
                published_at="2025-04-02",
                known_from="2025-05-03",
                effective_start="2025-04-01",
                effective_end="2025-06-01",
            )
        ]
    )
    out = f.policy_features(
        t, "A", "X", pd.period_range("2025-04", "2025-06", freq="M")
    )
    assert out.context.tolist() == [0, 1, 0]
    assert not out.direct.any()


def test_train_boundary_and_unseen_herbs(f):
    rows = pd.DataFrame(
        {
            "group": ["core", "core", "transfer", "core"],
            "target": ["2025-12", "2026-02", "2025-12", "2026-01"],
            "h": [1, 1, 1, 3],
            "actual": [5.0, 9.0, 2.0, 4.0],
        }
    )
    assert f.train_mask(rows, "2026-01", 1).tolist() == [True, False, False, False]


def test_feature_window_cannot_see_future(f):
    t = pd.period_range("2022-01", periods=30, freq="M")
    x = pd.Series(np.arange(30) + 10.0, index=t)
    z = f.local_features(x)
    x.iloc[-1] *= 10
    pd.testing.assert_frame_equal(z.iloc[:-1], f.local_features(x).iloc[:-1])
    x.iloc[-3] = np.nan
    assert pd.isna(f.local_features(x).iloc[-1]["vol3"])


def test_three_way_direction_and_pooled_error(f):
    t = pd.DataFrame(
        dict(base=[4.0, 5.0, 6.0], actual=[5.0, 4.0, 6.0], prediction=[6.0, 5.0, 6.0])
    )
    m = f.metrics(t)
    assert m["da"] == pytest.approx(200 / 3)
    assert m["mae"] == pytest.approx(2 / 3)
    assert m["mape"] == pytest.approx(15.0)


def test_prospective_only_after_release_and_complete(f):
    frame = pd.DataFrame(
        dict(
            code=["a"] * 3,
            target=["2026-12", "2027-01", "2027-02"],
            prediction=10.0,
            issued=["2026-12-26"] * 3,
        )
    )
    actual = pd.DataFrame(
        dict(code=["a"] * 3, month=frame.target, price=[15.0, 12.0, 16.0])
    )
    result = f.score_issued(frame, actual, "2027-02-20")
    assert result.status.tolist() == ["late", "scored", "pending"]
    assert result.actual.dropna().tolist() == [12.0]


def test_daily_months_ignore_partial_and_reject_duplicated_days(f):
    q = pd.DataFrame(
        dict(
            code="x",
            date=pd.date_range("2024-02-01", periods=31).astype(str),
            price=10.0,
        )
    )
    assert f.complete_months(q, "2024-03").month.tolist() == ["2024-02"]
    assert f.complete_months(q, "2024-02").empty
    assert f.complete_months(q.iloc[1:], "2024-03").empty
    with pytest.raises(ValueError):
        f.complete_months(pd.concat([q, q.iloc[:1]]), "2024-03")


def test_ablations_mask_whole_blocks_and_use_training_scale(f):
    x = np.arange(60.0).reshape(5, 3, 4)
    a = f.standardize(x, 4, [1, 3])
    assert not a[:, :, (1, 3)].any()
    assert np.allclose(a[:4].mean(axis=(0, 1)), 0)
    x[-1] *= 200
    assert np.allclose(a[:4], f.standardize(x, 4, [1, 3])[:4])


def test_only_core_supplies_peer_channels(f):
    price = pd.DataFrame(
        np.random.default_rng(3).uniform(1, 2, size=(72, 5)),
        index=pd.period_range("2020-01", periods=72, freq="M"),
        columns=list("ABCDE"),
    )
    peers = f.pick_peers(price, ["A", "B", "C"])
    assert all(set(v) <= set("ABC") - {k} for k, v in peers.items())
    price.iloc[-12:] *= 2
    assert peers == f.pick_peers(price, ["A", "B", "C"])


def test_deterministic_lstm_and_heldout_invariance(f):
    pytest.importorskip("torch")
    x = np.random.default_rng(1).normal(size=(12, 6, 4))
    y = np.arange(10.0) / 100
    a, _ = f.lstm(x, y, 11, epochs=2)
    x[-1] *= 30
    b, _ = f.lstm(x, y, 11, epochs=2)
    assert a.shape == (2,) and a[0] == b[0]


def test_windows_cannot_skip_gap_or_use_partial_target(f):
    t = pd.period_range("2020-01", periods=36, freq="M")
    p = pd.Series(20.0, index=t)
    x = pd.DataFrame({"a": np.ones(36)}, index=t)
    p.iloc[15] = np.nan
    samples = list(f.windows(p, x, 1))
    assert all(len(seq) == 6 for _, seq in samples)
    assert not any(i == 14 or 15 <= i <= 26 for i, _ in samples)
    assert samples[-1][0] == 35


def test_replay_requires_same_prices_and_keys(f):
    base = dict(
        code="a",
        origin="2026-01",
        target="2026-02",
        h=1,
        actual=10.0,
        base=9.0,
        prediction=9.0,
        model="arima",
    )
    history = pd.DataFrame([base])
    current = pd.DataFrame([{**base, "model": "full"}])
    f.check_reference(history, current)
    with pytest.raises(ValueError):
        f.check_reference(history, current.assign(base=8.0))
    with pytest.raises(ValueError):
        f.check_reference(history, current.assign(target="2026-03"))


def test_frozen_origin_region_does_not_shadow_forecast_origin(f):
    old = pd.DataFrame(
        [
            dict(
                series_id="x",
                herb="X",
                origin="四川",
                split="test",
                origin_price=6.0,
                origin_month="2026-01",
                target_month="2026-02",
                horizon_months=1,
                actual=7.0,
                prediction=5.0,
                model="arima",
            )
        ]
    )
    assert f.reference_rows(old).origin.tolist() == ["2026-01"]
