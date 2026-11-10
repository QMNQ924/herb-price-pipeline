"""Verify the frozen 2025-inclusive run and compare frozen models on 2026."""

import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.training.dataset import load_dataset, merge_2025_training, sha256
from herb_price_pipeline.training.metrics import score
from herb_price_pipeline.training.models import predict_tree


ROOT = Path(__file__).resolve().parents[1]
CURRENT = ROOT / "data/models/20261028T161401488763Z"
PREVIOUS = ROOT / "data/models/20261028T155931566751Z"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    current, previous = read(CURRENT / "manifest.json"), read(PREVIOUS / "manifest.json")
    assert current["include_2025"] and current["evaluation_splits"] == ["test"]
    assert current["source_tree_sha256"] == source_tree_sha256()
    for directory, manifest in ((CURRENT, current), (PREVIOUS, previous)):
        for name, digest in manifest["artifacts"].items():
            assert sha256((directory / name).read_bytes()) == digest
    assert current["input"]["sha256"] == previous["input"]["sha256"]
    data = load_dataset(Path(current["input"]["path"]))
    assert data.csv_sha256 == current["input"]["sha256"]
    assert data.manifest_sha256 == current["input"]["manifest_sha256"]
    frame, restored = merge_2025_training(data.frame)
    assert restored == current["restored_training_targets"]
    rows = frame.loc[frame.split.eq("test") & frame.target_price_1w.notna()]
    predictions = pd.read_csv(CURRENT / "predictions.csv")
    assert rows.herb.nunique() == 17 and rows.series_id.nunique() == 81
    assert set(predictions.split) == {"test"} and len(predictions) == len(rows) * 7
    comparisons = {}
    for name in current["models"]:
        assert current["models"][name]["parameters"] == previous["models"][name]["parameters"]
        new_model = pickle.loads((CURRENT / (name + ".pkl")).read_bytes())
        old_model = pickle.loads((PREVIOUS / (name + ".pkl")).read_bytes())
        new_pred = predict_tree(new_model, rows)
        np.testing.assert_allclose(new_pred, predictions.loc[predictions.model.eq(name), "predicted"], rtol=1e-12)
        comparisons[name] = {
            "train_through_2024": score(rows.target_price_1w, predict_tree(old_model, rows), rows.price_close),
            "train_through_2025": score(rows.target_price_1w, new_pred, rows.price_close),
        }
    evidence = dict(current_run=current["run_id"], previous_run=previous["run_id"],
                    evaluation="same_2026_test_samples_frozen_parameters_no_refit",
                    n=len(rows), herbs=17, series=81,
                    origin_range=[rows.week_end.min().date().isoformat(), rows.week_end.max().date().isoformat()],
                    comparisons=comparisons, parameters_equal=True,
                    current_manifest_sha256=sha256((CURRENT / "manifest.json").read_bytes()),
                    previous_manifest_sha256=sha256((PREVIOUS / "manifest.json").read_bytes()))
    (CURRENT / "same_test_comparison.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# 并入2025年的同样本效果对照", "",
             "两个训练批次均保持原参数。用各自已保存的模型预测同一批2026年样本，不在测试集上调参。", "",
             f"样本数：{len(rows)}；17种药材、81条序列。预测起点：{' 至 '.join(evidence['origin_range'])}。", "",
             "| 模型 | 训练截至2024年：测试MAE | 训练截至2025年：测试MAE | MAE改善（%） |", "|---|---:|---:|---:|"]
    for name, values in comparisons.items():
        old = values["train_through_2024"]["mae"]
        new = values["train_through_2025"]["mae"]
        lines.append(f"| {name} | {old:.6f} | {new:.6f} | {100 * (1 - new / old):.2f} |")
    lines += ["", "最近值基线在这批样本上的MAE为0.477517元。", "",
              "训练样本增至24,038条，恢复76个原2024/2025边界的一周标签；末周目标进入2026年的训练标签仍留空。", "",
              "原特征批次未改写，原模型文件未改写。已复核两批模型产物哈希、特征CSV及manifest哈希、当前源码哈希、三个新模型重载预测与参数一致性。", ""]
    output = CURRENT / "same_test_comparison.md"
    output.write_text("\n".join(lines), encoding="utf-8")
    print(output)
    print(json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    main()
