from __future__ import annotations

from hashlib import sha256
import json

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training import weekly_challengers as wc
from herb_price_pipeline.training.dataset import Dataset, IDENTITIES
from herb_price_pipeline.training.weekly_direction import adjustment, fit_direction, weekly_inputs


def panel():
    records = []
    dates = pd.date_range("2024-08-04", periods=30, freq="W-SUN")
    for number, market in enumerate(("A", "B", "C", "D")):
        for i, date in enumerate(dates):
            current = float(30 + i % 3 + number)
            records.append(dict(week_end=date, series_id=f"s{number}", market=market,
                                herb="麦冬", specification="统", origin="川", price_close=current,
                                price_min=current - 1, price_mean=current, price_max=current,
                                weeks_since_last_price_change=0, split="train" if i < 20 else "test",
                                target_price_1w=current + i % 3 - 1 if i != 19 else np.nan))
    return pd.DataFrame(records).sample(frac=1, random_state=42)


def test_inputs_use_only_current_and_past_weeks_with_no_label_selection():
    frame = panel()
    cutoff = frame.week_end.max() - pd.Timedelta(weeks=4)
    early = frame[frame.week_end <= cutoff].drop(columns=["target_price_1w", "split"])
    full, ready = weekly_inputs(frame, ("A", "B", "C", "D"))
    part, history = weekly_inputs(early, ("A", "B", "C", "D"))
    pd.testing.assert_frame_equal(part, full.loc[early.index])
    pd.testing.assert_series_equal(history, ready.loc[early.index])
    assert ready.sum() == 4 * 19
    assert (part.matched_n == 4).all()


def test_gap_resets_history_and_mismatched_specs_never_share_price_levels():
    data = panel().sort_values(["series_id", "week_end"])
    data.loc[data.market.eq("D"), "origin"] = "浙"
    data = data.drop(index=data[data.market.eq("D")].index[19])
    inputs, ready = weekly_inputs(data, ("D",))
    isolated = data.market.eq("D")
    assert not ready[isolated].iloc[-1]
    assert inputs.loc[isolated, "matched_n"].eq(1).all()
    assert inputs.loc[isolated, "gap"].eq(0).all()
    assert pd.isna(inputs.loc[isolated, "move_12"].iloc[-1])


@pytest.mark.parametrize("problem", ["ambiguous", "week"])
def test_panel_rejects_ambiguous_records(problem):
    data = panel()
    if problem == "week":
        data.loc[data.index[0], "week_end"] += pd.Timedelta(days=1)
    else:
        data.loc[data.market.eq("B"), "market"] = "A"
    with pytest.raises(ValueError):
        weekly_inputs(data, ())


def test_ambiguous_or_low_direction_scores_stay_flat():
    change = adjustment([0.6, 0.4, 0.55, 0.01], [0.1, 0.45, 0.7, 0.5])
    np.testing.assert_allclose(change, [-0.01, 0, 0, 0.01])
    with pytest.raises(ValueError):
        adjustment([np.nan], [0.5])


def test_fit_ignores_all_labels_after_train_and_forecast_rejects_overlap():
    pytest.importorskip("sklearn")
    from threadpoolctl import threadpool_limits

    data = panel()
    since = data[data.split.eq("test")].week_end.min()
    with threadpool_limits(1):
        model = fit_direction(data, 1)
        assert model.train_n == 4 * 8
        expected = wc.predictions(data, model, since)
        data.loc[data.split.eq("test"), "target_price_1w"] = 99999
        other = fit_direction(data, 1)
        got = wc.predictions(data.drop(columns="target_price_1w"), other, since)
        for h in (1, 4):
            pd.testing.assert_frame_equal(expected[h], got[h])
            assert (got[h].target_date - got[h].week_end).eq(pd.Timedelta(weeks=h)).all()
        with pytest.raises(ValueError, match="origins"):
            wc.predictions(data, model, model.trained_through)
        data.loc[data.week_end.eq(model.trained_through), "target_price_1w"] = 100
        with pytest.raises(ValueError, match="boundary"):
            fit_direction(data, 1)


