"""Compare two shared LSTMs and persistence on audited weekly price windows."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from herb_price_pipeline.training.dataset import load_dataset, sha256
from herb_price_pipeline.training.metrics import evaluate, score
from herb_price_pipeline.training.runner import new_run_id, write_json


TARGET = "target_price_1w"
WINDOW = 12
WEATHER = ["temperature_mean_c", "temperature_max_c", "temperature_min_c",
           "precipitation_mm", "relative_humidity_pct", "wind_speed_m_s",
           "solar_radiation_kwh_m2_day"]
SEED = 42
HIDDEN = 24
BATCH = 512
EPOCHS = 18
PATIENCE = 4
LR = 0.001
WEEK = np.timedelta64(7, "D")


def window_indices(frame, length):
    order = np.lexsort((frame.week_end.to_numpy(), frame.series_id.to_numpy()))
    rows = frame.iloc[order].reset_index(drop=True)
    dates = rows.week_end.to_numpy(dtype="datetime64[D]")
    consecutive = np.diff(dates, prepend=np.datetime64("NaT", "D")) == WEEK
    continues = rows.series_id.eq(rows.series_id.shift()) & consecutive
    span = rows.groupby((~continues).cumsum(), sort=False).cumcount() + 1
    ends = np.flatnonzero(span.ge(length) & rows[TARGET].notna())
    return order, ends[:, None] - np.arange(length - 1, -1, -1)


def scale_features(values, train, missing_flags=False):
    observed = values[train].reshape(-1, values.shape[-1])
    if not np.isfinite(observed).any(axis=0).all():
        raise ValueError("each input feature needs training observations")
    center = np.nanmean(observed, axis=0)
    scale = np.nanstd(observed, axis=0)
    scale[scale == 0] = 1
    scaled = (values - center) / scale
    if missing_flags:
        missing = np.isnan(values)
        scaled[missing] = 0
        scaled = np.concatenate((scaled, missing), axis=-1)
    if not np.isfinite(scaled).all():
        raise ValueError("non-finite model input")
    return scaled.astype(np.float32), {"center": center.tolist(), "scale": scale.tolist()}


def make_model(torch, channels):
    class PriceLSTM(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = torch.nn.LSTM(channels, HIDDEN, batch_first=True)
            self.output = torch.nn.Linear(HIDDEN, 1)
            torch.nn.init.zeros_(self.output.weight)
            torch.nn.init.zeros_(self.output.bias)

        def forward(self, features):
            _, (hidden, _) = self.lstm(features)
            return self.output(hidden[-1]).squeeze(-1)

    return PriceLSTM()


def predict(torch, model, x, current):
    model.eval()
    with torch.inference_mode():
        log_return = torch.cat([model(batch) for batch in x.split(BATCH)]).cpu().numpy().astype(float)
    return current * np.exp(log_return)


def fit(torch, x, rows, name):
    torch.manual_seed(SEED)
    generator = torch.Generator().manual_seed(SEED)
    model = make_model(torch, x.shape[-1]).to(x.device)
    optimizer = torch.optim.Adam(model.parameters(), lr=LR)
    loss = torch.nn.SmoothL1Loss(beta=0.01)
    train = np.flatnonzero(rows.split.eq("train"))
    validation = np.flatnonzero(rows.split.eq("validation"))
    price = rows.price_close.to_numpy()
    actual = rows[TARGET].to_numpy()
    labels = torch.as_tensor(np.log(actual[train] / price[train]), dtype=torch.float32, device=x.device)
    log = []
    best_mae = float("inf")
    best_epoch = 0
    best_state = None
    for epoch in range(1, EPOCHS + 1):
        model.train()
        order = torch.randperm(len(train), generator=generator)
        for batch in order.split(BATCH):
            optimizer.zero_grad(set_to_none=True)
            objective = loss(model(x[train[batch.numpy()]]), labels[batch.to(x.device)])
            objective.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0, error_if_nonfinite=True)
            optimizer.step()
        val_pred = predict(torch, model, x[validation], price[validation])
        metrics = score(actual[validation], val_pred, price[validation])
        log.append({"epoch": epoch, "validation_mae": metrics["mae"],
                    "validation_changed_mae": metrics["changed_mae"]})
        print(f"{name} epoch {epoch}: validation MAE {metrics['mae']:.6f}", flush=True)
        if metrics["mae"] < best_mae:
            best_mae, best_epoch = metrics["mae"], epoch
            best_state = {key: tensor.detach().cpu().clone() for key, tensor in model.state_dict().items()}
        if epoch - best_epoch >= PATIENCE:
            break
    model.load_state_dict(best_state)
    return model, best_state, best_epoch, log


def run(features, output_root, harvest_path=None):
    import torch

    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)
    device = torch.device("cpu")
    data = load_dataset(features)
    order, windows = window_indices(data.frame, WINDOW)
    frame = data.frame.iloc[order].reset_index(drop=True)
    rows = frame.iloc[windows[:, -1]].reset_index(drop=True).copy()
    if set(rows.split) != {"train", "validation", "test"}:
        raise ValueError("all chronological splits need labeled windows")
    price = frame.price_close.to_numpy()[windows]
    current = rows.price_close.to_numpy()
    actual = rows[TARGET].to_numpy()
    train_mask = rows.split.eq("train").to_numpy()
    price_input, price_stats = scale_features(
        np.stack((np.log(price), np.log(price / current[:, None])), axis=-1), train_mask)
    weather = frame[WEATHER].to_numpy()[windows]
    weather_input, weather_stats = scale_features(weather, train_mask, missing_flags=True)
    rows["weather_window_complete"] = np.isfinite(weather).all(axis=(1, 2))
    variants = {"lstm_price": price_input,
                "lstm_price_weather": np.concatenate((price_input, weather_input), axis=-1)}
    extended = {}
    extra_inputs = None
    if harvest_path is not None:
        from herb_price_pipeline.training import lstm_features

        blocks, extended = lstm_features.extended_blocks(frame, data, harvest_path)
        extended["code_sha256"] = sha256(Path(lstm_features.__file__).read_bytes())
        extended["blocks"] = {}
        identity, categories = lstm_features.identity_features(frame, np.unique(windows[train_mask]))
        extended["identity_categories"] = categories
        extra_inputs = pd.concat([frame[["series_id", "week_end", "herb", "origin", "market", "specification"]],
                                  *blocks.values()], axis=1)
        inputs = {}
        for key, block in blocks.items():
            windows_values = block.to_numpy(dtype=float)[windows]
            keep = np.isfinite(windows_values[train_mask]).any(axis=(0, 1))
            coverage = {split: dict(zip(block.columns, np.isfinite(windows_values[rows.split.eq(split)])
                                       .any(axis=1).sum(axis=0).tolist()))
                        for split in ("train", "validation", "test")}
            scaled, stats = scale_features(windows_values[:, :, keep], train_mask, missing_flags=True)
            inputs[key] = scaled
            extended["blocks"][key] = {"included": block.columns[keep].tolist(),
                                        "dropped_no_training_values": block.columns[~keep].tolist(),
                                        "scaling": stats, "windows_with_at_least_one_value": coverage}
        variants["lstm_price_context"] = np.concatenate((price_input, inputs["price_calendar"], identity[windows]), axis=-1)
        variants["lstm_weather_harvest"] = np.concatenate((variants["lstm_price_context"], weather_input,
                                                           inputs["weather_derived"], inputs["harvest"]), axis=-1)
        variants["lstm_all_available"] = np.concatenate((variants["lstm_weather_harvest"], inputs["capacity_policy"]), axis=-1)
    print(f"window counts: {rows.split.value_counts().to_dict()}", flush=True)

    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / new_run_id()
    with TemporaryDirectory(prefix=".lstm-", dir=output_root) as staging:
        artifact = Path(staging) / "result"
        artifact.mkdir()
        fitted = {}
        models = {}
        for name, values in variants.items():
            tensor = torch.from_numpy(values).to(device)
            model, state, best_epoch, log = fit(torch, tensor, rows, name)
            path = artifact / f"{name}.pt"
            torch.save(state, path)
            restored = make_model(torch, values.shape[-1]).to(device)
            restored.load_state_dict(torch.load(path, map_location=device, weights_only=True))
            fitted[name] = (model, restored, tensor)
            models[name] = {"input_channels": values.shape[-1], "best_epoch": best_epoch, "history": log}

        metrics, predictions = {}, []
        for split in ("validation", "test"):
            mask = rows.split.eq(split).to_numpy()
            groups = {"naive": current[mask]}
            for name, (model, restored, tensor) in fitted.items():
                predicted = predict(torch, restored, tensor[mask], current[mask])
                np.testing.assert_array_equal(predicted, predict(torch, model, tensor[mask], current[mask]))
                groups[name] = predicted
            cohort = rows.loc[mask]
            covered = cohort.weather_window_complete.to_numpy()
            for name, predicted in groups.items():
                result = evaluate(cohort, predicted, TARGET)
                result["weather_complete"] = score(actual[mask][covered], predicted[covered], current[mask][covered])
                result["weather_incomplete"] = score(actual[mask][~covered], predicted[~covered], current[mask][~covered])
                metrics.setdefault(name, {})[split] = result
                predictions.append(cohort[["series_id", "herb", "market", "origin", "specification", "week_end",
                                           "split", "price_close", "weather_window_complete"]].assign(
                    target_date=cohort.week_end.to_numpy(dtype="datetime64[D]") + WEEK, actual=actual[mask],
                    predicted=predicted, model=name))
        pd.concat(predictions, ignore_index=True).to_csv(
            artifact / "predictions.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        if extra_inputs is not None:
            extra_inputs.to_csv(artifact / "extra_weekly_inputs.csv", index=False,
                                encoding="utf-8-sig", date_format="%Y-%m-%d")
        write_json(artifact / "metrics.json", metrics)
        write_json(artifact / "manifest.json", {
            "run_id": destination.name, "feature_run_id": data.manifest["run_id"],
            "feature_path": str(data.path), "feature_sha256": data.csv_sha256,
            "feature_manifest_sha256": data.manifest_sha256, "script_sha256": sha256(Path(__file__).read_bytes()),
            "torch_version": str(torch.__version__), "numpy_version": np.__version__,
            "pandas_version": pd.__version__, "device": str(device), "window_weeks": WINDOW,
            "target": TARGET, "model_target": "log(next_price / current_price)",
            "training": {"seed": SEED, "batch": BATCH, "hidden": HIDDEN, "max_epochs": EPOCHS,
                         "patience": PATIENCE, "learning_rate": LR, "loss": "SmoothL1(beta=0.01)",
                         "checkpoint_metric": "validation price MAE"},
            "counts": {key: int(value) for key, value in rows.split.value_counts().items()},
            "scaling": {"price_features": ["log(price)", "log(price/current_price)"], "price": price_stats,
                        "weather_features": WEATHER, "weather": weather_stats,
                        "weather_missing": "fill standardized values with zero and append per-feature masks"},
            "models": models, "extended": extended,
            "artifacts": {file.name: sha256(file.read_bytes()) for file in sorted(artifact.iterdir())},
        })
        artifact.rename(destination)
    print(destination.resolve(), flush=True)
    print(json.dumps({model: {split: value["overall"] for split, value in groups.items()}
                      for model, groups in metrics.items()}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, default=Path("data/models"))
    parser.add_argument("--harvest-config", type=Path, help="enable the expanded feature experiment")
    options = parser.parse_args()
    run(options.features, options.output_root, options.harvest_config)
