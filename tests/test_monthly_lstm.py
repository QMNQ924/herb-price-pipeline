from importlib import import_module, util
import io
import json

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training.monthly_baseline import IDENTITY, build_pairs, split_for_month
from herb_price_pipeline.training.monthly_models import FEATURE_COLUMNS, prepare_samples


def module():
    name = "herb_price_pipeline.training.monthly_lstm"
    assert util.find_spec(name) is not None, "monthly LSTM core has not been implemented"
    return import_module(name)


def fixture(end="2026-10"):
    months = pd.period_range("2020-01", end, freq="M")
    steps = np.arange(len(months))
    shared = 0.006 + 0.025 * np.sin(steps * 0.83) + 0.011 * np.cos(steps * 0.37)
    frames = []
    for sid in ("a", "b", "c", "d"):
        returns = shared if sid != "d" else 0.004 + 0.018 * np.cos(steps * 0.57)
        part = pd.DataFrame({"month": months.astype(str),
            "split": [split_for_month(m) for m in months],
            "price_mean": 20 * np.exp(np.cumsum(returns)), "complete_month": True})
        for key, value in dict(series_id=sid, source="zyctd", herb=f"herb_{sid}", market="market",
                              origin="origin", specification="standard", unit="", unit_status="unknown").items():
            part[key] = value
        frames.append(part)
    monthly = pd.concat(frames, ignore_index=True)
    selected = monthly[IDENTITY].drop_duplicates().reset_index(drop=True)
    return monthly, selected


def samples_for(monthly, selected):
    return prepare_samples(monthly, build_pairs(monthly), selected)


def test_h2_explicit_calendar_and_cutoff():
    from herb_price_pipeline.training.monthly_models import predict_one

    monthly, selected = fixture()
    assert set(build_pairs(monthly).horizon_months) == {1, 3}
    pairs = build_pairs(monthly, horizons=(2,))
    samples = prepare_samples(monthly, pairs, selected, horizons=(2,))
    assert at(samples, "2024-11", 2).exclusion_reason == "split_boundary"
    row = at(samples, "2026-05", 2)
    assert row.target_month == "2026-07"
    samples.loc[samples.target_month > row.origin_month, "actual"] = np.nan
    data = module().prepare_lstm_data(monthly, samples, row, ["b", "c"])
    assert data["train_target_end_month"] == "2026-05"
    assert data["train_origin_end_month"] == "2026-03"
    result = predict_one(monthly, samples, row, "xgboost", dict(max_depth=2, n_estimators=5))
    assert result["train_end_month"] == "2026-05"
    with pytest.raises(ValueError):
        build_pairs(monthly, horizons=(0, 2))


def at(samples, origin="2025-06", horizon=1):
    return samples[(samples.series_id == "a") & (samples.origin_month == origin)
                   & (samples.horizon_months == horizon)].iloc[0]


def prepared(horizon=1):
    monthly, selected = fixture()
    samples = samples_for(monthly, selected)
    row = at(samples, horizon=horizon)
    return monthly, selected, samples, row, module().prepare_lstm_data(monthly, samples, row, ["b", "c"])


def test_peer_selection_uses_only_initial_training_and_stable_tie_break():
    monthly, selected = fixture()
    result = module().select_peers(monthly, selected)
    target = result[result.target_series_id == "a"].sort_values("rank")
    assert target.peer_series_id.tolist() == ["b", "c", "d"]
    assert target.selected.tolist() == [True, True, False]
    assert target.n.tolist() == [59, 59, 59]
    assert result.selection_end_month.eq("2024-12").all()
    assert len(result) == 12
    assert result.groupby("target_series_id").selected.sum().eq(2).all()
    changed = monthly.copy()
    changed.loc[changed.month > "2024-12", "price_mean"] = 1e9
    pd.testing.assert_frame_equal(result, module().select_peers(changed, selected.sample(frac=1, random_state=3)))


@pytest.mark.parametrize("missing_kind", ["absent", "incomplete"])
def test_peer_returns_never_bridge_missing_calendar_month(missing_kind):
    monthly, selected = fixture()
    missing = (monthly.series_id == "b") & (monthly.month == "2022-05")
    if missing_kind == "absent":
        monthly = monthly[~missing]
    else:
        monthly.loc[missing, "complete_month"] = False
    result = module().select_peers(monthly, selected)
    pair = result[(result.target_series_id == "a") & (result.peer_series_id == "b")].iloc[0]
    assert pair.n == 57


