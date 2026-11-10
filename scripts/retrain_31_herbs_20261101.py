"""Rebuild the existing weekly experiment with the 31 verified ZYCTD herbs."""

import csv
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from retrain_17_herbs_20261028 import digest, preserve_copy, read_json
from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.features.builder import build_weekly_feature_batch
from herb_price_pipeline.training.dataset import load_dataset, merge_2025_training
from herb_price_pipeline.training.models import predict_tree
from herb_price_pipeline.training.metrics import score
from herb_price_pipeline.training.runner import train


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".worktrees/three-herb-expansion"
PREVIOUS = ROOT / "data/models/20261028T161401488763Z"


def main():
    previous = read_json(PREVIOUS / "manifest.json")
    original_feature = read_json(Path(previous["input"]["path"]).with_name("manifest.json"))
    runs = list(original_feature["price_run_ids"])
    documents = [SOURCE / "docs/data" / name for name in (
        "2026-10-29-thirty-herb-runs.json", "2026-10-30-chuanbeimu-runs.json")]
    entries = {}
    for document in documents:
        for herb, entry in read_json(document)["runs"].items():
            assert herb not in entries and entry["run_id"] not in runs
            entries[herb] = entry
    assert len(entries) == 14
    raw = {}
    sources = []
    for herb, entry in entries.items():
        run = entry["run_id"]
        csv_path = SOURCE / "data/processed" / run / "prices.csv"
        quality_path = SOURCE / "data/reports" / run / "quality.json"
        assert digest(csv_path) == entry["csv_sha256"]
        assert digest(quality_path) == entry["quality_sha256"]
        quality = read_json(quality_path)
        assert quality["failed_series"] == 0 and quality["skipped_series"] == 0
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            records = list(csv.DictReader(stream))
        assert len(records) == entry["record_count"]
        assert {r["herb"] for r in records} == {herb}
        assert len({r["series_id"] for r in records}) == entry["series_count"]
        for record in records:
            path = (SOURCE / record["raw_path"]).resolve()
            path.relative_to((SOURCE / "data/raw").resolve())
            assert path.parent.name == run
            assert raw.setdefault(path, record["raw_sha256"]) == record["raw_sha256"]
        sources.append(dict(herb=herb, source=str(csv_path), **entry))
    for path, expected in raw.items():
        assert digest(path) == expected
    for path in raw:
        preserve_copy(path, ROOT / path.relative_to(SOURCE))
    for entry in entries.values():
        run = entry["run_id"]
        for relative in (Path("data/processed") / run / "prices.csv", Path("data/reports") / run / "quality.json"):
            preserve_copy(SOURCE / relative, ROOT / relative)
        runs.append(run)
    frames = [pd.read_csv(ROOT / "data/processed" / run / "prices.csv", encoding="utf-8-sig") for run in runs]
    daily = pd.concat(frames, ignore_index=True)
    assert daily.herb.nunique() == 31 and daily.series_id.nunique() == 136 and len(daily) == 325613
    areas = read_json(ROOT / "config/external/production_areas.json")
    known = {(m["herb"], m["origin"]) for m in areas["mappings"]}
    missing = sorted(set(zip(daily.herb, daily.origin)) - known)
    areas["mappings"].extend(dict(herb=h, origin=o, status="unresolved", areas=[],
                                  reason="本次重训尚无经核验的产区天气映射，保留缺失。") for h, o in missing)
    input_root = ROOT / "data/models/inputs-20261101-31herbs"
    input_root.mkdir(parents=True, exist_ok=True)
    areas_path = input_root / "production_areas.json"
    payload = (json.dumps(areas, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if areas_path.exists():
        assert areas_path.read_bytes() == payload
    else:
        areas_path.write_bytes(payload)
    print(f"Verified inputs: {len(daily)} daily records; 31 herbs; 136 series; {len(raw)} new raw files", flush=True)
    feature = build_weekly_feature_batch(
        data_root=ROOT / "data", weather_run_id=original_feature["weather_run_id"], price_run_ids=tuple(runs),
        areas_path=areas_path, production_stats_path=ROOT / "config/external/production_statistics.csv",
        policy_events_path=ROOT / "config/external/policy_events.csv", supply_signals_path=ROOT / "config/external/supply_signals.csv",
        output_root=ROOT / "data/features")
    print("FEATURES", feature.csv_path, flush=True)
    result = train(feature.csv_path, model="all", target="target_price_1w", include_2025=True,
                   evaluate_test=True, seed=42, output_root=ROOT / "data/models")
    manifest = read_json(result.manifest_path)
    assert manifest["source_tree_sha256"] == source_tree_sha256()
    for name, expected in manifest["artifacts"].items():
        assert digest(result.directory / name) == expected
    for record in feature.manifest["inputs"] + feature.manifest["raw_artifacts"]["artifacts"]:
        assert digest(ROOT / record["path"]) == record["sha256"]
    assert digest(feature.csv_path) == feature.manifest["output_sha256"]
    data = load_dataset(feature.csv_path)
    effective, _ = merge_2025_training(data.frame)
    test = effective.loc[effective.split.eq("test") & effective.target_price_1w.notna()]
    predictions = pd.read_csv(result.predictions_path)
    assert set(predictions.split) == {"test"} and predictions.herb.nunique() == 31
    assert len(predictions) == 7 * len(test)
    for name in manifest["models"]:
        assert manifest["models"][name]["parameters"] == previous["models"][name]["parameters"]
        model = pickle.loads((result.directory / (name + ".pkl")).read_bytes())
        np.testing.assert_allclose(predict_tree(model, test), predictions.loc[predictions.model.eq(name), "predicted"], rtol=1e-12)
    old = pd.read_csv(PREVIOUS / "predictions.csv")
    common = predictions.merge(old, on=["series_id", "week_end", "model"], suffixes=("_new", "_old"), validate="one_to_one")
    np.testing.assert_allclose(common.actual_new, common.actual_old)
    comparisons = {name: dict(old=score(p.actual_old, p.predicted_old, p.price_close_old),
                               new=score(p.actual_new, p.predicted_new, p.price_close_new)) for name, p in common.groupby("model")}
    metrics = read_json(result.metrics_path)
    audit = dict(price_run_ids=runs, herb_names=sorted(daily.herb.unique().tolist()), daily_rows=len(daily),
                 source_registers={str(p): digest(p) for p in documents}, new_inputs=sources,
                 feature_run=feature.run_id, training_run=manifest["run_id"], weekly_rows=len(data.frame),
                 previous_run=previous["run_id"], common_17_herb_test=comparisons,
                 weather_coverage=feature.quality["weather_coverage"], row_counts=manifest["row_counts"],
                 verified_feature_hashes=len(feature.manifest["inputs"]) + feature.manifest["raw_artifacts"]["count"] + 1,
                 excluded_sources=["yt1998", "kmzyw"], protocol="same_fixed_parameters_train_through_2025_test_2026")
    (result.directory / "retrain_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# 31种药材重新训练", "", f"训练批次 `{manifest['run_id']}`；特征批次 `{feature.run_id}`。", "",
             f"天地网日价格 {len(daily):,} 条，31种药材、136条序列，周特征 {len(data.frame):,} 条。", "",
             "沿用训练到2025年、测试2026年及上一轮固定参数。药通/康美未混入，来源原生月价也未展开。未核验产区天气保留缺失。", "",
             "| 模型 | 测试样本 | MAE（元） | sMAPE（%） | 变动样本MAE（元） |", "|---|---:|---:|---:|---:|"]
    for name, splits in metrics.items():
        s = splits["test"]["overall"]
        lines.append(f"| {name} | {s['n']} | {s['mae']:.6f} | {s['smape_pct']:.6f} | {s['changed_mae']:.6f} |")
    lines += ["", "## 原17种药材相同测试样本对照", "",
              "总体价格尺度因新增品种改变，下表固定为上一轮相同样本。", "",
              "| 模型 | 样本 | 上轮MAE | 本轮MAE |", "|---|---:|---:|---:|"]
    for name, s in comparisons.items():
        lines.append(f"| {name} | {s['new']['n']} | {s['old']['mae']:.6f} | {s['new']['mae']:.6f} |")
    lines += ["", "## 各药材测试误差", "", "| 药材 | 样本 | 最近值MAE | 全部特征树MAE |", "|---|---:|---:|---:|"]
    for herb in sorted(daily.herb.unique()):
        a, b = [metrics[name]["test"]["by_herb"][herb] for name in ("naive", "hgb_all")]
        lines.append(f"| {herb} | {a['n']} | {a['mae']:.6f} | {b['mae']:.6f} |")
    lines += ["", "源码和输入证据哈希、模型产物哈希、三个模型重载预测及参数一致性校验通过。原批次保留。", "",
              "本轮已再次查看2026年测试指标；后续开发不能将对这段数据反复选择后的结果作为全新独立测试结论。", ""]
    review = result.directory / "expanded_test_review.md"
    review.write_text("\n".join(lines), encoding="utf-8")
    print("REVIEW", review, flush=True)
    print(json.dumps(dict(run=manifest["run_id"], row_counts=manifest["row_counts"], weekly_rows=len(data.frame),
                          feature_hashes=audit["verified_feature_hashes"],
                          metrics={n: v["test"]["overall"] for n, v in metrics.items()}), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
