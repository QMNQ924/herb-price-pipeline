from __future__ import annotations

import calendar
import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from .client import PublicClient, StopCollection
from .parsers import km_identity, parse_km, parse_yt, yt_identity
from .storage import COLUMNS, digest, load_verified_batch


YT = "https://www.yt1998.com"
KM = "https://www.kmzyw.com.cn"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def _series_quality(identity, rows, parsed, start, end):
    frame = pd.DataFrame(rows, columns=["quote_date", "price"])
    dates = pd.to_datetime(frame.quote_date)
    prices = pd.to_numeric(frame.price)
    consecutive = (dates.diff().eq(pd.Timedelta(days=1)) if identity["frequency"] == "daily"
                   else dates.dt.to_period("M").astype("int64").diff().eq(1))
    changed = prices.diff().ne(0) & consecutive
    same = prices.diff().eq(0) & consecutive
    streak = longest = 1 if len(frame) else 0
    for equal in same.iloc[1:]:
        streak = streak + 1 if equal else 1
        longest = max(longest, streak)
    years = {}
    for year in range(start.year, end.year + 1):
        lower, upper = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        observed = dates.dt.year.eq(year)
        if identity["frequency"] == "daily":
            expected = (upper - lower).days + 1
        else:
            expected = sum(lower <= date(year, m, 1) <= upper for m in range(1, 13))
        years[str(year)] = dict(observed=int(observed.sum()), expected=expected,
                                missing=expected - int(observed.sum()))
    return dict(series_id=identity["series_id"], **{k: identity[k] for k in ("source", "herb", "market", "origin", "specification", "frequency", "unit")},
                **parsed, rows=len(rows), start=rows[0]["quote_date"] if rows else None,
                end=rows[-1]["quote_date"] if rows else None, years=years,
                adjacent_day_pairs=int(consecutive.sum()) if identity["frequency"] == "daily" else None,
                adjacent_period_pairs=int(consecutive.sum()), price_changes=int(changed.sum()),
                same_price_pct=100 * int(same.sum()) / int(consecutive.sum()) if consecutive.any() else None,
                longest_constant_calendar_days=longest if identity["frequency"] == "daily" else None,
                availability_status="unknown", historical_publication_time_verified=False,
                incomplete_current_month=identity["frequency"] == "monthly" and bool(len(rows)) and rows[-1]["quote_date"][:7] == end.isoformat()[:7])


