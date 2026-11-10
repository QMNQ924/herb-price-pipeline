from __future__ import annotations

import json
import pickle
import platform
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.storage import _validate_run_id
from .dataset import FEATURE_SETS, TARGETS, feature_columns, load_dataset, merge_2025_training, sha256
from .metrics import evaluate
from .models import BASELINE_COLUMNS, TREE_PARAMETERS, baseline_predictions, fit_tree, predict_tree, require_sklearn


@dataclass(frozen=True)
class TrainingResult:
    directory: Path
    manifest_path: Path
    metrics_path: Path
    predictions_path: Path
    report_path: Path


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def _report(metrics: dict, target: str, test_evaluated: bool) -> str:
    lines = ["# 周价格训练回测", "", f"预测目标：`{target}`。测试集已评估：{'是' if test_evaluated else '否'}。", "",
             "模型只在训练集拟合。每周使用该周已观测输入做预测；没有逐周重训，也不是固定起点递归预测。", "",
             "| 模型 | 切分 | 样本 | MAE（元） | RMSE（元） | sMAPE（%） | 变动样本 | 变动 MAE（元） | 相对最近值 MAE 提升（%） |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def display(value):
        return "—" if value is None else f"{value:.6f}"
    for name, splits in metrics.items():
        for split, result in splits.items():
            s = result["overall"]
            lines.append(f"| {name} | {split} | {s['n']} | {display(s['mae'])} | {display(s['rmse'])} | {display(s['smape_pct'])} | {s['changed_n']} | {display(s['changed_mae'])} | {display(s['mae_improvement_pct'])} |")
    lines += ["", "正提升率表示优于同一批样本上的最近值基线；负值表示更差。最近值误差为零时提升率为空。", "",
              "分品种、市场、序列和预测起点季度的结果见 metrics.json。稀疏外生证据保留缺失，天气是历史数据回测输入。", "",
              "验证集结果用于模型开发，不能作为最终测试结论；本批次不发布到网站。", ""]
    return "\n".join(lines)


def train(features: Path, *, target: str = "target_price_1w", model: str = "all",
          feature_set: str = "all", output_root: Path = Path("data/models"),
          evaluate_test: bool = False, seed: int = 42, include_2025: bool = False) -> TrainingResult:
    if target not in TARGETS or model not in {"baseline", "hist-gradient-boosting", "all"} or feature_set not in FEATURE_SETS:
        raise ValueError("unsupported training target, model, or feature set")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed must be an integer between 0 and 2**32 - 1")
    if not isinstance(evaluate_test, bool):
        raise ValueError("evaluate_test must be boolean")
    if not isinstance(include_2025, bool):
        raise ValueError("include_2025 must be boolean")
    if include_2025 and not evaluate_test:
        raise ValueError("include_2025 requires evaluate_test=True for the independent 2026 evaluation")
    if model == "all" and feature_set != "all":
        raise ValueError("model=all runs all three ablations; feature_set must be all")
    sklearn = require_sklearn() if model != "baseline" else None
    data = load_dataset(features)
    input_split_counts = data.frame.split.value_counts().to_dict()
    frame = data.frame
    restored = {}
    if include_2025:
        frame, restored = merge_2025_training(frame)
    usable = frame.loc[frame[target].notna()].copy()
    training = usable.loc[usable.split.eq("train")]
    splits = ["test"] if include_2025 else (["validation", "test"] if evaluate_test else ["validation"])
    if training.empty or any(usable.loc[usable.split.eq(s)].empty for s in splits):
        raise ValueError("train and requested evaluation splits must contain labeled samples")
    selected_features = {key: feature_columns(data, key) for key in FEATURE_SETS}
    run_id = new_run_id()
    _validate_run_id(run_id)
    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / run_id
    reservation = root / f".{run_id}.reserve"
    if destination.exists():
        raise FileExistsError(f"training run already exists: {destination}")
    reservation.mkdir()
    temporary = None
    try:
        if destination.exists():
            raise FileExistsError(f"training run already exists: {destination}")
        temporary = Path(tempfile.mkdtemp(prefix=f".{run_id}.", dir=root))
        estimators = {}
        if model != "baseline":
            for key in FEATURE_SETS if model == "all" else (feature_set,):
                estimators[f"hgb_{key}"] = fit_tree(training, selected_features[key], target, seed)
        metrics, prediction_frames = {}, []
        for split in splits:
            rows = usable.loc[usable.split.eq(split)].copy()
            predictions = baseline_predictions(rows)
            # Always include naive so every tree has a directly comparable baseline.
            if model == "hist-gradient-boosting":
                predictions = {"naive": predictions["naive"]}
            predictions.update({name: predict_tree(estimator, rows) for name, estimator in estimators.items()})
            for name, values in predictions.items():
                metrics.setdefault(name, {})[split] = evaluate(rows, values, target)
                output = rows[["series_id", "herb", "market", "origin", "specification", "week_end", "split", "price_close"]].copy()
                output["target_date"] = output.week_end + pd.to_timedelta(TARGETS[target] * 7, unit="D")
                output["target"] = target
                output["actual"] = rows[target]
                output["predicted"] = values
                output["model"] = name
                prediction_frames.append(output)
        pd.concat(prediction_frames, ignore_index=True).to_csv(temporary / "predictions.csv", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        write_json(temporary / "metrics.json", metrics)
        report = _report(metrics, target, evaluate_test)
        if include_2025:
            report = report.replace("验证集结果用于模型开发，不能作为最终测试结论；本批次不发布到网站。",
                                    "本轮训练包含截至2025年底的数据；2026年为独立测试，模型参数沿用上一轮。")
            report += "\n训练已并入2025年；原2024/2025边界标签按精确周恢复，2025/2026边界仍屏蔽。\n"
        (temporary / "report.md").write_text(report, encoding="utf-8")
        for name, estimator in estimators.items():
            with (temporary / f"{name}.pkl").open("xb") as stream:
                pickle.dump(estimator, stream, protocol=pickle.HIGHEST_PROTOCOL)
        rows_by_split = {}
        for split in ("train", "validation", "test"):
            total = int(frame.split.eq(split).sum())
            available = int(usable.split.eq(split).sum())
            rows_by_split[split] = dict(total=total, labeled=available, missing_target=total - available,
                                       used=available if split in ["train", *splits] else 0)
        manifest = dict(
            schema="herb-price-training", schema_version=1, run_id=run_id,
            created_at=datetime.now(timezone.utc).isoformat(), target=target, horizon_weeks=TARGETS[target],
            model=model, seed=seed, test_evaluated=evaluate_test,
            include_2025=include_2025, input_split_counts=input_split_counts,
            restored_training_targets=restored,
            fit_date_range={"start": training.week_end.min().date().isoformat(),
                            "end": training.week_end.max().date().isoformat()},
            fit_split="train", evaluation_splits=splits,
            evaluation_protocol="fixed_train_model_weekly_observed_inputs_no_refit",
            input=dict(path=str(data.path), sha256=data.csv_sha256, manifest_sha256=data.manifest_sha256,
                       feature_run_id=data.manifest.get("run_id")),
            row_counts=rows_by_split, baseline_columns=BASELINE_COLUMNS,
            models={name: dict(numeric_features=estimator.named_steps["features"].transformers_[0][2],
                               requested_numeric_features=selected_features[name.removeprefix("hgb_")],
                               dropped_all_missing_train=[c for c in selected_features[name.removeprefix("hgb_")]
                                                          if training[c].isna().all()],
                               categorical_features=["series_id"], parameters={**TREE_PARAMETERS, "random_state": seed}) for name in estimators},
            source_tree_sha256=source_tree_sha256(),
            versions={"python": platform.python_version(), "pandas": version("pandas"), "numpy": version("numpy"),
                      "scikit-learn": sklearn.__version__ if sklearn else None},
            artifacts={file.name: sha256(file.read_bytes()) for file in sorted(temporary.iterdir())},
        )
        write_json(temporary / "manifest.json", manifest)
        temporary.rename(destination)
        temporary = None
    finally:
        if temporary is not None:
            # This path is the unique directory created by mkdtemp in this invocation.
            shutil.rmtree(temporary)
        reservation.rmdir()
    return TrainingResult(destination, destination / "manifest.json", destination / "metrics.json",
                          destination / "predictions.csv", destination / "report.md")