def forecasts():
    data = panel()
    rows = data[data.week_end.eq(data.week_end.max())].copy().reset_index(drop=True)
    rows["target_date"] = rows.week_end + pd.Timedelta(weeks=1)
    rows["prediction"] = rows.price_close + 1
    rows["model"] = "direction_1w"
    return rows


def test_forward_only_scores_exact_verifiable_target_dates_and_keeps_original_baseline():
    rows = forecasts()
    daily = rows[[*IDENTITIES, "target_date", "price_close"]].copy()
    daily["actual"] = daily.price_close + 2
    daily.loc[0, "target_date"] -= pd.Timedelta(days=1)
    daily.loc[1, "origin"] = "other"
    prices = daily.set_index([*IDENTITIES, "target_date"]).actual
    date = rows.target_date.iloc[0]
    report, _ = wc.forward_scores(rows, prices, date)
    assert report["direction_1w"]["unexpired"] == 4
    report, table = wc.forward_scores(rows, prices, date + pd.Timedelta(days=1))
    assert table.actual.notna().sum() == 2
    result = report["direction_1w"]
    assert result["missing"] == 2
    assert result["observed"]["last_quote"]["mae"] == 2
    assert result["observed"]["challenger"]["mae"] == 1


def test_all_flat_rows_count_and_one_week_does_not_imply_robustness():
    rows = forecasts()
    rows["actual"] = rows.price_close
    rows.loc[0, "actual"] += 5
    stats = wc.compare(rows)
    assert (stats["wins"], stats["losses"], stats["flat_total_error"]) == (1, 3, 3)
    assert (stats["last_quote_exact"], stats["challenger_exact"], stats["direction_correct"]) == (3, 0, 1)
    assert stats["challenger"]["n"] == 4
    assert stats["saved_without_best_week"] == 0
    with pytest.raises(ValueError, match="paired"):
        wc.compare(pd.concat([rows, rows]))


def test_unissued_forecast_checks_digest_and_target_cutoff(tmp_path):
    rows = forecasts()
    pending = tmp_path / "pending.csv"
    rows.to_csv(pending, index=False)
    metadata = {"artifacts": {"pending.csv": sha256(pending.read_bytes()).hexdigest()}}
    manifest = tmp_path / "report.json"
    for field, offset in [("week_end", 1), ("target_date", 0)]:
        metadata["created_at"] = (rows[field].iloc[0] + pd.Timedelta(days=offset)).isoformat() + "+08:00"
        manifest.write_text(json.dumps(metadata))
        if offset:
            assert len(wc.read_pending(tmp_path)) == 4
        else:
            with pytest.raises(ValueError, match="late"):
                wc.read_pending(tmp_path)
    pending.write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        wc.read_pending(tmp_path)


def test_sunday_evidence_validates_source_and_hash(tmp_path):
    rows = forecasts()
    daily = rows[list(IDENTITIES)].assign(quote_date=rows.week_end, price=rows.price_close,
                                          source="zyctd", unit="", unit_status="unknown")
    path = tmp_path / "prices.csv"
    entry = dict(role="price_csv", path_base="project_root", path=path.name)
    batch = Dataset(rows, {"inputs": [entry]}, tmp_path, "sha", "manifest_sha")
    daily.to_csv(path, index=False)
    entry["sha256"] = sha256(path.read_bytes()).hexdigest()
    assert len(wc.sunday_quotes(batch, tmp_path)) == 4
    daily.assign(source="different").to_csv(path, index=False)
    with pytest.raises(ValueError, match="hash"):
        wc.sunday_quotes(batch, tmp_path)
    entry["sha256"] = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="source"):
        wc.sunday_quotes(batch, tmp_path)
