from importlib import import_module
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def m():
    return import_module("herb_price_pipeline.training.monthly_hurdle")


def test_gate_uses_history_only_and_no_calendar_bridging(m):
    price = pd.Series(
        [10.0] * 10 + [11.0, 11.0, 12.0],
        index=pd.period_range("2024-01", periods=13, freq="M"),
    )
    f = m.activity(price)
    assert f.iloc[11]["rate3"] == pytest.approx(1 / 3)
    assert f.iloc[11]["quiet"] == 1
    price.iloc[-1] = 99.0
    pd.testing.assert_frame_equal(f.iloc[:-1], m.activity(price).iloc[:-1])
    price.iloc[2] = np.nan
    assert m.activity(price).iloc[11].isna().all()


def test_only_training_changes_go_to_regression(m):
    frame = pd.DataFrame(
        {
            "group": ["core", "core", "core", "transfer", "core"],
            "target": ["2026-01", "2026-01", "2026-02", "2026-01", "2026-01"],
            "actual": [11.0, 10.0 + 1e-10, 11.0, 20.0, 9.0],
            "base": 10.0,
            "h": [1, 1, 1, 1, 2],
        }
    )
    train, moved = m.masks(frame, "2026-01", 1)
    assert train.tolist() == [True, True, False, False, False]
    assert moved.tolist() == [True, False, False, False, False]


def test_hard_and_soft_do_not_consult_true_prices(m):
    rows = m.combine(
        np.array([10.0, 10.0]), np.array([0.4, 0.5]), np.array([8.0, 13.0])
    )
    assert rows["hard"].tolist() == [10.0, 13.0]
    assert rows["soft"] == pytest.approx([9.2, 11.5])
    with pytest.raises(ValueError):
        m.combine(np.array([1.0]), np.array([1.1]), np.array([2.0]))


def test_gate_precision_recall_and_no_denominator(m):
    scores = m.detection(
        np.array([False, False, True, True]), np.array([0.1, 0.6, 0.5, 0.9])
    )
    assert (scores["tp"], scores["tn"], scores["fp"], scores["fn"]) == (2, 1, 1, 0)
    assert scores["precision"] == pytest.approx(2 / 3)
    assert scores["recall"] == 1.0
    assert np.isnan(m.detection(np.array([False]), np.array([0.1]))["recall"])


def test_probability_invariant_to_other_test_rows(m):
    x = np.arange(36.0).reshape(12, 3)
    y = np.array([0, 1] * 5)
    a, params = m.classify(x[:10], y, x[10:])
    x[11] *= 50
    b, _ = m.classify(x[:10], y, x[10:])
    assert a[0] == b[0]
    assert np.allclose(a[0], m.apply_gate(params, x[10:])[0])


def test_daily_features_respect_cutoff_and_missing_days(m):
    dates = pd.date_range("2024-01-01", "2024-02-29")
    q = pd.DataFrame({"date": dates.astype(str), "code": "a", "price": 10.0})
    q.loc[25:, "price"] = 11.0
    f = m.daily_features(q)
    jan = f.iloc[0]
    assert jan.quiet_days == 5
    assert jan.last_gap > 0
    assert f.iloc[1].quiet_days == 34
    q.loc[40:, "price"] = 50.0
    pd.testing.assert_series_equal(m.daily_features(q).iloc[0], jan)
    assert m.daily_features(q.drop(index=1)).origin.tolist() == ["2024-02"]
    with pytest.raises(ValueError):
        m.daily_features(pd.concat([q, q.iloc[[0]]]))


def test_balanced_gate_handles_imbalance_without_changing_label_cutoff(m):
    x = np.zeros((20, 3))
    y = np.arange(20) < 18
    prob, _ = m.classify(x, y, x, balanced=True)
    assert np.allclose(prob, 0.5, atol=0.001)


def test_extra_events_scope_and_publication_window(m):
    e = pd.DataFrame(
        [
            dict(
                doc="d",
                herb="甲",
                origin="四川",
                scope="county",
                area="sc1",
                published="2024-02-02",
                known="2024-03-01",
            )
        ]
    )
    t = pd.period_range("2024-02", periods=5, freq="M")
    q = m.events_at(e, "甲", "四川", "sc1", t)
    assert q.county_3m.tolist() == [0, 1, 1, 1, 0]
    assert m.events_at(e, "甲", "四川", "sc2", t).to_numpy().sum() == 0
    assert m.events_at(e, "甲", "较广", None, t).to_numpy().sum() == 0
    with pytest.raises(ValueError):
        m.events_at(pd.concat([e, e]), "甲", "四川", "sc1", t)


def test_weather_incomplete_not_a_zero_or_full_sum(m):
    x = pd.DataFrame(
        dict(
            weather_date=pd.date_range("2024-02-01", periods=30),
            area_id="abc",
            temperature_mean_c=10.0,
            temperature_min_c=-1.0,
            temperature_max_c=12.0,
            precipitation_mm=1.0,
            relative_humidity_pct=70.0,
            wind_speed_m_s=2.0,
        )
    )
    a = m.weather_months(x)
    assert len(a) == 1 and a.iloc[0].rain == 29 and a.iloc[0].frost_days == 29
    x.loc[1, "precipitation_mm"] = np.nan
    assert m.weather_months(x).empty
    with pytest.raises(ValueError):
        m.weather_months(pd.concat([x, x]))


def test_county_lower_bound_not_treated_as_province_value(m):
    rec = pd.DataFrame(
        [
            dict(
                herb="甲",
                origin="四川",
                area="sc1",
                kind="lower_bound_mu",
                value=100,
                published="2024-02-02",
                known="2024-02-02",
                period_end="2024-03-02",
            )
        ]
    )
    t = pd.period_range("2024-02", periods=3, freq="M")
    a = m.area_at(rec, "甲", "四川", "sc1", t)
    assert a.province_mu.isna().all() and a.county_mu.isna().all()
    assert a.lower_bound_mu.dropna().tolist() == [100, 100]
    assert m.area_at(rec, "甲", "四川", "sc2", t).isna().all().all()
