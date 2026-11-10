"""Collect and import the current website catalogue without retraining models."""

import argparse
import json
from datetime import date
from pathlib import Path

from herb_price_pipeline.daily_market import run_daily_update


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True, help="Existing working SQLite database; archives are rejected")
    parser.add_argument("--config", type=Path, help="Optional verified subset; default is every enabled database series")
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--state-root", type=Path)
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--day", type=date.fromisoformat, help="Local checkpoint date (YYYY-MM-DD); defaults to Asia/Taipei today")
    parser.add_argument("--start-year", type=int, help="Defaults to the previous calendar year")
    parser.add_argument("--end-year", type=int, help="Defaults to the current calendar year")
    parser.add_argument("--min-interval-seconds", type=float, default=3, help="Minimum delay between series, at least 3 seconds")
    parser.add_argument("--force", action="store_true", help="Fetch again even if today's series are complete")
    args = parser.parse_args(argv)
    def progress(event):
        print(json.dumps(event, ensure_ascii=False), flush=True)
    result = run_daily_update(database=args.database, config_path=args.config,
                              data_root=args.data_root, state_root=args.state_root, project_root=args.project_root,
                              day=args.day, start_year=args.start_year, end_year=args.end_year,
                              min_interval_seconds=args.min_interval_seconds, force=args.force, progress=progress)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
