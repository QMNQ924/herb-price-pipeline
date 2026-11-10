"""Finish this one collection job after both source batches have stopped."""
from __future__ import annotations

import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from herb_price_pipeline.multisource.expansion_audit import audit_batches
from herb_price_pipeline.multisource.repair import repair_candidates
from herb_price_pipeline.multisource.storage import digest


def original_zyctd(root):
    worktree = root / ".worktrees/three-herb-expansion"
    register = json.loads((worktree / "docs/data/2026-10-29-thirty-herb-local-verification.json").read_text(encoding="utf-8"))
    keys, herbs, series = set(), set(), set()
    for herb, entry in register["inputs"].items():
        base = root if entry["root"] == "base_checkout" else worktree
        path = base / "data/processed" / entry["run_id"] / "prices.csv"
        if digest(path.read_bytes()) != entry["csv_sha256"]:
            raise ValueError(f"original CSV hash changed: {herb}")
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["source"] != "zyctd" or row["herb"] != herb:
                    raise ValueError("original register identity mismatch")
                keys.add((row["source"], row["series_id"], row["quote_date"]))
                herbs.add(herb)
                series.add(row["series_id"])
    if len(herbs) != 30:
        raise ValueError("original target is not thirty herbs")
    return dict(rows=len(keys), herbs=len(herbs), series=len(series))


def main():
    parser = argparse.ArgumentParser(description="本次三十药材任务的单次收尾与审计")
    parser.add_argument("directories", nargs=2, type=Path)
    parser.add_argument("--job-directory", required=True, type=Path)
    args = parser.parse_args()
    root = Path.cwd()
    deadline = time.monotonic() + 4 * 3600
    while True:
        states = []
        for path in args.directories:
            try:
                states.append(json.loads((path / "manifest.json").read_text(encoding="utf-8"))["status"])
            except (FileNotFoundError, json.JSONDecodeError):
                states.append("running")
        if all(status != "running" for status in states):
            break
        if time.monotonic() > deadline:
            raise TimeoutError("collection finalization exceeded four hours; inspect running jobs")
        time.sleep(10)
    if any(status not in {"complete", "partial"} for status in states):
        raise ValueError(f"collection did not finish normally: {states}")
    directories = list(args.directories)
    repairs, unresolved = [], []
    for path in args.directories:
        quality = json.loads((path / "quality.json").read_text(encoding="utf-8"))
        if quality["errors"]:
            try:
                repaired = repair_candidates(path, root / "data/multisource_expanded")
                directories.append(repaired)
                repairs.append(str(repaired))
                unresolved.extend(json.loads((repaired / "quality.json").read_text(encoding="utf-8"))["errors"])
            except Exception as exc:
                unresolved.append(dict(parent=str(path), error_type=type(exc).__name__, reason=str(exc)))
    herbs = list(json.loads((root / "config/multisource/catalog.json").read_text(encoding="utf-8-sig"))["yt_pages"])
    destination = root / "data/multisource_expansion_audits" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    summary = audit_batches(directories, root / "data/multisource/20261029T043300928765Z", herbs, destination)
    original = original_zyctd(root)
    summary.update(original_zyctd=original, repair_directories=repairs, unresolved_errors=unresolved,
                   project_price_records_before=original["rows"] + summary["increment"]["baseline_unique_records"],
                   project_price_records_after=original["rows"] + summary["increment"]["combined_unique_records"],
                   audit_directory=str(destination))
    (destination / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.job_directory / "final_result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = root / "docs/data/2026-10-29-thirty-herb-multisource-expansion.md"
    content = report.read_text(encoding="utf-8")
    content = content.replace("全量实采正在进行。本文件中的基线与批次路径不是最终扩量数量；最终交付以完成批次的质量报告和独立审计summary为准。",
                              "两站主批次已结束；最终数量见下方审计结果。完整覆盖标志、补采与未解决项分别列出，不能将品种齐全等同于历史年份齐全。")
    lines = ["", "## 最终扩量审计", "", f"审计目录：`{destination.relative_to(root).as_posix()}`。", "",
             "| 来源 | 药材数 | 序列数 | 唯一记录 | 日频记录 | 月频记录 | 实际日期范围 |",
             "|---|---:|---:|---:|---:|---:|---|"]
    for source, values in summary["expanded"]["sources"].items():
        lines.append(f"| {source} | {values['herb_count']} | {values['series']} | {values['rows']} | "
                     f"{values['frequency_rows'].get('daily',0)} | {values['frequency_rows'].get('monthly',0)} | {values['start']} 至 {values['end']} |")
    inc = summary["increment"]
    lines.extend(["", f"两站三十种药材齐全：`{summary['all_sources_thirty_herbs']}`。",
                  f"相对原25415条新增唯一记录：{inc['added_records']}；同键同价：{inc['overlapping_identical_records']}；同键价格变化：{inc['overlapping_changed_records']}。",
                  f"跨扩量批次隔离冲突键：{summary['quarantined_conflict_keys']}。原正式批次均保留，不静默覆盖历史报价。",
                  f"天地网维持{original['rows']}条。项目价格记录合计由{summary['project_price_records_before']}变为{summary['project_price_records_after']}条（按来源、序列、日期去重）。",
                  f"有限补采批次数：{len(repairs)}；补采后未解决错误数：{len(unresolved)}。详见审计summary与各批次candidates/quality。",
                  "采集范围仍不代表每条序列完整覆盖2020—2026；年份缺口按原始质量报告保留。没有导入数据库、重训模型或发布网站。", ""])
    report.write_text(content + "\n".join(lines), encoding="utf-8")
    print(json.dumps(dict(audit_directory=str(destination), all_sources_thirty_herbs=summary["all_sources_thirty_herbs"],
                          expanded=summary["expanded"], increment=inc, unresolved=len(unresolved)), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
