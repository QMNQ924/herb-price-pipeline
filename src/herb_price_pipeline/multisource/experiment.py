"""Isolated, validation-only comparison of related-source weekly features."""
from __future__ import annotations

import argparse
import json
import pickle
import platform
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.storage import _validate_run_id
from herb_price_pipeline.training.dataset import feature_columns, load_dataset, sha256
from herb_price_pipeline.training.metrics import evaluate
from herb_price_pipeline.training.models import TREE_PARAMETERS, fit_tree, predict_tree, require_sklearn
from herb_price_pipeline.training.runner import TrainingResult, new_run_id, write_json
from .features import AVAILABILITY_MODES, SOURCES, enrich_features

TARGET = "target_price_1w"
SEED = 42


def _report(metrics: dict, audit: dict) -> str:
    lines = ["# 多来源辅助特征验证对照", "", "训练截至 2024 年；2025 年验证；2026 年不参与拟合或指标计算。",
             "三个模型使用相同训练及验证样本，目标仍为原序列下一周价格，HGB 参数沿用原实验。", "",
             f"可用性模式：`{audit['availability_mode']}`。周末截止为上海当地周日当天日末。",
             "来源为本次采集的历史快照；未核验历史修订过程，采集时间不等于历史发布时间。",
             "未知发布时间在 strict 模式排除；显式回溯模式假设报价次日上海时间 00:00 可用，该假设不写入真实 known_from。",
             "月频全部排除，报价与历史变化锚点最大年龄各为 7 天。不同来源品规仅作为相关报价，单位未知时不作绝对价差。", "",
             "来源覆盖样本指当前至少一家来源有时点可用且未过期的报价；变价样本指真实下一周价格与当前价格不同。", "",
             "| 模型 | 验证子集 | 样本 | MAE | RMSE | sMAPE (%) | 较最近值 MAE 提升 (%) |",
             "|---|---|---:|---:|---:|---:|---:|"]
    labels = dict(validation="全部验证", source_covered="来源覆盖验证", changed="变价验证")
    for name, subsets in metrics.items():
        for subset, report in subsets.items():
            values = report["overall"]
            display = lambda key: "—" if values[key] is None else f"{values[key]:.6f}"
            lines.append(f"| {name} | {labels[subset]} | {values['n']} | {display('mae')} | {display('rmse')} | {display('smape_pct')} | {display('mae_improvement_pct')} |")
    lines += ["", "本轮仅用于验证对照；模型没有并入 2025 年，也没有发布到网站。",
              "验证结果不能证明真实历史发布时点可获得性，也不能替代独立测试结论。", ""]
    return "\n".join(lines)


