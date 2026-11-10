"""Collect distinct series discovered on verified public variety pages."""

from __future__ import annotations

import html
import re
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd

from herb_price_pipeline.code_identity import source_tree_sha256
from .client import PublicClient, StopCollection
from .collector import KM, YT, _series_quality, write_json
from .discovery import km_price_links
from .parsers import IDENTITY_FIELDS, KM_MARKETS, km_identity, parse_km, parse_yt, yt_identity
from .storage import COLUMNS, digest, load_verified_batch


def _explicit_empty(payload, source):
    if not isinstance(payload, dict):
        return False
    known = {"暂无数据", "没有数据", "暂无此药材数据！"}
    if source == "yt1998":
        message = payload.get("msg")
        return payload.get("state") == "no" and isinstance(message, str) and message in known
    if payload.get("success") in (False, "false"):
        messages = [payload[key] for key in ("msg", "message", "error")
                    if payload.get(key) not in (None, "", False)]
        return not messages or all(isinstance(message, str) and message in known for message in messages)
    return payload.get("success") in (True, "true") and payload.get("rows") == []


class _Run:
    def __init__(self, destination, herbs, sources, start, end, client):
        self.destination, self.herbs, self.sources = destination, herbs, sources
        self.start, self.end, self.client = start, end, client
        self.output, self.quality, self.candidates, self.errors = [], [], [], []
        self.seen_series = set()
        self.manifest = dict(schema="herb-price-multisource", schema_version=1,
                             run_id=destination.name, status="running", requested_herbs=herbs,
                             requested_sources=list(sources),
                             requested_range=dict(start=start.isoformat(), end=end.isoformat()),
                             source_tree_sha256=source_tree_sha256(), series=[], requests=[], request_failures=[],
                             artifacts={}, output_file="prices.csv")
        if getattr(client, "replay_parents", None):
            self.manifest["replay_parents"] = client.replay_parents

    def candidate(self, source, herb, page_url, discovered_from):
        candidate = dict(source=source, herb=herb, page_url=page_url,
                         discovered_from=discovered_from, status="pending", reason="")
        self.candidates.append(candidate)
        return candidate

    def failure(self, candidate, exc):
        candidate.update(status="error", reason=str(exc)[:250], error_type=type(exc).__name__)
        self.errors.append(dict(candidate))

    def save_response(self, label, response, instant, params, depth, referer):
        relative = f"raw/{len(self.manifest['requests']) + 1:05d}" + (".json" if params is not None else ".html")
        (self.destination / relative).write_bytes(response.content)
        entry = dict(label=label, url=str(response.request.url), method=response.request.method,
                     params=params, encode_uri_depth=depth, referer=referer,
                     fetched_at=response.extensions.get("original_fetched_at", instant),
                     http_status=response.status_code, raw_path=relative,
                     sha256=digest(response.content), bytes=len(response.content))
        if "replayed_from" in response.extensions:
            entry.update(replayed_from=response.extensions["replayed_from"], replayed_at=instant)
        if response.headers.get("Location"):
            entry["redirect_location"] = response.headers["Location"]
        self.manifest["requests"].append(entry)
        self.manifest["artifacts"][relative] = entry["sha256"]
        write_json(self.destination / "manifest.json", self.manifest)
        return response, entry

    def request(self, label, url, params=None, *, depth=0, referer=None):
        for attempt in (1, 2):
            instant = datetime.now(timezone.utc).isoformat()
            try:
                response = self.client.fetch(url, params, encode_depth=depth, referer=referer)
            except (httpx.TimeoutException, httpx.RemoteProtocolError) as exc:
                self.manifest["request_failures"].append(dict(label=label, url=url, params=params,
                    encode_uri_depth=depth, referer=referer, attempt=attempt,
                    failed_at=datetime.now(timezone.utc).isoformat(), error_type=type(exc).__name__,
                    reason=str(exc)[:250]))
                write_json(self.destination / "manifest.json", self.manifest)
                if attempt == 2:
                    raise
                continue
            except (StopCollection, httpx.HTTPStatusError) as exc:
                response = exc.response
                if response is not None:
                    for intermediate in response.history:
                        self.save_response(label + "-redirect", intermediate, instant, params, depth, referer)
                    self.save_response(label + "-error", response, instant, params, depth, referer)
                raise
            for intermediate in response.history:
                self.save_response(label + "-redirect", intermediate, instant, params, depth, referer)
            return self.save_response(label, response, instant, params, depth, referer)

    def collect_series(self, candidate, identity, page_entry, url, params, depth=0):
        candidate.update(series_id=identity["series_id"], identity_evidence=page_entry["raw_path"])
        if identity["series_id"] in self.seen_series:
            candidate.update(status="duplicate", reason="verified series identity already processed")
            return
        self.seen_series.add(identity["series_id"])
        response, entry = self.request(identity["source"] + ":" + identity["herb"] + ":" + identity["frequency"],
                                       url, params, depth=depth, referer=page_entry["url"])
        candidate.update(raw_path=entry["raw_path"], raw_sha256=entry["sha256"])
        payload = response.json()
        if _explicit_empty(payload, identity["source"]):
            candidate.update(status="empty", reason="source returned no quote series", rows=0)
            return
        parser = parse_yt if identity["source"] == "yt1998" else parse_km
        rows, parsed = parser(payload, identity, self.start, self.end)
        candidate.update(rows=len(rows), start=rows[0]["quote_date"] if rows else None,
                         end=rows[-1]["quote_date"] if rows else None, **parsed)
        if not rows:
            candidate.update(status="empty", reason="no valid non-conflicting quotes in requested range")
            return
        identity.update(identity_evidence=page_entry["raw_path"], page_url=page_entry["url"],
                        raw_path=entry["raw_path"], raw_sha256=entry["sha256"])
        self.manifest["series"].append(identity)
        self.quality.append(_series_quality(identity, rows, parsed, self.start, self.end))
        for row in rows:
            self.output.append(dict(**{k: identity[k] for k in (*IDENTITY_FIELDS, "series_id")}, **row,
                                    unit_status="known" if identity["unit"] else "unknown",
                                    availability_status="unknown", known_from="", fetched_at=entry["fetched_at"],
                                    raw_path=entry["raw_path"], raw_sha256=entry["sha256"]))
        candidate.update(status="collected", reason="verified public series saved")

    def yt(self, herb, pages):
        from .parsers import yt_selected_identity

        page = pages.get(herb)
        candidate = self.candidate("yt1998", herb, page, "verified variety catalogue")
        try:
            if not isinstance(page, str) or not re.fullmatch(r"https://www\.yt1998\.com/pzxq\d+\.html", page):
                raise ValueError("missing verified YT public variety URL")
            response, entry = self.request("yt1998:" + herb + ":identity", page)
            identity = yt_identity(response.text, herb)
            candidate.update(status="discovered", reason="verified public variety page", identity_evidence=entry["raw_path"])
        except (ValueError, httpx.HTTPError, KeyError) as exc:
            self.failure(candidate, exc)
            return
        base_params = dict(ycnam=identity.get("source_herb", herb), market="1")
        origins = self.yt_options(herb, "chandi", "getHistoryChandi.do", base_params, entry)
        if origins is None:
            return
        for origin in origins[0]:
            specs = self.yt_options(herb, "guige", "getHistoryGuige.do", dict(**base_params, chandi=origin), entry)
            if specs is None:
                continue
            for specification in specs[0]:
                candidate = self.candidate("yt1998", herb, page, specs[2]["raw_path"])
                candidate.update(origin=origin, specification=specification)
                try:
                    selected = yt_selected_identity(response.text, herb, origin, specification, origins[1], specs[1])
                    selected["selection_evidence"] = dict(origins=origins[2]["raw_path"], specifications=specs[2]["raw_path"])
                    params = dict(**base_params, guige=specification, chandi=origin)
                    self.collect_series(candidate, selected, entry, YT + "/price/historyPriceQ!getHistoryPrice.do", params)
                except (ValueError, httpx.HTTPError, KeyError) as exc:
                    self.failure(candidate, exc)

    def yt_options(self, herb, field, endpoint, params, page_entry):
        url = YT + "/price/historyPriceQ!" + endpoint
        candidate = self.candidate("yt1998", herb, url, page_entry["raw_path"])
        try:
            response, entry = self.request("yt1998:" + herb + ":" + field, url, params, referer=page_entry["url"])
            candidate.update(raw_path=entry["raw_path"], raw_sha256=entry["sha256"])
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("state") != "ok" or not isinstance(payload.get("data"), list):
                raise ValueError("YT public catalogue response not successful")
            if any(not isinstance(row, dict) or not isinstance(row.get(field), str)
                   or not row[field] or row[field] != row[field].strip() for row in payload["data"]):
                raise ValueError("YT public catalogue option malformed")
            options = list(dict.fromkeys(row[field] for row in payload["data"]))
            candidate.update(status="discovered" if options else "empty", rows=len(options),
                             reason="public options returned" if options else "no public options returned")
            return options, payload, entry
        except (ValueError, httpx.HTTPError, KeyError) as exc:
            self.failure(candidate, exc)
            return None

    def km(self, herb):
        lookup = self.candidate("kmzyw", herb, KM + "/jiage/resouces/jsp/data.jsp", "public catalogue lookup")
        try:
            response, entry = self.request("kmzyw:" + herb + ":lookup", lookup["page_url"], dict(name=herb), depth=1)
            payload = response.json()
            lookup["raw_path"] = entry["raw_path"]
            if _explicit_empty(payload, "kmzyw"):
                lookup.update(status="empty", reason="no public catalogue identity", rows=0)
                return
            if not isinstance(payload, dict) or payload.get("success") not in (True, "true") or not isinstance(payload.get("rows"), list):
                raise ValueError("KM lookup did not return public catalogue")
            exact = [row for row in payload["rows"] if isinstance(row, dict)
                     and html.unescape(re.sub(r"<[^>]+>", "", str(row.get("name", "")))) == herb]
            if len(exact) != 1 or not re.fullmatch(r"\d{4}-\d{4}", str(exact[0].get("id", ""))):
                raise ValueError("KM catalogue identity ambiguous or absent")
            lookup.update(status="discovered", reason="exact public catalogue identity", code=exact[0]["id"])
        except (ValueError, httpx.HTTPError, KeyError) as exc:
            self.failure(lookup, exc)
            return
        queue = deque([(KM + "/jiage/history_price_" + exact[0]["id"] + ".html", entry["raw_path"])])
        seen_urls = set()
        while queue:
            page, discovered_from = queue.popleft()
            if page in seen_urls:
                continue
            seen_urls.add(page)
            candidate = self.candidate("kmzyw", herb, page, discovered_from)
            try:
                response, entry = self.request("kmzyw:" + herb + ":identity", page)
                seen_urls.add(entry["url"])
                frequency = "monthly" if "/month_price_" in page else "daily"
                identity = km_identity(response.text, herb, frequency)
                for path in km_price_links(response.text, herb):
                    if KM + path not in seen_urls:
                        queue.append((KM + path, entry["raw_path"]))
                params = dict(name=herb, standard=identity["specification"], origin=identity["origin"])
                if frequency == "daily":
                    params["site"] = next(site for site, market in KM_MARKETS.items() if market == identity["market"])
                endpoint = "price_history_list.jsp" if frequency == "monthly" else "price_history_todaylist.jsp"
                self.collect_series(candidate, identity, entry, KM + "/jiage/resouces/jsp/" + endpoint,
                                    params, depth=2 if frequency == "monthly" else 1)
            except (ValueError, httpx.HTTPError, KeyError) as exc:
                self.failure(candidate, exc)

    def checkpoint(self):
        coverage = {}
        for source in self.sources:
            observed = {s["herb"] for s in self.manifest["series"] if s["source"] == source}
            coverage[source] = dict(observed_herbs=[h for h in self.herbs if h in observed],
                                    missing_herbs=[h for h in self.herbs if h not in observed])
        summary = dict(status=self.manifest["status"], rows=len(self.output), series=self.quality,
                       coverage=coverage, errors=self.errors, requested_range=self.manifest["requested_range"],
                       full_requested_range_covered=bool(self.quality) and not any(c["missing_herbs"] for c in coverage.values())
                       and all(all(y["missing"] == 0 for y in s["years"].values()) for s in self.quality),
                       limitations=["历史实际发布时间及修订版本未知，known_from 为空。", "日/月频分开；月价不能展开为日价。",
                                    "来源、规格和单位未经可比性核验不得拼接或相减。", "药通网仅采集公开接口实际列出的亳州产地品规。"])
        pd.DataFrame(self.output, columns=COLUMNS).to_csv(self.destination / "prices.csv", index=False, encoding="utf-8-sig")
        write_json(self.destination / "quality.json", summary)
        write_json(self.destination / "series.json", dict(series=self.manifest["series"]))
        write_json(self.destination / "candidates.json", dict(candidates=self.candidates))
        for name in ("prices.csv", "quality.json", "series.json", "candidates.json"):
            self.manifest["artifacts"][name] = digest((self.destination / name).read_bytes())
        write_json(self.destination / "manifest.json", self.manifest)
        return coverage