def collect_batch(herbs, *, yt_pages, output_root=Path("data/multisource"), start_date=date(2020, 1, 1),
                  end_date=None, sources=("yt1998", "kmzyw"), client=None, progress=print):
    """Discover identities and collect only the history declared by public pages."""
    end_date = end_date or datetime.now(timezone(timedelta(hours=8))).date()
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if not herbs or len(set(herbs)) != len(herbs) or any(not isinstance(h, str) or not h or h != h.strip() for h in herbs):
        raise ValueError("herbs must be a nonempty unique list of names")
    if not sources or not set(sources) <= {"yt1998", "kmzyw"} or len(set(sources)) != len(sources):
        raise ValueError("invalid source selection")
    if start_date > end_date or end_date > today:
        raise ValueError("invalid or future collection date range")
    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = root / run_id
    destination.mkdir(exist_ok=False)
    (destination / "raw").mkdir()
    manifest = dict(schema="herb-price-multisource", schema_version=1, run_id=run_id, status="running",
                    requested_range=dict(start=start_date.isoformat(), end=end_date.isoformat()), requested_herbs=list(herbs),
                    source_tree_sha256=source_tree_sha256(), series=[], requests=[], artifacts={}, output_file="prices.csv")
    quality, output, errors = [], [], []
    owned = client is None
    client = client or PublicClient()

    def request(label, url, params=None, *, depth=0, referer=None):
        instant = datetime.now(timezone.utc).isoformat()
        try:
            response = client.fetch(url, params, encode_depth=depth, referer=referer)
        except StopCollection as exc:
            if exc.response is not None:
                for intermediate in exc.response.history:
                    save_response(label + "-canonical-redirect", intermediate, instant, params, depth, referer)
                save_response(label + "-blocked", exc.response, instant, params, depth, referer)
            raise
        except httpx.HTTPStatusError as exc:
            save_response(label + "-http-error", exc.response, instant, params, depth, referer)
            raise
        for intermediate in response.history:
            save_response(label + "-canonical-redirect", intermediate, instant, params, depth, referer)
        return save_response(label, response, instant, params, depth, referer)

    def save_response(label, response, instant, params, depth, referer):
        suffix = ".json" if params is not None else ".html"
        relative = f"raw/{len(manifest['requests']) + 1:04d}{suffix}"
        path = destination / relative
        path.write_bytes(response.content)
        sha = digest(response.content)
        entry = dict(label=label, url=str(response.request.url), method=response.request.method, params=params,
                     encode_uri_depth=depth, referer=referer, fetched_at=instant, http_status=response.status_code,
                     raw_path=relative, sha256=sha, bytes=len(response.content))
        if response.headers.get("Location"):
            entry["redirect_location"] = response.headers["Location"]
        manifest["requests"].append(entry)
        manifest["artifacts"][relative] = sha
        return response, entry

    def save_series(identity, response, evidence, page_entry):
        parser = parse_yt if identity["source"] == "yt1998" else parse_km
        rows, parsed = parser(response.json(), identity, start_date, end_date)
        identity.update(identity_evidence=page_entry["raw_path"], page_url=page_entry["url"],
                        raw_path=evidence["raw_path"], raw_sha256=evidence["sha256"])
        manifest["series"].append(identity)
        quality.append(_series_quality(identity, rows, parsed, start_date, end_date))
        for row in rows:
            output.append(dict(**{k: identity[k] for k in ("source", "series_id", "herb", "market", "origin", "specification", "frequency", "unit", "quote_type")},
                               **row, unit_status="known" if identity["unit"] else "unknown", availability_status="unknown", known_from="",
                               fetched_at=evidence["fetched_at"], raw_path=evidence["raw_path"], raw_sha256=evidence["sha256"]))

    try:
        for source in sources:
            request(source + "-robots", (YT if source == "yt1998" else KM) + "/robots.txt")
        for herb in herbs:
            for source in sources:
                try:
                    if source == "yt1998":
                        page = yt_pages.get(herb)
                        if not page or not re.fullmatch(r"https://www\.yt1998\.com/pzxq\d+\.html", page):
                            raise ValueError("missing verified YT public variety URL")
                        response, page_entry = request(source + ":" + herb + ":identity", page)
                        identity = yt_identity(response.text, herb)
                        params = dict(ycnam=identity.get("source_herb", herb), guige=identity["specification"], chandi=identity["origin"], market="1")
                        response, entry = request(source + ":" + herb + ":daily", YT + "/price/historyPriceQ!getHistoryPrice.do", params, referer=page)
                        save_series(identity, response, entry, page_entry)
                    else:
                        response, _ = request(source + ":" + herb + ":lookup", KM + "/jiage/resouces/jsp/data.jsp", dict(name=herb), depth=1)
                        payload = response.json()
                        if payload.get("success") != "true" or not isinstance(payload.get("rows"), list):
                            raise ValueError("KM lookup did not return public catalogue")
                        candidates = [r for r in payload["rows"] if isinstance(r, dict) and html.unescape(re.sub(r"<[^>]+>", "", str(r.get("name", "")))) == herb]
                        if len(candidates) != 1 or not re.fullmatch(r"\d{4}-\d{4}", str(candidates[0].get("id", ""))):
                            raise ValueError("KM catalogue identity ambiguous or absent")
                        code = candidates[0]["id"]
                        page = KM + "/jiage/history_price_" + code + ".html"
                        response, page_entry = request(source + ":" + herb + ":identity", page)
                        daily = km_identity(response.text, herb)
                        params = dict(name=herb, standard=daily["specification"], origin=daily["origin"], site="亳州")
                        response, entry = request(source + ":" + herb + ":daily", KM + "/jiage/resouces/jsp/price_history_todaylist.jsp", params, depth=1, referer=page)
                        save_series(daily, response, entry, page_entry)
                        month_page = KM + "/jiage/month_price_" + code + ".html"
                        response, month_entry = request(source + ":" + herb + ":monthly-identity", month_page)
                        monthly = km_identity(response.text, herb, "monthly")
                        params = dict(name=herb, standard=monthly["specification"], origin=monthly["origin"])
                        response, entry = request(source + ":" + herb + ":monthly", KM + "/jiage/resouces/jsp/price_history_list.jsp", params, depth=2, referer=month_page)
                        save_series(monthly, response, entry, month_entry)
                    progress(f"{source} {herb}: 已保存公开序列", flush=True)
                except (ValueError, httpx.HTTPError, KeyError) as exc:
                    errors.append(dict(source=source, herb=herb, error_type=type(exc).__name__, reason=str(exc)[:250]))
                    progress(f"{source} {herb}: 失败，见质量报告", flush=True)
        manifest["status"] = "complete" if not errors else "partial"
    except StopCollection as exc:
        manifest["status"] = "blocked"
        errors.append(dict(error_type="StopCollection", reason=str(exc)))
    except BaseException as exc:
        manifest["status"] = "failed"
        errors.append(dict(error_type=type(exc).__name__, reason="collection interrupted before completion"))
        raise
    finally:
        if owned:
            client.__exit__()
        pd.DataFrame(output, columns=COLUMNS).to_csv(destination / "prices.csv", index=False, encoding="utf-8-sig")
        summary = dict(status=manifest["status"], rows=len(output), series=quality, errors=errors,
                       requested_range=manifest["requested_range"],
                       full_requested_range_covered=bool(quality) and all(all(y["missing"] == 0 for y in s["years"].values()) for s in quality),
                       limitations=["历史实际发布时间及修订版本未知，known_from 为空。", "日/月频分开；月价不能展开为日价。", "来源、规格和单位未经可比性核验不得拼接或相减。"])
        write_json(destination / "quality.json", summary)
        write_json(destination / "series.json", dict(series=manifest["series"]))
        for name in ("prices.csv", "quality.json", "series.json"):
            manifest["artifacts"][name] = digest((destination / name).read_bytes())
        write_json(destination / "manifest.json", manifest)
    load_verified_batch(destination)
    return destination
