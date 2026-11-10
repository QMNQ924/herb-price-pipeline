"""Build a daily comparison from complete four-market Maidong captures."""

import csv
import hashlib
import io
import json
from datetime import date, datetime
from decimal import Decimal

from collect_anguo_quote_snapshots import DATA, MARKET_TZ, ROOT
from herb_price_pipeline.storage import _atomic_write


MARKETS = ("安国药市", "亳州药市", "荷花池药市", "玉林药市")
FIELDS = ("day", "run_id", "market", "price", "source_display_date", "observed_at",
          "previous_complete_day", "previous_price", "price_change", "missing_days_before",
          "markets_changed_on_day", "status")


def maidong_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [row for row in csv.DictReader(stream) if row["herb"] == "麦冬"]


def collect_days(data_root):
    complete = {}
    skipped = {}
    batches = sorted((data_root / "processed").glob("*/maidong_peer_snapshot.csv"))
    for peer_file in batches:
        directory = peer_file.parent
        main_file = directory / "snapshot.csv"
        if not main_file.is_file():
            skipped[directory.name] = "missing_anguo_snapshot"
            continue
        rows = maidong_rows(main_file) + maidong_rows(peer_file)
        if len(rows) != len(MARKETS) or {r["market"] for r in rows} != set(MARKETS) or any(
            r["status"] != "success" or (r["origin"], r["specification"]) != ("四川", "统") for r in rows
        ):
            skipped[directory.name] = "incomplete_four_market_batch"
            continue
        dates = {date.fromisoformat(row["observation_date_local"]) for row in rows}
        if len(dates) != 1:
            skipped[directory.name] = "batch_spans_local_midnight"
            continue
        day = dates.pop()
        finished_at = None
        for row in rows:
            instant = datetime.fromisoformat(row["observed_at"])
            if instant.utcoffset() is None or instant.astimezone(MARKET_TZ).date() != day:
                raise ValueError(f"inconsistent observation date in {directory.name}")
            finished_at = instant if finished_at is None else max(finished_at, instant)
            raw = (ROOT / row["raw_path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row["raw_sha256"]:
                raise ValueError(f"raw hash mismatch in {directory.name}")
            quote = json.loads(raw, parse_float=Decimal)["data"]["TodayPriceInfo"]
            price = Decimal(row["source_display_price"])
            if (not price.is_finite() or price <= 0 or price != Decimal(str(quote["DayPrice"]))
                    or row["source_display_date"] != quote["Date"]
                    or quote["MName"] != "麦冬" or quote["MArea"] != row["market"]
                    or " ".join(quote["MSpec"].split()) != "统 四川"):
                raise ValueError(f"raw quote mismatch in {directory.name}")
            row["source_display_price"] = price
            row["run_id"] = directory.name
        # A day is represented by the earliest complete four-market capture.
        candidate = (finished_at, directory.name)
        if day in complete and complete[day][0] <= candidate:
            skipped[directory.name] = "later_complete_capture_on_same_day"
            continue
        if day in complete:
            skipped[complete[day][0][1]] = "later_complete_capture_on_same_day"
        complete[day] = (candidate, {row["market"]: row for row in rows})
    return {day: record[1] for day, record in complete.items()}, skipped


def build_timeline(daily):
    days = sorted(daily)
    first_change = dict.fromkeys(MARKETS)
    rows = []
    missing_days = change_count = multi_market_days = 0
    for index, day in enumerate(days):
        previous_day = days[index - 1] if index else None
        previous = daily[previous_day] if previous_day is not None else None
        gap = (day - previous_day).days - 1 if previous_day is not None else 0
        missing_days += gap
        changes = {m: daily[day][m]["source_display_price"] - previous[m]["source_display_price"]
                   for m in MARKETS} if previous is not None else {}
        changed_today = sum(value != 0 for value in changes.values())
        change_count += changed_today
        multi_market_days += int(changed_today > 1)
        for market in MARKETS:
            record = daily[day][market]
            change = changes.get(market)
            if previous is None:
                status = "baseline"
            elif change == 0:
                status = "same_price_after_gap" if gap else "same_price"
            else:
                status = "changed_after_gap" if gap else "changed"
                if first_change[market] is None:
                    first_change[market] = day.isoformat()
            rows.append(dict(day=day.isoformat(), run_id=record.get("run_id"), market=market,
                             price=record["source_display_price"], source_display_date=record.get("source_display_date"),
                             observed_at=record.get("observed_at"),
                             previous_complete_day=previous_day.isoformat() if previous_day else None,
                             previous_price=previous[market]["source_display_price"] if previous else None,
                             price_change=change, missing_days_before=gap,
                             markets_changed_on_day=changed_today, status=status))
    return rows, dict(complete_days=len(days), comparable_day_pairs=max(0, len(days) - 1),
                      first_complete_day=days[0].isoformat() if days else None,
                      last_complete_day=days[-1].isoformat() if days else None,
                      missing_days_between_complete_observations=missing_days,
                      changed_market_observations=change_count, days_with_multiple_markets_changing=multi_market_days,
                      first_observed_change_by_market=first_change)


def main():
    daily, skipped = collect_days(DATA)
    rows, summary = build_timeline(daily)
    directory = DATA / "reports" / "maidong_timeline"
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    contents = stream.getvalue().encode("utf-8-sig")
    _atomic_write(directory / "daily_timeline.csv", contents)
    summary.update(skipped_batches=skipped, timeline_sha256=hashlib.sha256(contents).hexdigest(),
                   interpretation="Observed dates only. Same-day changes are not ordered. Gaps bound an interval, not an exact change day.")
    output = _atomic_write(directory / "summary.json", (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(output)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