def collect_expanded(herbs, *, yt_pages, output_root=Path("data/multisource"), start_date=date(2020, 1, 1),
                     end_date=None, sources=("yt1998", "kmzyw"), client=None, progress=print):
    """Collect public page-declared candidates, preserving an independent schema-1 batch."""
    today = datetime.now(timezone(timedelta(hours=8))).date()
    end_date = today if end_date is None else end_date
    if (not isinstance(herbs, (list, tuple)) or not 1 <= len(herbs) <= 30
            or any(not isinstance(h, str) or not h or h != h.strip() for h in herbs)
            or len(set(herbs)) != len(herbs)):
        raise ValueError("herbs must contain 1 to 30 unique names")
    if (not isinstance(sources, (list, tuple)) or not sources
            or any(s not in ("yt1998", "kmzyw") for s in sources) or len(set(sources)) != len(sources)):
        raise ValueError("invalid source selection")
    if type(start_date) is not date or type(end_date) is not date or not start_date <= end_date <= today:
        raise ValueError("invalid or future collection date range")
    if not isinstance(yt_pages, dict):
        raise ValueError("yt_pages must map herb names to verified public URLs")
    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination.mkdir(exist_ok=False)
    (destination / "raw").mkdir()
    owned = client is None
    client = PublicClient() if owned else client
    run = _Run(destination, list(herbs), sources, start_date, end_date, client)
    try:
        run.checkpoint()
        for source in sources:
            run.request(source + "-robots", (YT if source == "yt1998" else KM) + "/robots.txt")
        for herb in herbs:
            for source in sources:
                (run.yt(herb, yt_pages) if source == "yt1998" else run.km(herb))
                progress(f"{source} {herb}: 候选结果已记录", flush=True)
            run.checkpoint()
        coverage = run.checkpoint()
        run.manifest["status"] = "complete" if not run.errors and all(not c["missing_herbs"] for c in coverage.values()) else "partial"
    except StopCollection as exc:
        run.manifest["status"] = "blocked"
        if run.candidates and run.candidates[-1]["status"] == "pending":
            run.candidates[-1].update(status="blocked", reason=str(exc))
        run.errors.append(dict(error_type="StopCollection", reason=str(exc)))
    except BaseException as exc:
        run.manifest["status"] = "failed"
        if run.candidates and run.candidates[-1]["status"] == "pending":
            run.failure(run.candidates[-1], exc)
        else:
            run.errors.append(dict(error_type=type(exc).__name__, reason="collection interrupted before completion"))
        raise
    finally:
        try:
            run.checkpoint()
        finally:
            if owned:
                client.__exit__()
    load_verified_batch(destination)
    return destination