@pytest.mark.parametrize("problem", ["short", "constant"])
def test_peer_selection_rejects_fewer_than_two_valid_candidates(problem):
    monthly, selected = fixture()
    if problem == "short":
        monthly = monthly[monthly.month <= "2021-12"]
    else:
        monthly.loc[monthly.series_id.isin(["b", "c", "d"]), "price_mean"] = 20.0
    with pytest.raises(ValueError, match="two|2"):
        module().select_peers(monthly, selected)


@pytest.mark.parametrize("horizon", [1, 3])
def test_preparation_keeps_calendar_order_observable_labels_and_training_only_scaling(horizon):
    monthly, _, samples, row, data = prepared(horizon)
    train = samples[samples.eligible & (samples.series_id == "a") & (samples.horizon_months == horizon)
                    & (samples.target_month <= row.origin_month) & (samples.origin_month < row.origin_month)]
    prices = monthly.pivot(index="month", columns="series_id", values="price_mean")
    raw = np.stack([np.log(prices.loc[pd.period_range(end=r.origin_month, periods=12, freq="M").astype(str),
                                        ["a", "b", "c"]].to_numpy()) for r in train.itertuples()])
    raw_target = np.log(train.actual.to_numpy() / train.origin_price.to_numpy())
    assert data["train_x"].dtype == data["predict_x"].dtype == data["train_y"].dtype == np.float32
    assert data["train_x"].shape == (len(train), 12, 3)
    assert data["predict_x"].shape == (1, 12, 3)
    np.testing.assert_allclose(data["center"], raw.mean(axis=(0, 1)), atol=1e-12)
    np.testing.assert_allclose(data["scale"], raw.std(axis=(0, 1)), atol=1e-12)
    np.testing.assert_allclose(data["train_x"] * np.asarray(data["scale"]) + data["center"], raw, atol=1e-7)
    assert data["target_center"] == pytest.approx(raw_target.mean())
    assert data["target_scale"] == pytest.approx(raw_target.std())
    np.testing.assert_allclose(data["train_y"] * data["target_scale"] + data["target_center"], raw_target, atol=1e-7)
    assert data["train_n"] == len(train)
    assert data["train_target_end_month"] == row.origin_month
    assert data["train_origin_end_month"] == str(pd.Period(row.origin_month, "M") - horizon)
    assert data["channel_series_ids"] == ["a", "b", "c"]


def test_prediction_peer_window_cannot_change_training_scalers():
    monthly, selected, samples, row, original = prepared()
    changed = monthly.copy()
    changed.loc[(changed.series_id == "b") & (changed.month == row.origin_month), "price_mean"] *= 100
    changed_samples = samples_for(changed, selected)
    result = module().prepare_lstm_data(changed, changed_samples, at(changed_samples), ["b", "c"])
    for key in ("train_x", "train_y", "center", "scale", "target_center", "target_scale"):
        np.testing.assert_array_equal(original[key], result[key])
    assert not np.array_equal(original["predict_x"], result["predict_x"])


def test_rolling_batch_keeps_each_origin_cutoff_and_peer_order():
    from herb_price_pipeline.training.monthly_models import KEY_COLUMNS

    monthly, selected = fixture()
    horizons = (1, 2, 3)
    samples = prepare_samples(monthly, build_pairs(monthly, horizons=horizons), selected, horizons=horizons)
    peers = {"a": ["d", "b"], "b": ["a", "c"]}
    requests = samples[samples.series_id.isin(peers) & samples.origin_month.isin(["2025-03", "2026-04"])]
    # Labels for forecasts themselves are never inputs, even in a batch of later forecasts.
    requests = requests.assign(actual=np.nan).sample(frac=1, random_state=5)
    samples = samples.sample(frac=1, random_state=7)
    results = module().prepare_lstm_batch(monthly.sample(frac=1, random_state=4), samples, requests, peers)
    assert len(results) == 12
    for row in requests.to_dict("records"):
        data = results[tuple(row[k] for k in KEY_COLUMNS)]
        origin, h, sid = row["origin_month"], row["horizon_months"], row["series_id"]
        history = monthly[monthly.month <= origin]
        past = samples[samples.target_month <= origin]
        isolated = module().prepare_lstm_data(history, past, row, peers[sid])
        allowed = past[past.eligible & (past.series_id == sid) & (past.horizon_months == h)]
        assert data["train_n"] == len(allowed)
        assert data["train_target_end_month"] == allowed.target_month.max() <= origin
        assert data["train_origin_end_month"] == allowed.origin_month.max() < origin
        assert data["channel_series_ids"] == [sid, *peers[sid]]
        for name, expected in isolated.items():
            np.testing.assert_array_equal(data[name], expected)


