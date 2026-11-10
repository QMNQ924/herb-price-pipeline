"""Consolidate verified collection batches after a narrowly scoped repair."""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from herb_price_pipeline.storage import _validate_run_id
from .collector import _series_quality, write_json
from .storage import COLUMNS, checked_path, digest, load_verified_batch


def merge_batches(directories, output_root, *, expected_herbs, expected_sources=("yt1998", "kmzyw")):
    parents, configs, frames, identities, ranges, parent_ids = [], [], [], set(), set(), set()
    for directory in directories:
        root = Path(directory).resolve()
        manifest_bytes = (root / "manifest.json").read_bytes()
        frame, manifest = load_verified_batch(root)
        if manifest.get("status") not in {"complete", "partial"}:
            raise ValueError("only completed or repairable partial parents can be merged")
        if (root / "manifest.json").read_bytes() != manifest_bytes:
            raise ValueError("parent manifest changed during verification")
        parent_id = manifest["run_id"]
        _validate_run_id(parent_id)
        if parent_id in parent_ids:
            raise ValueError("overlapping parent run IDs")
        parent_ids.add(parent_id)
        ranges.add((manifest["requested_range"]["start"], manifest["requested_range"]["end"]))
        for config in manifest["series"]:
            key = (config["source"], config["herb"], config["frequency"])
            if key in identities:
                raise ValueError("overlapping source/herb/frequency identities")
            identities.add(key)
        quality = json.loads((root / "quality.json").read_text(encoding="utf-8-sig"))
        parents.append((root, manifest, manifest_bytes, quality))
        frames.append(frame)
    expected = {(source, herb, "daily") for source in expected_sources for herb in expected_herbs}
    expected |= {("kmzyw", herb, "monthly") for herb in expected_herbs if "kmzyw" in expected_sources}
    observed = set(tuple(v) for frame in frames for v in frame[["source", "herb", "frequency"]].drop_duplicates().itertuples(index=False, name=None))
    if not expected or identities != expected or observed != expected or len(ranges) != 1:
        raise ValueError("merged collection scope or requested date ranges are incomplete")
    output_root = Path(output_root).resolve()
    if any(output_root.is_relative_to(p[0]) for p in parents):
        raise ValueError("output must be outside parent batches")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / run_id
    destination.mkdir(exist_ok=False)
    start, end = (date.fromisoformat(v) for v in next(iter(ranges)))
    manifest = dict(schema="herb-price-multisource", schema_version=1, status="complete", run_id=run_id,
                    requested_range=dict(start=start.isoformat(), end=end.isoformat()), requested_herbs=list(expected_herbs),
                    source_tree_sha256=source_tree_sha256(), series=[], requests=[], artifacts={}, parent_batches=[], output_file="prices.csv")
    rows, summaries, recovered = [], [], []

    def save(relative, content, expected_hash=None):
        path = checked_path(destination, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        sha = digest(content)
        if expected_hash is not None and sha != expected_hash:
            raise ValueError("parent artifact hash changed during consolidation")
        path.write_bytes(content)
        manifest["artifacts"][relative] = sha

    for (root, parent, parent_bytes, quality), frame in zip(parents, frames):
        parent_id = parent["run_id"]
        manifest_copy = f"parents/{parent_id}/manifest.json"
        save(manifest_copy, parent_bytes)
        save(f"parents/{parent_id}/quality.json", (root / "quality.json").read_bytes(), parent["artifacts"]["quality.json"])
        manifest["parent_batches"].append(dict(run_id=parent_id, status=parent["status"], manifest_sha256=digest(parent_bytes), manifest_copy=manifest_copy))
        paths = {}
        for entry in parent["requests"]:
            original = entry["raw_path"]
            relative = f"raw/{parent_id}/{original}"
            save(relative, checked_path(root, original).read_bytes(), entry["sha256"])
            paths[original] = relative
            request = copy.deepcopy(entry)
            request["raw_path"] = relative
            request["original_run_id"] = parent_id
            manifest["requests"].append(request)
        for original_config in parent["series"]:
            config = copy.deepcopy(original_config)
            config["raw_path"] = paths[config["raw_path"]]
            if config.get("identity_evidence"):
                config["identity_evidence"] = paths[config["identity_evidence"]]
            config["original_run_id"] = parent_id
            manifest["series"].append(config)
            group = frame.loc[frame.series_id.eq(config["series_id"])].sort_values("quote_date")
            original_quality = next(s for s in quality["series"] if s["series_id"] == config["series_id"])
            parsed = {k: original_quality[k] for k in ("raw_rows", "duplicate_excess", "conflict_dates", "invalid_rows", "outside_range")}
            summaries.append(_series_quality(config, group[["quote_date", "price"]].to_dict(orient="records"), parsed, start, end))
        copy_frame = frame.copy()
        copy_frame["raw_path"] = copy_frame.raw_path.map(paths)
        rows.append(copy_frame)
        recovered.extend(dict(parent_run_id=parent_id, **e) for e in quality.get("errors", []))
    combined = pd.concat(rows, ignore_index=True)[COLUMNS]
    combined.to_csv(destination / "prices.csv", index=False, encoding="utf-8-sig")
    summary = dict(status="complete", rows=len(combined), series=summaries, errors=[], recovered_parent_errors=recovered,
                   requested_range=manifest["requested_range"], full_requested_range_covered=all(all(v["missing"] == 0 for v in s["years"].values()) for s in summaries),
                   limitations=["历史实际发布时间与修订版本未知。", "已修复采集失败不等于补齐历史年份。"])
    write_json(destination / "quality.json", summary)
    write_json(destination / "series.json", dict(series=manifest["series"]))
    for name in ("prices.csv", "quality.json", "series.json"):
        manifest["artifacts"][name] = digest((destination / name).read_bytes())
    write_json(destination / "manifest.json", manifest)
    load_verified_batch(destination)
    return destination
