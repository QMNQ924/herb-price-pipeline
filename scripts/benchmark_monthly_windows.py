"""Time audited monthly sample and rolling LSTM input preparation, excluding fitting.

Run once per source checkout in separate Python processes with the same frozen
comparison directory. Compare both output hashes before comparing durations.
"""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def fingerprint(batch):
    digest = hashlib.sha256()
    for key in sorted(batch):
        row = batch[key].copy()
        for name in ("train_x", "train_y", "predict_x"):
            tensor = row.pop(name)
            digest.update(str((tensor.shape, tensor.dtype)).encode())
            digest.update(tensor.tobytes())
        digest.update(json.dumps([key, row], sort_keys=True, allow_nan=False).encode())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT, help="checkout containing src/ and scripts/")
    parser.add_argument("--comparison-dir", type=Path, default=ROOT / "data/monthly_comparison/20261110-final")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    root = args.source.resolve()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    if not (root / "scripts/run_monthly_lstm.py").is_file():
        parser.error("--source must contain the monthly LSTM runner")
    sys.path[:0] = [str(root / "src"), str(root / "scripts")]
    from herb_price_pipeline.training import monthly_lstm as ml
    from herb_price_pipeline.training.monthly_models import KEY_COLUMNS, prepare_samples
    from run_monthly_lstm import load_inputs, validate_common, verify_loaded_source, verify_source

    verify_loaded_source(root)
    folder = args.comparison_dir.resolve()
    hashes = verify_source(folder)
    monthly, pairs, selected, _ = load_inputs(folder / "inputs")
    common = pd.read_csv(folder / "common_samples.csv", keep_default_na=False)
    peers = ml.select_peers(monthly, selected)
    batched = hasattr(ml, "prepare_lstm_batch")
    times = []
    reference = None
    for _ in range(args.repeat):
        start = perf_counter()
        samples = prepare_samples(monthly, pairs, selected)
        validate_common(samples, common)
        ready = perf_counter()
        if batched:
            ids = peers[peers.selected].sort_values("rank").groupby("target_series_id").peer_series_id.agg(list)
            batch = ml.prepare_lstm_batch(monthly, samples, common, ids)
        else:
            # The original runner selected peers and prepared every origin separately.
            batch = {}
            for row in common.to_dict("records"):
                related = peers[(peers.target_series_id == row["series_id"]) & peers.selected].sort_values("rank")
                batch[tuple(row[k] for k in KEY_COLUMNS)] = ml.prepare_lstm_data(
                    monthly, samples, row, related.peer_series_id.tolist())
        stop = perf_counter()
        times.append(dict(total_s=stop - start, lstm_inputs_s=stop - ready))
        actual = dict(tensors_and_metadata_sha256=fingerprint(batch),
                      samples_sha256=hashlib.sha256(samples.to_csv(index=False).encode()).hexdigest())
        if len(batch) != len(common) or (reference is not None and actual != reference):
            raise ValueError("incomplete or inconsistent rolling inputs")
        reference = actual
    verify_loaded_source(root)
    if hashes != verify_source(folder):
        raise ValueError("comparison inputs changed")
    print(json.dumps(dict(source=str(root), comparison_manifest_sha256=hashes["manifest.json"],
                          batched=batched, cases=len(batch), training_windows=sum(d["train_n"] for d in batch.values()),
                          **reference, median={k: median(t[k] for t in times) for k in times[0]},
                          runs=times), indent=2))


if __name__ == "__main__":
    main()
