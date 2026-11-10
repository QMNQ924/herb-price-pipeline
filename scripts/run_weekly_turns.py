"""Compare two-stage tree and LSTM models for weekly price changes."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import average_precision_score
from threadpoolctl import threadpool_limits

from herb_price_pipeline.training.dataset import load_dataset, sha256
from herb_price_pipeline.training.lstm_features import identity_features
from herb_price_pipeline.training.metrics import score
from herb_price_pipeline.training.runner import new_run_id, write_json
from run_weekly_lstm import BATCH, HIDDEN, SEED, TARGET, WEATHER, WEEK, WINDOW, scale_features, window_indices


DIRECTIONS = {0: "down", 2: "up"}
THRESHOLDS = np.r_[np.arange(0.02, 0.51, 0.02), 0.60, 0.75, 1.01]
TREE = dict(max_iter=100, max_leaf_nodes=15, min_samples_leaf=20, learning_rate=0.05,
            early_stopping=False, random_state=SEED)
EPOCHS = 12


def alerts(probability, thresholds):
    scores = np.where(probability[:, [0, 2]] >= thresholds, probability[:, [0, 2]], -1)
    return np.where(scores.max(axis=1) >= 0, scores.argmax(axis=1) * 2, 1)


def select_thresholds(probability, actual):
    def rank(pair):
        decision = alerts(probability, pair)
        true_positives = np.bincount(actual[actual == decision], minlength=3)[[0, 2]]
        denominator = (np.bincount(actual, minlength=3) + np.bincount(decision, minlength=3))[[0, 2]]
        f1 = np.divide(2 * true_positives, denominator, out=np.zeros(2), where=denominator > 0)
        return float(f1.mean()), -int((decision != 1).sum())

    return max(((float(down), float(up)) for down in THRESHOLDS for up in THRESHOLDS), key=rank)


def point_price(current, direction, log_size):
    movement = np.where(direction == 0, -log_size[:, 0], np.where(direction == 2, log_size[:, 1], 0))
    return current * np.exp(movement)


def direction_report(actual, predicted, probability):
    result = {}
    for label, name in DIRECTIONS.items():
        hits = int(((actual == label) & (predicted == label)).sum())
        issued = int((predicted == label).sum())
        events = int((actual == label).sum())
        result[name] = dict(actual=events, alerts=issued, correct=hits,
                            precision=hits / issued if issued else None, recall=hits / events,
                            average_precision=float(average_precision_score(actual == label, probability[:, label])))
    return result


def fit_tree(x, train, labels, magnitude):
    changed = train & (labels != 1)
    classifier = HistGradientBoostingClassifier(**TREE)
    regressor = HistGradientBoostingRegressor(loss="absolute_error", **TREE)
    classifier.fit(x[train], labels[train])
    np.testing.assert_array_equal(classifier.classes_, [0, 1, 2])
    regressor.fit(np.column_stack((x[changed], labels[changed] == 2)), magnitude[changed])
    probability = classifier.predict_proba(x)
    sizes = np.column_stack([regressor.predict(np.column_stack((x, np.full(len(x), direction == 2))))
                             for direction in DIRECTIONS])
    return probability, np.maximum(0.0, sizes), (classifier, regressor)


def fit_lstm(torch, x, train, validation, labels, magnitude):
    from torch import nn
    from torch.nn import functional as F

    class Network(nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = nn.LSTM(x.shape[-1], HIDDEN, batch_first=True)
            self.direction = nn.Linear(HIDDEN, 3)
            self.magnitude = nn.Linear(HIDDEN, 2)

        def forward(self, values):
            _, (hidden, _) = self.lstm(values)
            return self.direction(hidden[-1]), F.softplus(self.magnitude(hidden[-1]))

    torch.manual_seed(SEED)
    generator = torch.Generator().manual_seed(SEED)
    model = Network()
    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
    x = torch.from_numpy(x)
    y = torch.as_tensor(labels, dtype=torch.long)
    scale = float(np.median(magnitude[train & (labels != 1)]))
    sizes = torch.as_tensor(magnitude / scale, dtype=torch.float32)
    train_rows = torch.from_numpy(np.flatnonzero(train))

    def infer(values):
        model.eval()
        with torch.inference_mode():
            chunks = [model(batch) for batch in values.split(BATCH)]
            return (torch.cat([a.softmax(dim=-1) for a, _ in chunks]).numpy(),
                    torch.cat([b for _, b in chunks]).numpy() * scale)

    history = []
    best = -1
    for epoch in range(1, EPOCHS + 1):
        model.train()
        for batch in train_rows[torch.randperm(len(train_rows), generator=generator)].split(BATCH):
            optimizer.zero_grad(set_to_none=True)
            logits, conditional = model(x[batch])
            outcomes = y[batch]
            chosen_size = conditional.gather(1, (outcomes == 2).long().unsqueeze(1)).squeeze(1)
            changed = outcomes != 1
            size_loss = ((chosen_size - sizes[batch]).abs() * changed).sum() / changed.sum().clamp_min(1)
            objective = F.cross_entropy(logits, outcomes) + 0.25 * size_loss
            objective.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1, error_if_nonfinite=True)
            optimizer.step()
        probability, _ = infer(x[validation])
        ap = float(np.mean([average_precision_score(labels[validation] == k, probability[:, k]) for k in DIRECTIONS]))
        history.append({"epoch": epoch, "validation_direction_macro_ap": ap})
        print(f"lstm epoch {epoch}: validation macro AP {ap:.6f}", flush=True)
        if ap > best:
            best = ap
            best_epoch = epoch
            checkpoint = {key: value.detach().clone() for key, value in model.state_dict().items()}
    model.load_state_dict(checkpoint)
    probability, sizes = infer(x)
    return probability, sizes, checkpoint, dict(best_epoch=best_epoch, history=history, size_scale=scale)


def run(features, output):
    import pickle
    import torch

    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)
    data = load_dataset(features)
    order, windows = window_indices(data.frame, WINDOW)
    frame = data.frame.iloc[order].reset_index(drop=True)
    rows = frame.iloc[windows[:, -1]].reset_index(drop=True)
    train = rows.split.eq("train").to_numpy()
    validation = rows.split.eq("validation").to_numpy()
    current, actual = rows.price_close.to_numpy(), rows[TARGET].to_numpy()
    labels = np.sign(actual - current).astype(int) + 1
    assert set(labels[train]) == set(labels[validation]) == {0, 1, 2}
    size = np.abs(np.log(actual / current))
    median = np.array([np.median(size[train & (labels == k)]) for k in DIRECTIONS])
    price = frame.price_close.to_numpy()[windows]
    price_x, price_stats = scale_features(np.stack([np.log(price), np.log(price / current[:, None])], axis=-1), train)
    weather_x, weather_stats = scale_features(frame[WEATHER].to_numpy()[windows], train, missing_flags=True)
    phase = (frame.week_end.dt.isocalendar().week.to_numpy(dtype=float)[windows] - 1) * (2 * np.pi / 52.1775)
    dynamic = np.concatenate((price_x, weather_x, np.stack((np.sin(phase), np.cos(phase)), axis=-1).astype(np.float32)), axis=-1)
    identity, categories = identity_features(frame, np.unique(windows[train]))
    identity = identity[windows[:, -1]]
    tabular = np.column_stack((dynamic.reshape(len(rows), -1), identity))
    sequential = np.concatenate((dynamic, np.broadcast_to(identity[:, None, :], (len(rows), WINDOW, identity.shape[1]))), axis=-1)
    changes = np.sign(np.diff(price, axis=1)).astype(int)
    last = np.max(np.where(changes != 0, np.arange(changes.shape[1]), -1), axis=1)
    last_direction = np.where(last >= 0, changes[np.arange(len(last)), last], 0) + 1
    median_sizes = np.broadcast_to(median, (len(rows), 2))
    models = {"persistence": (np.eye(3)[np.ones(len(rows), dtype=int)], median_sizes, np.ones(len(rows), dtype=int)),
              "last_move": (np.eye(3)[last_direction], median_sizes, last_direction)}

    print(f"window counts: {rows.split.value_counts().to_dict()}", flush=True)
    print("Fitting tree classifier and conditional magnitude model", flush=True)
    with threadpool_limits(limits=4):
        p_tree, s_tree, tree = fit_tree(tabular, train, labels, size)
    p_lstm, s_lstm, lstm, history = fit_lstm(torch, sequential, train, validation, labels, size)
    thresholds = {}
    for name, p, s in (("two_stage_tree", p_tree, s_tree), ("two_stage_lstm", p_lstm, s_lstm)):
        thresholds[name] = select_thresholds(p[validation], labels[validation])
        models[name] = (p, s, alerts(p, thresholds[name]))

    metrics, outputs = {}, []
    for name, (probability, magnitude, decision) in models.items():
        assert np.isfinite(probability).all() and np.isfinite(magnitude).all() and (magnitude >= 0).all()
        np.testing.assert_allclose(probability.sum(axis=1), 1, rtol=1e-6)
        forecast = point_price(current, decision, magnitude)
        with_median = point_price(current, decision, median_sizes)
        metrics[name] = {}
        for split in ("validation", "test"):
            mask = rows.split.eq(split).to_numpy()
            metrics[name][split] = dict(
                direction=direction_report(labels[mask], decision[mask], probability[mask]),
                price=score(actual[mask], forecast[mask], current[mask]),
                price_same_alerts_training_median=score(actual[mask], with_median[mask], current[mask]))
            subset = rows.loc[mask, ["series_id", "herb", "market", "week_end", "split", "price_close"]]
            outputs.append(subset.assign(target_date=subset.week_end.to_numpy(dtype="datetime64[D]") + WEEK,
                model=name, actual=actual[mask], predicted=forecast[mask], actual_direction=labels[mask],
                predicted_direction=decision[mask], prob_down=probability[mask, 0], prob_flat=probability[mask, 1],
                prob_up=probability[mask, 2], size_down_log=magnitude[mask, 0], size_up_log=magnitude[mask, 1],
                predicted_same_alerts_training_median=with_median[mask]))

    output.mkdir(parents=True, exist_ok=True)
    destination = output / new_run_id()
    with TemporaryDirectory(prefix=".turns-", dir=output) as staging:
        artifact = Path(staging) / "result"
        artifact.mkdir()
        write_json(artifact / "metrics.json", metrics)
        pd.concat(outputs, ignore_index=True).to_csv(artifact / "predictions.csv", index=False,
                                                    encoding="utf-8-sig", date_format="%Y-%m-%d")
        (artifact / "tree.pkl").write_bytes(pickle.dumps(tree, protocol=pickle.HIGHEST_PROTOCOL))
        torch.save(lstm, artifact / "lstm.pt")
        write_json(artifact / "manifest.json", dict(run_id=destination.name, feature_path=str(data.path),
            feature_sha256=data.csv_sha256, feature_manifest_sha256=data.manifest_sha256,
            script_sha256=sha256(Path(__file__).read_bytes()), seed=SEED, window_weeks=WINDOW,
            class_order=["down", "flat", "up"], threshold_candidates=THRESHOLDS.tolist(), thresholds=thresholds,
            threshold_selection="2025 validation macro F1 across up/down", tree_parameters=TREE,
            lstm={**history, "hidden": HIDDEN, "epochs": EPOCHS, "torch_version": str(torch.__version__)},
            training_direction_median_log_size=median.tolist(), weather_fields=WEATHER,
            scaling=dict(price=price_stats, weather=weather_stats), identity_categories=categories,
            shapes=dict(tabular=tabular.shape, sequential=sequential.shape),
            counts={name: int(count) for name, count in rows.split.value_counts().items()},
            artifacts={file.name: sha256(file.read_bytes()) for file in sorted(artifact.iterdir())}))
        artifact.rename(destination)
    print(destination.resolve(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, default=Path("data/models"))
    options = parser.parse_args()
    run(options.features, options.output_root)
