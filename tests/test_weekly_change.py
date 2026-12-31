import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training.weekly_change import (
    change_inputs, choose_threshold, fit_change, metrics, rank_watch,
)
from tests.test_weekly_challengers import panel


def test_change_inputs_do_not_peek_at_label_availability_or_later_weeks():
    frame = panel()
    cutoff = frame.week_end.max() - pd.Timedelta(weeks=3)
    part = frame[frame.week_end <= cutoff].drop(columns=["split", "target_price_1w"])
    ahead, ready = change_inputs(frame, ("A", "B"))
    now, eligible = change_inputs(part, ("A", "B"))
    pd.testing.assert_frame_equal(now, ahead.loc[part.index], check_exact=True)
    pd.testing.assert_series_equal(eligible, ready.loc[part.index])


def watch():
    return pd.DataFrame(dict(
        series_id=["s4", "s2", "s3", "s1"], price_close=[10.] * 4,
        week_end=[pd.Timestamp("2025-01-05")] * 4,
        target_date=[pd.Timestamp("2025-01-12")] * 4,
        change_score=[.1, .7, .4, .7], direction=[1, 1, -1, -1],
        prior_changed=[False, True, False, False],
        actual=[11., 10., 9., 8.],
    ))


def test_threshold_uses_validation_only_and_includes_tied_scores():
    pytest.importorskip("sklearn")
    frame = watch()
    assert choose_threshold(frame) == pytest.approx(.1)
    with pytest.raises(ValueError, match="validation"):
        choose_threshold(frame.assign(target_date=pd.Timestamp("2026-01-04")))
    with pytest.raises(ValueError, match="validation"):
        choose_threshold(frame.assign(actual=np.nan))
    with pytest.raises(ValueError, match="classes"):
        choose_threshold(frame.assign(actual=10.))


def test_tied_ranks_deterministic_and_missing_outcomes_do_not_reorder_review():
    pytest.importorskip("sklearn")
    frame = watch()
    ranked = rank_watch(frame, .7)
    assert ranked.review_rank.tolist() == [4, 2, 3, 1]
    assert ranked.alert.tolist() == [False, True, False, True]
    report = metrics(ranked, top_k=(1, 2))
    assert report["alerts"]["tp"] == report["alerts"]["fp"] == 1
    assert report["alerts"]["fn"] == 2
    assert report["alerts"]["f1"] == pytest.approx(.4)
    assert report["direction"]["correct_when_alert_and_changed"] == 1
    assert report["top_k"]["1"]["tp"] == 1
    ranked.loc[3, "actual"] = np.nan
    report = metrics(ranked, top_k=(1, 2))
    assert report["n"] == 3 and report["unscored"] == 1
    assert report["top_k"]["1"]["tp"] == 0
    assert report["top_k"]["1"]["unscored"] == 1
    assert report["top_k"]["2"]["fp"] == 1


def test_no_events_do_not_produce_spurious_direction_or_precision():
    pytest.importorskip("sklearn")
    no_events = rank_watch(watch().assign(actual=10.), .9)
    report = metrics(no_events)
    assert report["alerts"]["tn"] == 4
    assert report["alerts"]["precision"] is None
    assert report["average_precision"] is None
    assert report["direction"]["accuracy_on_changed"] is None


def test_forecast_does_not_read_future_targets_or_output_a_price():
    pytest.importorskip("sklearn")
    from threadpoolctl import threadpool_limits

    frame = panel()
    when = frame.loc[frame.split.eq("test"), "week_end"].min()
    with threadpool_limits(1):
        model = fit_change(frame)
        original = model.predict(frame, when)
        assert "prediction" not in original
        assert "actual" not in original
        assert original.change_score.between(0, 1).all()
        assert model.train_n == 32
        frame.loc[frame.split.eq("test"), "target_price_1w"] = -1000.
        got = fit_change(frame).predict(frame.drop(columns="target_price_1w"), when)
        pd.testing.assert_frame_equal(original, got)
        with pytest.raises(ValueError, match="overlap"):
            model.predict(frame, model.trained_through)
        with pytest.raises(ValueError, match="boundary"):
            fit_change(frame.assign(split="train"))


def test_rank_watch_rejects_duplicates_and_invalid_scores():
    rows = watch()
    for invalid in [rows.assign(change_score=np.inf), rows.assign(change_score=np.nan),
                    rows.assign(series_id="same")]:
        with pytest.raises(ValueError, match="scores"):
            rank_watch(invalid, .1)


def test_auc_and_direction_are_computed_on_the_correct_denominators():
    pytest.importorskip("sklearn")
    frame = watch().assign(change_score=[.95, .05, .9, .85], direction=[1, -1, 1, -1])
    result = metrics(rank_watch(frame, .88))
    assert result["average_precision"] == result["pr_auc_trapezoid"] == 1.0
    assert result["direction"]["accuracy_on_changed"] == pytest.approx(2 / 3)
    assert result["direction"]["accuracy_when_alert_and_changed"] == .5


def test_new_origin_watch_excludes_current_sunday_and_keeps_missing_targets_unscored(monkeypatch):
    pytest.importorskip("sklearn")
    from types import SimpleNamespace

    from herb_price_pipeline.training.dataset import IDENTITIES
    from scripts.evaluate_weekly_change import extension, wc

    dates = pd.date_range("2026-11-01", periods=4, freq="W-SUN")
    frame = pd.DataFrame([
        dict(series_id=f"s{i}", herb="党参", origin="甘肃", specification="小条", market=f"m{i}",
             week_end=day, price_close=10. + j)
        for j, day in enumerate(dates) for i in (1, 2)
    ])
    # Missing target for s1 at Nov 8. Nov 22 is in progress at snapshot time.
    prices = frame.drop(index=2).rename(columns={"week_end": "quote_date"})
    daily = prices.set_index([*IDENTITIES, "quote_date"]).price_close
    monkeypatch.setattr(wc, "sunday_quotes", lambda *_: daily)
    batch = SimpleNamespace(
        frame=frame, manifest={"purpose": "inference", "built_at": "2026-11-22T01:00:00+00:00"},
    )

    def predict(inputs, since):
        assert inputs.week_end.max() == dates[2]
        assert since == dates[0]
        return inputs.assign(target_date=inputs.week_end + pd.Timedelta(weeks=1),
                             direction=1, change_score=.3, prior_changed=True)

    model = SimpleNamespace(predict=predict)
    stats, replay, pending = extension(batch, model, .2, pd.Timestamp("2026-11-22T02:00:00Z"))
    assert stats["overall"]["unscored"] == 1
    assert stats["overall"]["n"] == 2
    assert stats["unavailable_origins"] == 1
    assert replay.week_end.max() == dates[1]
    assert pending.empty  # A target on the local creation date is no longer prospective.

    batch.manifest["built_at"] = "2026-11-20T01:00:00+00:00"
    _, _, pending = extension(batch, model, .2, pd.Timestamp("2026-11-20T02:00:00Z"))
    assert len(pending) == 2
    assert pending.target_date.eq(dates[3]).all()
    assert set(pending.columns).isdisjoint({"actual", "prediction", "changed"})
    with pytest.raises(ValueError, match="future"):
        extension(batch, model, .2, pd.Timestamp("2026-11-18T02:00:00Z"))
