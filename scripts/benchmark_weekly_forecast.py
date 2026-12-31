"""Time local weekly export, checking every bundle against a published reference.

Run once per source tree. Both versions use the same local data, frozen checkpoint
and issuance time. Optionally rebuild inputs in a temporary directory. Never publish.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def feature_batch(digest: str) -> Path:
    for path in sorted((ROOT / "data/features").glob("*/manifest.json"), reverse=True):
        info = json.loads(path.read_bytes())
        if info.get("output_sha256") == digest:
            return path.with_name(info["output_path"])
    raise ValueError("no feature batch matches reference provenance")


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, allow_nan=False).encode()


def rebuild(builder, features, output, sample):
    source = json.loads(features.with_name("manifest.json").read_bytes())
    configs = {}
    for item in source["inputs"]:
        path = (ROOT / item["path"]).resolve()
        if item["path_base"] != "project_root" or not path.is_relative_to(ROOT):
            raise ValueError("input outside the benchmark project")
        configs[item["role"]] = path
    # Both code snapshots must record paths relative to the same input tree.
    with patch.object(builder, "PROJECT_ROOT", ROOT):
        start = perf_counter()
        batch = builder.build_weekly_feature_batch(
            data_root=ROOT / "data", weather_run_id=source["weather_run_id"],
            price_run_ids=tuple(source["price_run_ids"]), areas_path=configs["production_areas"],
            production_stats_path=configs["production_statistics"],
            policy_events_path=configs["policy_events"], supply_signals_path=configs["supply_signals"],
            output_root=Path(output), purpose="inference",
        )
        sample["features_ms"] = (perf_counter() - start) * 1000
    if (batch.csv_path.read_bytes() != features.read_bytes()
            or batch.quality_path.read_bytes() != features.with_name("quality.json").read_bytes()
            or any(batch.manifest[k] != source[k] for k in ("inputs", "raw_artifacts", "output_sha256"))):
        raise ValueError("rebuilt inputs differ from the forecast batch")
    return batch.csv_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT, help="repository root containing src/")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--reference", type=Path, default=ROOT / "data/forecasts/current.json")
    parser.add_argument("--rebuild-features", action="store_true",
                        help="Include the raw evidence and feature build in a separate timing")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    source = args.source.resolve() / "src"
    if not (source / "herb_price_pipeline/training/forecast_export.py").is_file():
        parser.error("--source must contain the weekly forecast exporter in src/")

    sys.path.insert(0, str(source))
    import torch
    from herb_price_pipeline.api.prediction_bundle import PredictionBundle
    from herb_price_pipeline.features import builder
    from herb_price_pipeline.training import dataset, forecast_export

    raw = args.reference.read_bytes()
    PredictionBundle.model_validate_json(raw)
    reference = json.loads(raw)
    expected = canonical(reference)
    features = feature_batch(reference["provenance"]["feature_sha256"])
    model_dir = ROOT / "data/models" / reference["model_version"]
    issued = datetime.fromisoformat(reference["generated_at"])
    samples = []

    def timed(func, key):
        def measure(*args, **kwargs):
            start = perf_counter()
            result = func(*args, **kwargs)
            sample[key] += (perf_counter() - start) * 1000
            return result
        return measure

    with TemporaryDirectory() as output, patch.object(dataset, "assert_no_future_information",
                      timed(dataset.assert_no_future_information, "audit_ms")), \
            patch.object(forecast_export, "_infer", timed(forecast_export._infer, "inference_ms")):
        for _ in range(args.repeat):
            sample = {"audit_ms": 0.0, "inference_ms": 0.0}
            batch_path = rebuild(builder, features, output, sample) if args.rebuild_features else features
            start = perf_counter()
            result, skipped = forecast_export.build_bundle(
                model_dir, project_root=ROOT, features=batch_path, model_name=reference["model_name"],
                generated_at=issued,
            )
            sample["export_ms"] = (perf_counter() - start) * 1000
            if args.rebuild_features:
                sample["features_and_export_ms"] = sample["features_ms"] + sample["export_ms"]
            if skipped or canonical(result) != expected:
                raise ValueError(f"weekly forecast differs from published reference, skipped={skipped}")
            samples.append(sample)

    print(json.dumps({
        "source": str(source), "torch": torch.__version__, "features": str(features),
        "provenance": reference["provenance"], "generated_at": reference["generated_at"],
        "series": len(reference["series"]), "verified_runs": len(samples),
        "canonical_sha256": sha256(expected).hexdigest(), "samples": samples,
        "median": {key: median(row[key] for row in samples) for key in samples[0]},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
