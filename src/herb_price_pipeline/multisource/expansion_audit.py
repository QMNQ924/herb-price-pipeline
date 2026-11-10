"""Read-only counts for independently verified expanded price collections."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd

from .collector import write_json
from .storage import digest, load_verified_batch


KEY = ["source", "series_id", "quote_date"]


def quarantine_conflicts(frame):
    """Retain all disputed evidence and exclude the entire disputed quote key."""
    prices = frame.price.map(Decimal)
    values = frame.assign(_normalized_price=prices)
    distinct = values.groupby(KEY, sort=False)._normalized_price.nunique()
    disputed = set(distinct[distinct.gt(1)].index)
    mask = pd.Series([tuple(row) in disputed for row in frame[KEY].itertuples(index=False, name=None)], index=frame.index)
    return frame.loc[~mask].drop_duplicates(KEY).copy(), frame.loc[mask].copy()


def _prices(frame):
    values = {}
    for row in frame.itertuples(index=False):
        key = (row.source, row.series_id, row.quote_date)
        value = Decimal(row.price)
        if key in values and values[key] != value:
            raise ValueError("conflicting prices inside the same audit input")
        values[key] = value
    return values


def compare_quotes(baseline, expanded):
    old, new = _prices(baseline), _prices(expanded)
    overlap = old.keys() & new.keys()
    same = sum(old[key] == new[key] for key in overlap)
    return dict(baseline_unique_records=len(old), expanded_unique_records=len(new),
                added_records=len(new.keys() - old.keys()), overlapping_identical_records=same,
                overlapping_changed_records=len(overlap) - same,
                baseline_only_records=len(old.keys() - new.keys()),
                combined_unique_records=len(old.keys() | new.keys()))


def summarize_quotes(frame, expected_herbs):
    _prices(frame)
    frame = frame.drop_duplicates(KEY)
    sources = {}
    for source, group in frame.groupby("source", sort=True):
        herbs = sorted(group.herb.unique())
        sources[source] = dict(rows=len(group), herbs=herbs, herb_count=len(herbs),
                               missing_herbs=[h for h in expected_herbs if h not in herbs],
                               unexpected_herbs=[h for h in herbs if h not in expected_herbs],
                               series=int(group.series_id.nunique()),
                               frequency_rows={str(k): int(v) for k, v in group.frequency.value_counts().items()},
                               start=group.quote_date.min(), end=group.quote_date.max(),
                               markets=sorted(v for v in group.market.unique() if v))
    return dict(rows=len(frame), herbs=sorted(frame.herb.unique()),
                series=int(frame.series_id.nunique()), sources=sources)


def coverage_rows(frame, end):
    """Keep daily gaps and monthly periods distinct, with actual change counts."""
    for sid, group in frame.groupby("series_id", sort=True):
        group = group.sort_values("quote_date")
        first = group.iloc[0]
        dates = pd.to_datetime(group.quote_date)
        steps = (dates.diff().eq(pd.Timedelta(days=1)) if first.frequency == "daily" else
                 dates.dt.to_period("M").astype("int64").diff().eq(1))
        prices = group.price.map(Decimal)
        yield dict(source=first.source, herb=first.herb, series_id=sid, market=first.market,
                   origin=first.origin, specification=first.specification, frequency=first.frequency,
                   rows=len(group), start=group.quote_date.min(), end=group.quote_date.max(),
                   adjacent_period_pairs=int(steps.sum()), price_changes=int((prices.ne(prices.shift()) & steps).sum()),
                   incomplete_current_month=bool(first.frequency == "monthly" and group.quote_date.max()[:7] == end[:7]),
                   **{f"rows_{year}": int(dates.dt.year.eq(year).sum()) for year in range(2020, date.fromisoformat(end).year + 1)})


def audit_batches(directories, baseline_dir, expected_herbs, output_dir):
    baseline, baseline_manifest = load_verified_batch(baseline_dir)
    inputs, frames = [], []
    for directory in directories:
        root = Path(directory).resolve()
        frame, manifest = load_verified_batch(root)
        if manifest["status"] not in {"complete", "partial"}:
            raise ValueError("unfinished or blocked batch cannot be a final expansion input")
        inputs.append(dict(path=str(root), run_id=manifest["run_id"], status=manifest["status"],
                           manifest_sha256=digest((root / "manifest.json").read_bytes()),
                           artifact_hashes_verified=len(manifest["artifacts"])))
        frames.append(frame.assign(input_batch=manifest["run_id"]))
    if not frames:
        raise ValueError("at least one expanded collection is required")
    original = pd.concat(frames, ignore_index=True)
    frame, quarantined = quarantine_conflicts(original)
    result = dict(checked_at=datetime.now(timezone.utc).isoformat(), inputs=inputs,
                  baseline_run_id=baseline_manifest["run_id"], expected_herbs=list(expected_herbs),
                  expanded=summarize_quotes(frame, expected_herbs), increment=compare_quotes(baseline, frame))
    result["expanded_input_rows_before_deduplication"] = len(original)
    result["quarantined_conflict_keys"] = len(quarantined[KEY].drop_duplicates())
    result["quarantined_conflict_evidence_rows"] = len(quarantined)
    result["all_sources_thirty_herbs"] = (len(expected_herbs) == len(set(expected_herbs)) == 30
                                          and set(result["expanded"]["sources"]) == {"yt1998", "kmzyw"}
                                          and all(not s["missing_herbs"] and not s["unexpected_herbs"]
                                                  for s in result["expanded"]["sources"].values()))
    end = max(original.quote_date)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    quarantined.to_csv(output / "cross_batch_conflicts.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(coverage_rows(frame.drop_duplicates(KEY), end)).to_csv(output / "series_coverage.csv", index=False, encoding="utf-8-sig")
    old, new = _prices(baseline), _prices(frame)
    changes = [dict(source=k[0], series_id=k[1], quote_date=k[2], baseline_price=str(old[k]), expanded_price=str(new[k]))
               for k in sorted(old.keys() & new.keys()) if old[k] != new[k]]
    pd.DataFrame(changes, columns=[*KEY, "baseline_price", "expanded_price"]).to_csv(output / "overlapping_changes.csv", index=False, encoding="utf-8-sig")
    result["artifacts"] = {p.name: digest(p.read_bytes()) for p in output.iterdir() if p.is_file()}
    write_json(output / "summary.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description="复核扩量批次的唯一记录、覆盖与历史变更")
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--baseline", type=Path, default=Path("data/multisource/20261029T043300928765Z"))
    parser.add_argument("--catalog", type=Path, default=Path("config/multisource/catalog.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    herbs = list(json.loads(args.catalog.read_text(encoding="utf-8-sig"))["yt_pages"])
    result = audit_batches(args.directories, args.baseline, herbs, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
