from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from .collector import collect_batch
from .storage import load_verified_batch


def main(argv=None):
    parser = argparse.ArgumentParser(description="多来源历史价格独立采集与证据验证")
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect")
    collect.add_argument("--catalog", type=Path, default=Path("config/multisource/catalog.json"))
    collect.add_argument("--herbs", help="逗号分隔；默认目录中的全部药材")
    collect.add_argument("--start-date", type=date.fromisoformat, default=date(2020, 1, 1))
    collect.add_argument("--end-date", type=date.fromisoformat)
    collect.add_argument("--output-root", type=Path, default=Path("data/multisource"))
    verify = commands.add_parser("verify")
    verify.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.command == "verify":
        frame, manifest = load_verified_batch(args.directory)
        print(json.dumps(dict(rows=len(frame), series=frame.series_id.nunique(), status=manifest.get("status")), ensure_ascii=False))
        return 0
    catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    herbs = args.herbs.split(",") if args.herbs else list(catalog["yt_pages"])
    result = collect_batch(herbs, yt_pages=catalog["yt_pages"], output_root=args.output_root,
                           start_date=args.start_date, end_date=args.end_date)
    manifest = json.loads((result / "manifest.json").read_text(encoding="utf-8"))
    print(json.dumps(dict(directory=str(result), status=manifest["status"]), ensure_ascii=False))
    return 0 if manifest["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
