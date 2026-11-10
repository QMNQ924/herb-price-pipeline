"""Run the existing training workflow on the audited 17-herb collection.

Run from the repository root with PYTHONPATH=src. Existing inputs are only
reused when their bytes match; collection worktree files are never edited.
"""

import csv
import hashlib
import json
import pickle
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.features.builder import build_weekly_feature_batch
from herb_price_pipeline.training.dataset import load_dataset
from herb_price_pipeline.training.metrics import score
from herb_price_pipeline.training.models import predict_tree
from herb_price_pipeline.training.runner import train


ROOT = Path(__file__).resolve().parents[1]
COLLECTION = ROOT / ".worktrees/three-herb-expansion"
OLD_FEATURES = ROOT / "data/features/20261026T162849776462Z"
OLD_TRAINING = ROOT / "data/models/20261027T051651787085Z"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def preserve_copy(source, destination):
    if destination.exists():
        if digest(source) != digest(destination):
            raise ValueError(f"existing input differs: {destination}")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    assert digest(source) == digest(destination)


def main():
    old_manifest = read_json(OLD_FEATURES / "manifest.json")
    original_runs = old_manifest["price_run_ids"]
    documents = [COLLECTION / "docs/data" / name for name in (
        "2026-10-24-three-herb-runs.json",
        "2026-10-28-next-three-herb-runs.json",
        "2026-10-28-next-five-herb-runs.json",
    )]
    selected = {}
    for document in documents:
        for herb, entry in read_json(document)["runs"].items():
            assert herb not in selected
            selected[herb] = entry
    assert len(selected) == 11
    origins, herbs, raw_claims, selection_audit = set(), set(), {}, []
    for herb, entry in selected.items():
        run_id = entry["run_id"]
        relative_csv = Path("data/processed") / run_id / "prices.csv"
        csv_path = COLLECTION / relative_csv
        quality_path = COLLECTION / "data/reports" / run_id / "quality.json"
        assert digest(csv_path) == entry["csv_sha256"], herb
        assert digest(quality_path) == entry["quality_sha256"], herb
        quality = read_json(quality_path)
        assert quality["failed_series"] == 0 and quality["skipped_series"] == 0
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == entry["record_count"]
        assert {row["herb"] for row in rows} == {herb}
        assert len({row["series_id"] for row in rows}) == entry["series_count"]
        for row in rows:
            relative_raw = Path(row["raw_path"])
            source = (COLLECTION / relative_raw).resolve()
            source.relative_to((COLLECTION / "data/raw").resolve())
            assert source.parts[-2] == run_id
            previous = raw_claims.setdefault(source, row["raw_sha256"])
            assert previous == row["raw_sha256"]
            origins.add((row["herb"], row["origin"]))
            herbs.add(row["herb"])
        selection_audit.append(dict(herb=herb, source_csv=str(csv_path), **entry))
    # Check every raw claim before making any copies.
    for source, expected in raw_claims.items():
        assert digest(source) == expected, source
    for source in raw_claims:
        preserve_copy(source, ROOT / source.relative_to(COLLECTION))
    for entry in selected.values():
        run_id = entry["run_id"]
        for relative in (Path("data/processed") / run_id / "prices.csv",
                         Path("data/reports") / run_id / "quality.json"):
            preserve_copy(COLLECTION / relative, ROOT / relative)
    for run_id in original_runs:
        with (ROOT / "data/processed" / run_id / "prices.csv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                herbs.add(row["herb"])
                origins.add((row["herb"], row["origin"]))
    assert len(herbs) == 17
    areas = read_json(ROOT / "config/external/production_areas.json")
    known = {(m["herb"], m["origin"]) for m in areas["mappings"]}
    added = sorted(origins - known)
    areas["mappings"].extend(dict(herb=herb, origin=origin, status="unresolved", areas=[],
                                  reason="本轮扩充训练尚未核验该品种产区坐标与天气映射，保留外生变量缺失。")
                              for herb, origin in added)
    inputs_root = ROOT / "data/models/inputs-20261028-17herbs"
    inputs_root.mkdir(parents=True, exist_ok=True)
    areas_path = inputs_root / "production_areas.json"
    payload = (json.dumps(areas, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if areas_path.exists():
        assert areas_path.read_bytes() == payload
    else:
        areas_path.write_bytes(payload)
    feature = build_weekly_feature_batch(
        data_root=ROOT / "data", weather_run_id=old_manifest["weather_run_id"],
        price_run_ids=tuple(original_runs + [entry["run_id"] for entry in selected.values()]),
        areas_path=areas_path, production_stats_path=ROOT / "config/external/production_statistics.csv",
        policy_events_path=ROOT / "config/external/policy_events.csv",
        supply_signals_path=ROOT / "config/external/supply_signals.csv",
        output_root=ROOT / "data/features",
    )
    print("FEATURES", feature.csv_path, flush=True)
    data = load_dataset(feature.csv_path)
    assert data.frame.herb.nunique() == 17 and data.frame.series_id.nunique() == 81
    new_rows = data.frame.loc[data.frame.herb.isin(selected)]
    assert new_rows.weather_missing.eq(1).all()
    result = train(feature.csv_path, model="all", target="target_price_1w", output_root=ROOT / "data/models")
    manifest = read_json(result.manifest_path)
    assert manifest["source_tree_sha256"] == source_tree_sha256()
    assert not manifest["test_evaluated"] and manifest["row_counts"]["test"]["used"] == 0
    for name, expected in manifest["artifacts"].items():
        assert digest(result.directory / name) == expected
    predictions = pd.read_csv(result.predictions_path)
    assert set(predictions.split) == {"validation"}
    assert predictions.herb.nunique() == 17
    validation = data.frame.loc[data.frame.split.eq("validation") & data.frame.target_price_1w.notna()]
    for name in manifest["models"]:
        with (result.directory / (name + ".pkl")).open("rb") as stream:
            model = pickle.load(stream)
        np.testing.assert_allclose(predict_tree(model, validation),
                                   predictions.loc[predictions.model.eq(name), "predicted"], rtol=1e-12)
    previous = pd.read_csv(OLD_TRAINING / "predictions.csv")
    common = predictions.merge(previous, on=["series_id", "week_end", "model"], suffixes=("_new", "_old"), validate="one_to_one")
    np.testing.assert_allclose(common.actual_new, common.actual_old)
    comparisons = {}
    for name, part in common.groupby("model"):
        comparisons[name] = dict(
            old=score(part.actual_old, part.predicted_old, part.price_close_old),
            new=score(part.actual_new, part.predicted_new, part.price_close_new),
        )
    audit = dict(input_herbs=sorted(herbs), price_runs=feature.manifest["price_run_ids"],
                 daily_price_rows=sum(e["record_count"] for e in selected.values()) + 85561,
                 new_run_selection=selection_audit, source_register_hashes={str(p): digest(p) for p in documents},
                 verified_new_raw_files=len(raw_claims), newly_unresolved_mappings=added,
                 feature_run=feature.run_id, training_run=manifest["run_id"],
                 feature_rows=len(data.frame), series_count=81,
                 herb_weekly_counts=data.frame.groupby("herb").size().to_dict(),
                 weather_missing_weekly_rows=int(data.frame.weather_missing.sum()),
                 row_counts=manifest["row_counts"], common_six_herb_comparison=comparisons)
    (result.directory / "expansion_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    metrics = read_json(result.metrics_path)
    lines = ["# 17 种药材重新训练记录", "", f"训练批次：`{manifest['run_id']}`；特征批次：`{feature.run_id}`。", "",
             f"共 {audit['daily_price_rows']:,} 条日价格、81 条序列、{len(data.frame):,} 条周特征。", "",
             "沿用上一轮 1 周目标、seed=42、固定树参数和时间切分，测试集未评估。", "",
             "新增 11 种药材尚无核验后的产区天气映射，天气列保留缺失；生产统计、政策与供需仍沿用已有来源，未知不填零。", "",
             "## 本轮验证结果", "", "| 模型 | 样本 | MAE（元） | RMSE（元） | 变动样本 MAE（元） |", "|---|---:|---:|---:|---:|"]
    for name, splits in metrics.items():
        s = splits["validation"]["overall"]
        lines.append(f"| {name} | {s['n']} | {s['mae']:.6f} | {s['rmse']:.6f} | {s['changed_mae']:.6f} |")
    lines += ["", "## 分药材验证 MAE", "", "| 药材 | 样本 | 最近值 | 仅价格树 | 全部特征树 |", "|---|---:|---:|---:|---:|"]
    for herb in sorted(herbs):
        a, b, c = [metrics[name]["validation"]["by_herb"][herb] for name in ("naive", "hgb_price", "hgb_all")]
        lines.append(f"| {herb} | {a['n']} | {a['mae']:.6f} | {b['mae']:.6f} | {c['mae']:.6f} |")
    lines += ["", "## 原六种药材相同验证样本对照", "", "扩充后的总体误差受药材组成和价格尺度影响。以下仅比较上一轮同一批样本：", "",
              "| 模型 | 样本 | 上轮 MAE | 本轮 MAE |", "|---|---:|---:|---:|"]
    for name, s in comparisons.items():
        lines.append(f"| {name} | {s['new']['n']} | {s['old']['mae']:.6f} | {s['new']['mae']:.6f} |")
    lines += ["", "已校验新增批次登记的 CSV/质量报告和原始证据哈希、特征输入/原始证据哈希、6 个模型产物哈希、源码哈希及3个模型重载预测。", "",
              "原始采集工作目录未修改，新增价格与证据按原字节复制到训练目录，原六品种和已有训练批次保留。", ""]
    review_path = result.directory / "expanded_validation_review.md"
    review_path.write_text("\n".join(lines), encoding="utf-8")
    print("TRAINING", result.directory, flush=True)
    print("REVIEW", review_path, flush=True)
    print(json.dumps(dict(herbs=17, series=81, weekly_rows=len(data.frame), row_counts=manifest["row_counts"],
                          metrics={name: s["validation"]["overall"] for name, s in metrics.items()}), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
