"""Collect the approved thirty-herb public catalogue in independent batches."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path


def main():
    from herb_price_pipeline.multisource.expansion import collect_expanded
    parser = argparse.ArgumentParser(description="三十药材公开多市场品规扩量采集")
    parser.add_argument("--catalog", type=Path, default=Path("config/multisource/catalog.json"))
    parser.add_argument("--herbs", help="逗号分隔；默认目录全部三十种")
    parser.add_argument("--sources", default="yt1998,kmzyw")
    parser.add_argument("--start-date", type=date.fromisoformat, default=date(2020, 1, 1))
    parser.add_argument("--end-date", type=date.fromisoformat, default=date(2026, 10, 29))
    parser.add_argument("--output-root", type=Path, default=Path("data/multisource_expanded"))
    parser.add_argument("--replay", action="append", type=Path, default=[], help="复用中断批次已核验的成功响应")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    herbs = args.herbs.split(",") if args.herbs else list(catalog["yt_pages"])
    from herb_price_pipeline.multisource.replay_client import ReplayClient
    with ReplayClient(args.replay) as client:
        output = collect_expanded(herbs, yt_pages=catalog["yt_pages"], sources=tuple(args.sources.split(",")),
                                  output_root=args.output_root, start_date=args.start_date, end_date=args.end_date,
                                  client=client)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    print(json.dumps(dict(directory=str(output), status=manifest["status"]), ensure_ascii=False))
    return 0 if manifest["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
