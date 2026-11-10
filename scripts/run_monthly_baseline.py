"""Freeze the public SQLite data and produce a monthly baseline research batch."""

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sqlite3

import pandas as pd

from herb_price_pipeline.training.monthly_baseline import (
    aggregate_monthly, build_pairs, coverage_table, evaluate_pairs,
)


QUERY = """
SELECT s.series_code AS series_id, d.code AS source, h.name AS herb,
       m.name AS market, r.name AS origin, sp.name AS specification,
       COALESCE(p.source_unit, '') AS unit, p.unit_status,
       p.quote_date, p.source_price AS price
FROM price_observation p
JOIN price_series s ON s.id = p.series_id
JOIN data_source d ON d.id = s.source_id
JOIN herb h ON h.id = s.herb_id
JOIN market m ON m.id = s.market_id
LEFT JOIN region r ON r.id = s.origin_region_id
JOIN herb_specification sp ON sp.id = s.specification_id
WHERE s.enabled = 1 AND h.enabled = 1
ORDER BY s.series_code, p.quote_date
"""


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def markdown_table(frame, columns):
    lines = ["| " + " | ".join(columns.values()) + " |",
             "| " + " | ".join("---" for _ in columns) + " |"]
    for row in frame[list(columns)].itertuples(index=False, name=None):
        cells = [f"{value:.4f}" if isinstance(value, float) else str(value) for value in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def write_report(output, metadata, coverage, metrics, series_metrics):
    selected = coverage[coverage.selected].sort_values("selection_rank")
    test = metrics[metrics.split == "test"].copy()
    test["scope"] = test.scope.map({"all_series": "全部序列", "selected_8": "8味试验组"})
    selected_test = series_metrics[(series_metrics.selected) & (series_metrics.split == "test")]
    text = f"""# 月度序列覆盖与最近值基线回测

实验截至日为 {metadata['as_of']}。冻结数据包含 {metadata['daily_rows']:,} 条日记录、{len(coverage)} 条序列、{coverage.herb.nunique()} 味药材，最新报价日期为 {metadata['last_quote_date']}。研究期从2020年1月开始，最近结束月份为2026年10月。

## 数据与评价口径

- 来源为当前公开网站的本地 SQLite 数据库，快照为 source.sqlite3。每条序列保留来源、药材、市场、产地、规格和单位状态。川贝母未进入当前30味公开库，因此本轮范围为30味。
- 月均是当月实际日记录的算术平均，沿用网站 monthly_means。monthly_prices.csv 保留完整月历、缺月空值、实际天数、日覆盖率、月末价、最小值和最大值。连续同价记录照常参与月均。
- 本轮计分要求起点月和目标月均已结束，且每天均有记录。残缺月份的已观测月均保留在数据表中。2026年11月为未结束月份，排除计分。
- 126条序列在2023年1月各缺1天，另有个别残缺月份，均依上述规则排除。入选8条序列因此各有59个完整训练月。源站记录缺口保留原状。
- 训练月份为2020—2024年，验证月份为2025年，测试月份为2026年1—10月。起点与目标必须在同一分区，跨分区样本剔除。训练分区指标只作描述，最近值无需拟合。
- 在起点月份结束后的次月1日，预测精确第1或第3个日历月的月均价，预测值始终等于起点月均。3月步长的目标是第3个月的月均。缺月不改变日历步长。
- 验证集的1月/3月步长目标分别为2025年2—12月、4—12月，单序列最多11/9个样本。测试集分别为2026年2—10月、4—10月，单序列最多9/7个样本。
- 8味试验组只用训练期筛选。至少48个完整训练月和12次相邻完整月变价，按完整月数、变价数降序及series_id升序排序，每药取1条，再取前8味。此规则偏向历史较长、变化较多的序列，全集结果同时保留。
- 变价和方向采用绝对1e-8容差。最近值始终预测持平，因此三分类方向准确率等于真实持平样本比例。逐序列表同时保留上涨、持平和下跌样本数。
- MAE/RMSE使用原始报价数值，重量计量单位未核实。总体MAE受价格尺度及样本构成影响，建议以逐序列结果和等权逐序列MAPE/sMAPE宏平均比较。R²仅逐序列报告，目标恒定时留空。
- 当前快照包含后续修订，数据库记录的修订数为 {metadata['revision_count']}。历史真实发布时间未知，最早first_seen_at为 {metadata['first_seen_min']}。本轮是当前快照的回顾性日历回测，无法据此证明历史当时可获得这些数值。
- 后续模型须按相同序列、起点和目标取共同样本重新计分，尤其长输入窗口会减少样本。本轮月度指标与既有周度LSTM指标使用不同目标，需分别解释。

## 试验组

{markdown_table(selected, dict(selection_rank='序号', herb='药材', market='市场', origin='产地', specification='规格', train_complete_months='完整训练月', train_month_changes='训练月间变价'))}

## 测试期汇总

{markdown_table(test, dict(scope='范围', horizon_months='月步长', evaluated_series='有评分序列', n='样本数', mae='总体MAE', rmse='总体RMSE', macro_mape_pct='等权MAPE%', macro_smape_pct='等权sMAPE%', direction_accuracy_pct='持平方向准确率%'))}

## 试验组逐序列测试结果

{markdown_table(selected_test, dict(herb='药材', market='市场', horizon_months='月步长', n='样本数', mae='MAE', rmse='RMSE', mape_pct='MAPE%', smape_pct='sMAPE%', changed_n='变价样本', changed_mae='变价MAE'))}

## 文件与复现

- series_coverage.csv 为132序列的月度覆盖、训练期候选资格和入选标记，缺月数以2020年1月至截至月份的完整研究日历计算。
- selected_series.csv 为8味试验组完整身份和覆盖信息。
- monthly_prices.csv 为完整月历的研究表，缺失价格留空。
- baseline_predictions.csv 为实际计分的逐样本预测，含起点月末和名义预测日。
- evaluation_pairs.csv 为全部候选样本及排除原因，每个样本仅记录首个排除原因。
- metrics_summary.csv、metrics_by_series.csv 分别为总体和逐序列指标，包含训练、验证、测试三个分区。无样本的序列分区保留n=0及空指标。
- exclusions.csv 汇总全部候选样本的计分状态。raw_evidence.csv 为当前观测引用的原始响应索引，已逐一核验文件SHA-256。
- manifest.json 记录输入、方法、Python和依赖版本、当前全部包源码哈希及产物哈希，source.sqlite3 为冻结输入，code/ 保留本次核心计算源码副本。

在项目根目录使用与本批次相同的源码和Python环境执行，输出目录必须是新目录。--verify-manifest 会在运行前检查源码、依赖版本和输入快照哈希，发生变化时拒绝复现。code/ 中的核心计算文件用于审计，完整项目源码需与清单一致。

```powershell
.venv/Scripts/python.exe -X utf8 scripts/run_monthly_baseline.py --database '{output.as_posix()}/source.sqlite3' --as-of {metadata['as_of']} --verify-manifest '{output.as_posix()}/manifest.json' --output data/monthly_baseline/reproduced-run
```
"""
    (output / "report.md").write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/live/market.sqlite3"))
    parser.add_argument("--as-of", default="2026-11-09")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify-manifest", type=Path)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    if args.as_of != "2026-11-09":
        parser.error("this frozen experiment uses --as-of 2026-11-09")
    source_files = sorted((project / "src/herb_price_pipeline").rglob("*.py"))
    source_files += [Path(__file__).resolve(), project / "pyproject.toml", project / "requirements.lock"]
    code_hashes = {path.relative_to(project).as_posix(): file_hash(path) for path in source_files}
    runtime = {name: version(name) for name in ("pandas", "numpy", "fastapi", "pydantic", "sqlalchemy")}
    runtime["python"] = platform.python_version()
    if args.verify_manifest:
        previous = json.loads(args.verify_manifest.read_text(encoding="utf-8"))
        if previous["code_sha256"] != code_hashes or previous["runtime"] != runtime:
            raise ValueError("reproduction requires matching source code and runtime versions")
        if previous["source_snapshot_sha256"] != file_hash(args.database.resolve()):
            raise ValueError("reproduction input snapshot hash mismatch")
    output.mkdir(parents=True, exist_ok=False)
    snapshot = output / "source.sqlite3"
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(snapshot) as destination:
            source.backup(destination)
    with sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        daily = pd.read_sql_query(QUERY, connection)
        raw = pd.read_sql_query("SELECT * FROM raw_artifact WHERE id IN (SELECT raw_artifact_id FROM price_observation) ORDER BY id", connection)
        revisions = connection.execute("SELECT COUNT(*) FROM price_revision").fetchone()[0]
        first_seen = connection.execute("SELECT MIN(first_seen_at) FROM price_observation").fetchone()[0]
    for artifact in raw.itertuples(index=False):
        path = (project / artifact.relative_path).resolve()
        if not path.is_relative_to(project) or file_hash(path) != artifact.sha256:
            raise ValueError(f"raw evidence mismatch: {artifact.id}")
    monthly = aggregate_monthly(daily, args.as_of)
    coverage = coverage_table(monthly)
    pairs = build_pairs(monthly)
    metrics, by_series = evaluate_pairs(pairs, coverage)
    exclusions = pairs.groupby(["split", "horizon_months", "eligible", "exclusion_reason"], dropna=False).size().rename("n").reset_index()
    tables = dict(series_coverage=coverage, selected_series=coverage[coverage.selected].sort_values("selection_rank"),
                  monthly_prices=monthly, evaluation_pairs=pairs, baseline_predictions=pairs[pairs.eligible],
                  metrics_summary=metrics, metrics_by_series=by_series, exclusions=exclusions, raw_evidence=raw)
    for name, table in tables.items():
        table.to_csv(output / f"{name}.csv", index=False, encoding="utf-8-sig", float_format="%.12g")
    metadata = dict(created_at=datetime.now(timezone.utc).isoformat(), as_of=args.as_of,
                    daily_rows=len(daily), last_quote_date=daily.quote_date.max(), revision_count=revisions,
                    first_seen_min=first_seen, raw_artifacts_verified=len(raw),
                    source_database=str(args.database.resolve()), source_snapshot_sha256=file_hash(snapshot),
                    frequency="calendar_month", target="observed_daily_arithmetic_mean",
                    horizons_months=[1, 3], train_end="2024-12", validation_end="2025-12",
                    minimum_train_complete_months=48, minimum_train_adjacent_changes=12,
                    selection_count=8, direction_absolute_tolerance=1e-8,
                    origin_target_same_split=True, require_complete_daily_coverage=True,
                    historical_availability="unverified_retrospective_current_revision_snapshot")
    metadata.update(runtime=runtime, code_sha256=code_hashes)
    write_report(output, metadata, coverage, metrics, by_series)
    code_paths = [Path(__file__).resolve(), project / "src/herb_price_pipeline/training/monthly_baseline.py",
                  project / "src/herb_price_pipeline/training/metrics.py", project / "src/herb_price_pipeline/api/pricing.py"]
    for path in code_paths:
        target = output / "code" / path.relative_to(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
    metadata["artifacts_sha256"] = {str(path.relative_to(output)).replace("\\", "/"): file_hash(path)
                                    for path in sorted(output.rglob("*")) if path.is_file()}
    (output / "manifest.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(output=str(output), series=len(coverage), selected=int(coverage.selected.sum()),
                         monthly_rows=len(monthly), scored_predictions=int(pairs.eligible.sum()),
                         raw_artifacts_verified=len(raw)), ensure_ascii=False))


if __name__ == "__main__":
    main()