@pytest.mark.parametrize("corruption", ["duplicate", "target", "split", "lag", "source_gap"])
def test_rolling_batch_checks_every_training_window_and_rejects_duplicate_origins(corruption):
    monthly, selected = fixture()
    samples = samples_for(monthly, selected)
    requests = samples[(samples.series_id == "a") & (samples.horizon_months == 1)
                       & samples.origin_month.isin(["2025-03", "2025-07"])]
    idx = at(samples, "2025-05").name
    if corruption == "duplicate":
        requests = pd.concat([requests, requests.iloc[:1]])
    elif corruption == "target":
        samples.loc[idx, "target_month"] = "2025-07"
    elif corruption == "split":
        samples.loc[idx, "split"] = "test"
    elif corruption == "lag":
        samples.loc[idx, "lag_10"] += 1
    else:
        monthly.loc[(monthly.series_id == "c") & (monthly.month == "2025-05"), "complete_month"] = False
    with pytest.raises(ValueError):
        module().prepare_lstm_batch(monthly, samples, requests, {"a": ["b", "c"]})


def test_zero_variance_uses_unit_scale():
    monthly, selected = fixture()
    monthly["price_mean"] = 20.0
    samples = samples_for(monthly, selected)
    data = module().prepare_lstm_data(monthly, samples, at(samples), ["b", "c"])
    np.testing.assert_array_equal(data["scale"], [1.0, 1.0, 1.0])
    assert data["target_scale"] == 1.0
    np.testing.assert_array_equal(data["train_y"], np.zeros(data["train_n"], dtype=np.float32))
    np.testing.assert_allclose(data["train_x"], 0.0, atol=1e-12)


@pytest.mark.parametrize("problem", ["row_lag", "peer_prediction_gap", "peer_training_gap", "label",
                                     "sample_duplicate", "few_labels", "peer_identity"])
def test_preparation_rejects_contract_errors_and_missing_windows(problem):
    monthly, _, samples, row, _ = prepared()
    row = row.copy()
    peers = ["b", "c"]
    if problem == "row_lag":
        row["lag_4"] += 1
    elif problem.startswith("peer_") and problem.endswith("gap"):
        month = row.origin_month if problem == "peer_prediction_gap" else "2021-06"
        monthly = monthly[~((monthly.series_id == "b") & (monthly.month == month))]
    elif problem == "label":
        samples.loc[(samples.series_id == "a") & (samples.origin_month == "2023-06"), "actual"] *= 2
    elif problem == "sample_duplicate":
        samples = pd.concat([samples, samples.iloc[:1]])
    elif problem == "few_labels":
        row = at(samples, "2021-03")
    elif problem == "peer_identity":
        peers = ["a", "b"]
    with pytest.raises(ValueError):
        module().prepare_lstm_data(monthly, samples, row, peers)


@pytest.mark.parametrize("variant,channels", [("lstm_univariate", 1), ("lstm_multivariate", 3),
                                               ("lstm_peer_ablation", 3)])
@pytest.mark.parametrize("horizon", [1, 3])
def test_real_network_is_deterministic_future_invariant_and_checkpoint_reloads(variant, channels, horizon):
    torch = pytest.importorskip("torch")
    monthly, selected, _, row, data = prepared(horizon)
    params = dict(epochs=3, hidden_size=4, learning_rate=0.01, seed=20261110)
    first = module().fit_predict(data, variant, params)
    repeat = module().fit_predict(data, variant, params)
    changed = monthly.copy()
    changed.loc[changed.month > row.origin_month, "price_mean"] *= 10000
    changed_samples = samples_for(changed, selected)
    future_data = module().prepare_lstm_data(changed, changed_samples, at(changed_samples, horizon=horizon), ["b", "c"])
    future = module().fit_predict(future_data, variant, params)
    assert first["prediction"] > 0 and np.isfinite(first["prediction"])
    assert first["prediction"] == repeat["prediction"] == future["prediction"]
    diagnostic = first["diagnostic"]
    json.dumps(diagnostic, allow_nan=False)
    assert diagnostic["input_size"] == channels
    assert diagnostic["train_n"] == data["train_n"]
    assert diagnostic["final_loss"] >= 0 and np.isfinite(diagnostic["final_loss"])
    assert first["checkpoint"]["params"]["epochs"] == 3
    effective = np.asarray(first["checkpoint"]["predict_x"])
    assert effective.shape == (1, 12, channels)
    if variant == "lstm_peer_ablation":
        np.testing.assert_array_equal(effective[:, :, 1:], 0.0)
    buffer = io.BytesIO()
    torch.save(first["checkpoint"], buffer)
    buffer.seek(0)
    checkpoint = torch.load(buffer, map_location="cpu", weights_only=True)
    assert module().predict_checkpoint(checkpoint) == first["prediction"]
