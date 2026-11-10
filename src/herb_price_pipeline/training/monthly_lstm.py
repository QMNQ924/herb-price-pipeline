"""Small rolling monthly LSTMs with frozen peers and observable labels only.

The three variants share supervised samples and train-only preprocessing. Source
publication times remain unknown: these are retrospective snapshot experiments.
PyTorch is imported lazily so non-training consumers do not require it.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from herb_price_pipeline.training.monthly_baseline import TOLERANCE, split_for_month
from herb_price_pipeline.training.monthly_models import (
    FEATURE_COLUMNS, KEY_COLUMNS, _bools, _months, _positive, _require,
)

SELECTION_END_MONTH = "2024-12"
VARIANTS = ("lstm_univariate", "lstm_multivariate", "lstm_peer_ablation")


def _calendar(monthly, series_ids):
    _require(monthly, ["series_id", "month", "price_mean", "complete_month"], "monthly")
    if not set(series_ids) <= set(monthly.series_id):
        raise ValueError("selected series missing from monthly calendar")
    calendar = monthly[monthly.series_id.isin(series_ids)].copy()
    _months(calendar.month, "month")
    if calendar.duplicated(["series_id", "month"]).any():
        raise ValueError("duplicate monthly series/month key")
    calendar["complete_month"] = _bools(calendar.complete_month, "complete_month")
    return {sid: part.set_index("month").sort_index() for sid, part in calendar.groupby("series_id")}


def select_peers(monthly, selected):
    """Rank every candidate using adjacent complete 2020--2024 log returns.

    Exactly two eligible peers are required for every target. Reindexing the
    calendar before differencing prevents a missing month becoming a long return.
    Undefined correlations and fewer than 24 paired returns cannot be selected.
    """
    _require(selected, ["series_id"], "selected")
    if selected.series_id.isna().any() or selected.series_id.duplicated().any():
        raise ValueError("selected series_id must be nonmissing and unique")
    ids = sorted(selected.series_id.tolist())
    prices = _calendar(monthly, ids)
    months = pd.period_range("2020-01", SELECTION_END_MONTH, freq="M").astype(str)
    returns = {}
    for sid in ids:
        part = prices[sid].reindex(months)
        observed = part.price_mean.where(part.complete_month.eq(True)).astype(float)
        _positive(observed.dropna(), "peer selection prices")
        returns[sid] = np.log(observed).diff()
    records = []
    for target in ids:
        candidates = []
        for peer in ids:
            if peer == target:
                continue
            paired = pd.concat([returns[target], returns[peer]], axis=1).dropna().to_numpy(float)
            count = len(paired)
            correlation = np.nan
            if count >= 24 and np.ptp(paired[:, 0]) > 1e-12 and np.ptp(paired[:, 1]) > 1e-12:
                correlation = float(np.corrcoef(paired.T)[0, 1])
            candidates.append(dict(target_series_id=target, peer_series_id=peer,
                correlation=correlation, n=count, selected=False, rank=None,
                selection_end_month=SELECTION_END_MONTH))
        valid = sorted((item for item in candidates if np.isfinite(item["correlation"])),
                       key=lambda item: (-abs(item["correlation"]), item["peer_series_id"]))
        if len(valid) < 2:
            raise ValueError(f"{target} requires two valid peers with at least 24 paired returns")
        for rank, item in enumerate(valid, start=1):
            item.update(rank=rank, selected=rank <= 2)
        records.extend(candidates)
    result = pd.DataFrame(records)
    result["rank"] = pd.array(result["rank"], dtype="Int64")
    return result.sort_values(["target_series_id", "peer_series_id"]).reset_index(drop=True)


def _window(prices, channels, origin):
    months = pd.period_range(end=origin, periods=12, freq="M").astype(str)
    if months[0] < "2020-01":
        raise ValueError("LSTM window precedes the initial training calendar")
    columns = []
    for sid in channels:
        part = prices[sid].reindex(months)
        if not part.complete_month.eq(True).all():
            raise ValueError(f"incomplete 12-month LSTM window for {sid} at {origin}")
        values = part.price_mean.to_numpy(float)
        _positive(values, "LSTM window prices")
        columns.append(values)
    return np.stack(columns, axis=1)


def _check_lags(row, window):
    provided = np.asarray([row[key] for key in FEATURE_COLUMNS], dtype=float)
    _positive(provided, "LSTM sample lag prices")
    if not np.allclose(provided, window[::-1, 0], rtol=0, atol=TOLERANCE):
        raise ValueError("sample lag window disagrees with monthly calendar")
    if not np.isclose(float(row["origin_price"]), window[-1, 0], rtol=0, atol=TOLERANCE):
        raise ValueError("sample origin_price disagrees with monthly calendar")


def prepare_lstm_data(monthly, samples, row, peer_ids):
    """Build common 12-by-3 inputs and fit scalers only on observable training.

    Training targets are horizon-specific log changes. Every qualifying training
    row must have all peer windows; missing peers raise instead of dropping rows.
    The prediction row's future target is deliberately never used here.
    """
    row = dict(row)
    peers = list(peer_ids)
    channels = [row["series_id"]] + peers
    if len(peers) != 2 or len(set(channels)) != 3:
        raise ValueError("LSTM requires two distinct peers different from its target")
    if row.get("eligible") not in (True, np.bool_(True)):
        raise ValueError("cannot prepare an ineligible LSTM sample")
    origin = row["origin_month"]
    _months([origin, row["target_month"]], "prediction month")
    horizon = int(row["horizon_months"])
    if horizon not in (1, 3) or str(pd.Period(origin, "M") + horizon) != row["target_month"]:
        raise ValueError("invalid LSTM prediction horizon")
    if row["split"] != split_for_month(origin) or row["split"] != split_for_month(row["target_month"]):
        raise ValueError("LSTM prediction crosses partition boundary")
    prices = _calendar(monthly, channels)
    prediction_window = _window(prices, channels, origin)
    _check_lags(row, prediction_window)

    _require(samples, KEY_COLUMNS + FEATURE_COLUMNS + ["eligible", "actual", "origin_price"], "samples")
    if samples.duplicated(KEY_COLUMNS).any():
        raise ValueError("duplicate LSTM training sample")
    eligibility = _bools(samples.eligible, "sample eligibility")
    _months(samples.origin_month, "sample origin_month")
    _months(samples.target_month, "sample target_month")
    train = samples[eligibility & (samples.series_id == row["series_id"])
                    & (samples.horizon_months == horizon) & (samples.target_month <= origin)
                    & (samples.origin_month < origin)].sort_values(["origin_month", "target_month"])
    if len(train) < 12:
        raise ValueError("LSTM requires at least 12 observable training samples")
    raw_windows, targets = [], []
    for item in train.to_dict("records"):
        if str(pd.Period(item["origin_month"], "M") + horizon) != item["target_month"]:
            raise ValueError("training target disagrees with horizon")
        if item["split"] != split_for_month(item["origin_month"]) or item["split"] != split_for_month(item["target_month"]):
            raise ValueError("LSTM training sample crosses partition boundary")
        window = _window(prices, channels, item["origin_month"])
        _check_lags(item, window)
        target = prices[row["series_id"]].reindex([item["target_month"]])
        if not target.complete_month.eq(True).all():
            raise ValueError("LSTM training target is incomplete")
        actual = float(item["actual"])
        _positive([actual], "LSTM training labels")
        if not np.isclose(actual, float(target.price_mean.iloc[0]), rtol=0, atol=TOLERANCE):
            raise ValueError("training label disagrees with monthly calendar")
        raw_windows.append(np.log(window))
        targets.append(math.log(actual / window[-1, 0]))
    raw_x = np.stack(raw_windows)
    raw_y = np.asarray(targets, dtype=float)
    center, scale = raw_x.mean(axis=(0, 1)), raw_x.std(axis=(0, 1))
    # Floating summation can give a tiny nonzero std for exactly constant inputs.
    scale = np.where(np.ptp(raw_x, axis=(0, 1)) == 0, 1.0, scale)
    target_center = float(raw_y.mean())
    target_scale = 1.0 if np.ptp(raw_y) == 0 else float(raw_y.std())
    return dict(train_x=((raw_x - center) / scale).astype(np.float32),
        predict_x=((np.log(prediction_window)[None, :, :] - center) / scale).astype(np.float32),
        train_y=((raw_y - target_center) / target_scale).astype(np.float32),
        origin_price=float(row["origin_price"]), center=center.tolist(), scale=scale.tolist(),
        target_center=target_center, target_scale=target_scale, train_n=len(train),
        train_start_month=str(train.target_month.min()), train_end_month=str(train.target_month.max()),
        train_target_end_month=str(train.target_month.max()), train_origin_end_month=str(train.origin_month.max()),
        train_origin_start_month=str(train.origin_month.min()),
        train_window_start_month=str(pd.Period(train.origin_month.min(), "M") - 11),
        origin_month=origin, target_month=row["target_month"], horizon_months=horizon,
        series_id=row["series_id"], peer_ids=peers, channel_series_ids=channels)


def _torch_setup(seed):
    import torch

    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(seed)
    return torch


def _model(input_size, hidden_size):
    import torch

    class MonthlyLSTM(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = torch.nn.LSTM(input_size, hidden_size, num_layers=1, batch_first=True)
            self.head = torch.nn.Linear(hidden_size, 1)
            torch.nn.init.zeros_(self.head.weight)
            torch.nn.init.zeros_(self.head.bias)

        def forward(self, values):
            sequence, _ = self.lstm(values)
            return self.head(sequence[:, -1, :]).squeeze(-1)

    return MonthlyLSTM().cpu()


def _params(params):
    provided = dict(params)
    if "learning_rate" in provided and "lr" in provided and provided["learning_rate"] != provided["lr"]:
        raise ValueError("conflicting LSTM learning rates")
    result = dict(hidden_size=provided.get("hidden_size", 8), seed=provided.get("seed", 20261110),
                  epochs=provided.get("epochs", 40), learning_rate=provided.get("learning_rate", provided.get("lr", 0.01)))
    if set(provided) - {"hidden_size", "seed", "epochs", "learning_rate", "lr"}:
        raise ValueError("unknown LSTM hyperparameter")
    for key in ("hidden_size", "seed", "epochs"):
        if not isinstance(result[key], (int, np.integer)) or isinstance(result[key], bool):
            raise ValueError(f"{key} must be an integer")
        result[key] = int(result[key])
    if result["epochs"] < 1 or result["hidden_size"] < 1 or result["seed"] < 0:
        raise ValueError("invalid LSTM integer hyperparameter")
    result["learning_rate"] = float(result["learning_rate"])
    _positive([result["learning_rate"]], "LSTM learning rate")
    return result


def _restore_price(standardized, target_center, target_scale, origin_price):
    try:
        prediction = float(origin_price) * math.exp(float(standardized) * target_scale + target_center)
    except OverflowError as exc:
        raise ValueError("nonfinite LSTM forecast") from exc
    _positive([prediction], "LSTM forecast")
    return prediction


def fit_predict(data, variant, params):
    """Train one deterministic full-batch CPU LSTM and retain a reloadable audit.

    Peer ablation uses the same three-channel architecture and preprocessing as
    multivariate fitting, zeroing both standardized peer channels before fitting.
    """
    if variant not in VARIANTS:
        raise ValueError(f"unknown monthly LSTM variant: {variant}")
    effective_params = _params(params)
    torch = _torch_setup(effective_params["seed"])
    train_x = np.asarray(data["train_x"], dtype=np.float32).copy()
    predict_x = np.asarray(data["predict_x"], dtype=np.float32).copy()
    train_y = np.asarray(data["train_y"], dtype=np.float32)
    if train_x.shape != (data["train_n"], 12, 3) or predict_x.shape != (1, 12, 3) or train_y.shape != (data["train_n"],):
        raise ValueError("invalid LSTM tensor shape")
    if data["train_n"] < 12 or not all(np.isfinite(values).all() for values in (train_x, predict_x, train_y)):
        raise ValueError("LSTM requires finite tensors and at least 12 training samples")
    if variant == "lstm_univariate":
        train_x, predict_x = train_x[:, :, :1].copy(), predict_x[:, :, :1].copy()
    elif variant == "lstm_peer_ablation":
        train_x[:, :, 1:] = 0
        predict_x[:, :, 1:] = 0
    input_size = train_x.shape[-1]
    estimator = _model(input_size, effective_params["hidden_size"])
    optimizer = torch.optim.Adam(estimator.parameters(), lr=effective_params["learning_rate"])
    features, labels = torch.from_numpy(train_x), torch.from_numpy(train_y)
    estimator.train()
    for _ in range(effective_params["epochs"]):
        optimizer.zero_grad(set_to_none=True)
        loss = torch.nn.functional.mse_loss(estimator(features), labels)
        if not torch.isfinite(loss):
            raise ValueError("nonfinite LSTM training loss")
        loss.backward()
        torch.nn.utils.clip_grad_norm_(estimator.parameters(), max_norm=1.0, error_if_nonfinite=True)
        optimizer.step()
    estimator.eval()
    with torch.no_grad():
        final_loss = float(torch.nn.functional.mse_loss(estimator(features), labels).item())
        standardized = float(estimator(torch.from_numpy(predict_x)).item())
    if not math.isfinite(final_loss):
        raise ValueError("nonfinite final LSTM training loss")
    prediction = _restore_price(standardized, data["target_center"], data["target_scale"], data["origin_price"])
    metadata = {key: value for key, value in data.items() if key not in ("train_x", "train_y", "predict_x")}
    diagnostic = dict(metadata, variant=variant, params=effective_params, input_size=input_size,
                      final_loss=final_loss, standardized_prediction=standardized,
                      deterministic=True, device="cpu", num_threads=1)
    checkpoint = dict(format_version=1, state_dict={key: value.detach().cpu().clone()
                      for key, value in estimator.state_dict().items()}, variant=variant,
                      params=effective_params, preprocess=metadata, input_size=input_size,
                      predict_x=predict_x.tolist(), origin_price=float(data["origin_price"]),
                      expected_prediction=prediction)
    return dict(prediction=prediction, diagnostic=diagnostic, checkpoint=checkpoint)


def predict_checkpoint(checkpoint):
    """Reload saved weights and the effective prediction window without fitting."""
    if checkpoint.get("format_version") != 1 or checkpoint.get("variant") not in VARIANTS:
        raise ValueError("unsupported monthly LSTM checkpoint")
    params = _params(checkpoint["params"])
    torch = _torch_setup(params["seed"])
    input_size = 1 if checkpoint["variant"] == "lstm_univariate" else 3
    if checkpoint["input_size"] != input_size:
        raise ValueError("checkpoint input_size disagrees with variant")
    values = np.asarray(checkpoint["predict_x"], dtype=np.float32)
    if values.shape != (1, 12, input_size) or not np.isfinite(values).all():
        raise ValueError("invalid checkpoint prediction window")
    if checkpoint["variant"] == "lstm_peer_ablation" and np.any(values[:, :, 1:] != 0):
        raise ValueError("checkpoint ablation peer channels must be zero")
    estimator = _model(input_size, params["hidden_size"])
    estimator.load_state_dict(checkpoint["state_dict"], strict=True)
    estimator.eval()
    with torch.no_grad():
        standardized = float(estimator(torch.from_numpy(values)).item())
    preprocess = checkpoint["preprocess"]
    return _restore_price(standardized, preprocess["target_center"], preprocess["target_scale"],
                          checkpoint["origin_price"])