def run_experiment(features_path: Path, collection_dir: Path, output_root: Path,
                   availability_mode: str = "strict") -> TrainingResult:
    """Validate inputs before creating a fresh, non-overwriting run directory."""
    if availability_mode not in AVAILABILITY_MODES:
        raise ValueError(f"unsupported availability_mode: {availability_mode}")
    data = load_dataset(features_path)
    collection_dir, root = Path(collection_dir).resolve(), Path(output_root).resolve()
    if any(root.is_relative_to(path) for path in (data.path.parent, collection_dir)):
        raise ValueError("output_root must be outside the feature and collection input directories")
    from .storage import load_verified_batch
    collection_manifest_path = collection_dir / "manifest.json"
    collection_manifest_bytes = collection_manifest_path.read_bytes()
    quotes, collection_manifest = load_verified_batch(collection_dir)
    if collection_manifest.get("status") != "complete":
        raise ValueError("experiment requires a complete collection batch")
    if collection_manifest_path.read_bytes() != collection_manifest_bytes:
        raise ValueError("collection manifest changed during verification")
    # Test rows are excluded before enrichment, selection, fitting or scoring.
    development = data.frame.loc[data.frame.split.isin(["train", "validation"])].copy()
    frame, added_columns, audit = enrich_features(development, quotes, availability_mode)
    usable = frame.loc[frame[TARGET].notna()]
    training = usable.loc[usable.split.eq("train")]
    validation = usable.loc[usable.split.eq("validation")].copy()
    if training.empty or validation.empty:
        raise ValueError("train and validation must contain labeled samples")
    if training.week_end.dt.year.gt(2024).any() or validation.week_end.dt.year.ne(2025).any():
        raise ValueError("experiment requires training through 2024 and validation in 2025")
    original = feature_columns(data, "all")
    requested = dict(hgb_original=original, hgb_multisource=[*original, *added_columns])
    sklearn = require_sklearn()
    code_digest = source_tree_sha256()
    run_id = new_run_id()
    _validate_run_id(run_id)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / run_id
    if destination.exists():
        raise FileExistsError(f"experiment run already exists: {destination}")
    reservation = root / f".{run_id}.reserve"
    reservation.mkdir()
    temporary = None
    try:
        if destination.exists():
            raise FileExistsError(f"experiment run already exists: {destination}")
        temporary = Path(tempfile.mkdtemp(prefix=f".{run_id}.", dir=root))
        estimators = {name: fit_tree(training, columns, TARGET, SEED) for name, columns in requested.items()}
        predictions = {"naive": validation.price_close.to_numpy(dtype=float),
                       **{name: predict_tree(model, validation) for name, model in estimators.items()}}
        covered = validation[[f"ms_{source}_missing" for source in SOURCES]].eq(0).any(axis=1)
        masks = dict(validation=pd.Series(True, index=validation.index), source_covered=covered,
                     changed=validation[TARGET].ne(validation.price_close))
        metrics, outputs = {}, []
        for name, values in predictions.items():
            metrics[name] = {subset: evaluate(validation.loc[mask], values[mask.to_numpy()], TARGET)
                             for subset, mask in masks.items()}
            output = validation[["series_id", "herb", "market", "origin", "specification", "week_end", "split", "price_close"]].copy()
            output["target_date"] = output.week_end + pd.Timedelta(weeks=1)
            output["target"] = TARGET
            output["actual"] = validation[TARGET]
            output["predicted"] = values
            output["model"] = name
            output["source_covered"] = covered
            output["changed"] = masks["changed"]
            outputs.append(output)
        pd.concat(outputs, ignore_index=True).to_csv(temporary / "predictions.csv", index=False,
                                                   encoding="utf-8-sig", date_format="%Y-%m-%d")
        frame.to_csv(temporary / "enriched_features.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        write_json(temporary / "metrics.json", metrics)
        (temporary / "report.md").write_text(_report(metrics, audit), encoding="utf-8")
        for name, estimator in estimators.items():
            with (temporary / f"{name}.pkl").open("xb") as stream:
                pickle.dump(estimator, stream, protocol=pickle.HIGHEST_PROTOCOL)
        row_counts = {}
        for split in ("train", "validation", "test"):
            part = data.frame.loc[data.frame.split.eq(split)]
            labeled = int(part[TARGET].notna().sum())
            row_counts[split] = dict(total=len(part), labeled=labeled,
                                     used=labeled if split in ("train", "validation") else 0)
        manifest = dict(
            schema="herb-price-multisource-experiment", schema_version=1, run_id=run_id,
            created_at=datetime.now(timezone.utc).isoformat(), target=TARGET, horizon_weeks=1,
            seed=SEED, test_evaluated=False, fit_split="train", evaluation_splits=["validation"],
            evaluation_protocol="fixed_train_model_weekly_observed_inputs_no_refit",
            fit_date_range=dict(start=training.week_end.min().date().isoformat(), end=training.week_end.max().date().isoformat()),
            validation_date_range=dict(start=validation.week_end.min().date().isoformat(), end=validation.week_end.max().date().isoformat()),
            input=dict(path=str(data.path), sha256=data.csv_sha256, manifest_sha256=data.manifest_sha256,
                       feature_run_id=data.manifest.get("run_id")),
            collection=dict(path=str(collection_dir), manifest_sha256=sha256(collection_manifest_bytes),
                            run_id=collection_manifest.get("run_id"), status=collection_manifest["status"],
                            artifacts=collection_manifest.get("artifacts", {})),
            feature_audit=audit, row_counts=row_counts, source_tree_sha256=code_digest,
            subset_definitions=dict(source_covered="at least one source has an available quote no older than seven days",
                                    changed="original next-week target differs from original current price"),
            models={name: dict(numeric_features=model.named_steps["features"].transformers_[0][2],
                               requested_numeric_features=requested[name],
                               dropped_all_missing_train=[column for column in requested[name] if training[column].isna().all()],
                               categorical_features=["series_id"], parameters={**TREE_PARAMETERS, "random_state": SEED})
                    for name, model in estimators.items()},
            versions=dict(python=platform.python_version(), pandas=version("pandas"), numpy=version("numpy"),
                          sklearn=sklearn.__version__),
            artifacts={path.name: sha256(path.read_bytes()) for path in sorted(temporary.iterdir())},
        )
        write_json(temporary / "manifest.json", manifest)
        temporary.rename(destination)
        temporary = None
    finally:
        if temporary is not None:
            shutil.rmtree(temporary)
        reservation.rmdir()
    return TrainingResult(destination, destination / "manifest.json", destination / "metrics.json",
                          destination / "predictions.csv", destination / "report.md")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run validation-only related-source price experiment")
    parser.add_argument("--features", required=True, type=Path)
    parser.add_argument("--collection", required=True, type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("data/multisource_models"))
    parser.add_argument("--availability-mode", choices=AVAILABILITY_MODES, default="strict")
    args = parser.parse_args(argv)
    try:
        result = run_experiment(args.features, args.collection, args.output_root, args.availability_mode)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"experiment failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(dict(directory=str(result.directory), metrics=str(result.metrics_path)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
