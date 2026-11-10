"""One bounded, independent repair of errors in a verified single-source batch."""
from __future__ import annotations

import json
import re
from collections import deque
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

from .client import PublicClient, StopCollection
from .collector import KM, YT
from .expansion import _Run
from .discovery import km_price_links
from .parsers import KM_MARKETS, km_identity, yt_identity, yt_selected_identity
from .storage import digest, load_verified_batch


_YT_PAGE = re.compile(r"https://www\.yt1998\.com/pzxq\d+\.html")
_KM_PAGE = re.compile(r"https://www\.kmzyw\.com\.cn/jiage/(?:history_price_\d{4}-\d{4}(?:-\d{2})?|month_price_\d{4}-\d{4})\.html")
_YT_CATALOGUES = {YT + "/price/historyPriceQ!" + name for name in ("getHistoryChandi.do", "getHistoryGuige.do")}


def _parent_scope(parent_dir):
    root = Path(parent_dir).resolve()
    snapshot = {name: (root / name).read_bytes() for name in ("manifest.json", "quality.json", "candidates.json")}
    _, parent = load_verified_batch(root)
    if any((root / name).read_bytes() != content for name, content in snapshot.items()):
        raise ValueError("parent changed during verification")
    if parent.get("status") not in ("complete", "partial"):
        raise ValueError("only completed or partial parents can be repaired; blocked parents are rejected")
    if parent.get("repair_attempt", 0):
        raise ValueError("a repair batch cannot be repaired again")
    sources = parent.get("requested_sources")
    if not isinstance(sources, list) or len(sources) != 1 or sources[0] not in ("yt1998", "kmzyw"):
        raise ValueError("repair requires one declared parent source")
    for name in ("quality.json", "candidates.json"):
        if parent["artifacts"].get(name) != digest(snapshot[name]):
            raise ValueError("parent quality and candidates must be hashed artifacts")
    quality = json.loads(snapshot["quality.json"])
    if any(error.get("error_type") == "StopCollection" for error in quality.get("errors", [])):
        raise ValueError("access-controlled parent cannot be repaired")
    candidates = json.loads(snapshot["candidates.json"])["candidates"]
    resolved = {s["series_id"] for s in parent["series"]}
    seen, targets = set(), []
    for candidate in candidates:
        if candidate.get("status") != "error" or candidate.get("series_id") in resolved:
            continue
        if candidate.get("source") != sources[0] or candidate.get("herb") not in parent["requested_herbs"]:
            raise ValueError("candidate differs from parent collection scope")
        key = candidate.get("series_id") or candidate.get("page_url")
        if not isinstance(key, str) or not key:
            raise ValueError("error candidate has no unique series or page identity")
        if key not in seen:
            targets.append(candidate)
            seen.add(key)
    if not targets:
        raise ValueError("parent has no unresolved error candidates")
    return root, parent, snapshot, candidates, targets


def _yt_page(candidate, candidates, requests):
    page = candidate.get("page_url")
    if isinstance(page, str) and _YT_PAGE.fullmatch(page):
        return page
    if page not in _YT_CATALOGUES:
        raise ValueError("YT error candidate URL is not an approved public page or catalogue")
    pages = {c.get("page_url") for c in candidates if c.get("herb") == candidate["herb"]
             and isinstance(c.get("page_url"), str) and _YT_PAGE.fullmatch(c["page_url"])}
    for request in requests:
        if request["raw_path"] == candidate.get("discovered_from") and _YT_PAGE.fullmatch(request.get("url", "")):
            pages.add(request["url"])
    if len(pages) != 1:
        raise ValueError("YT discovery repair requires one evidenced public variety page")
    return pages.pop()


def _km_target(run, original, page, known_pages):
    herb = original["herb"]
    if not hasattr(run, "repair_seen_pages"):
        run.repair_seen_pages = set()
    queue = deque([(page, "verified parent error candidate")])
    while queue:
        current, evidence = queue.popleft()
        if current in run.repair_seen_pages:
            continue
        run.repair_seen_pages.add(current)
        candidate = run.candidate("kmzyw", herb, current, evidence)
        try:
            response, entry = run.request("kmzyw:" + herb + ":repair-identity", current)
            monthly = "/month_price_" in current
            identity = km_identity(response.text, herb, "monthly" if monthly else "daily")
            if current == page and original.get("series_id") and identity["series_id"] != original["series_id"]:
                raise ValueError("fresh KM identity differs from repair target")
            for relative in km_price_links(response.text, herb):
                linked = KM + relative
                if linked not in known_pages and linked not in run.repair_seen_pages:
                    queue.append((linked, entry["raw_path"]))
            params = dict(name=herb, standard=identity["specification"], origin=identity["origin"])
            if not monthly:
                params["site"] = next(site for site, market in KM_MARKETS.items() if market == identity["market"])
            endpoint = "price_history_list.jsp" if monthly else "price_history_todaylist.jsp"
            run.collect_series(candidate, identity, entry, KM + "/jiage/resouces/jsp/" + endpoint,
                               params, depth=2 if monthly else 1)
        except (ValueError, httpx.HTTPError, KeyError) as exc:
            run.failure(candidate, exc)


def _yt_target(run, original, page):
    herb, origin, specification = (original[k] for k in ("herb", "origin", "specification"))
    candidate = run.candidate("yt1998", herb, page, "verified parent error candidate")
    candidate.update(origin=origin, specification=specification)
    response, entry = run.request("yt1998:" + herb + ":repair-identity", page)
    base = yt_identity(response.text, herb)
    params = dict(ycnam=base.get("source_herb", herb), market="1")
    origins = run.yt_options(herb, "chandi", "getHistoryChandi.do", params, entry)
    if origins is None or not origins[0]:
        candidate.update(status="error" if origins is None else "empty", reason="fresh origin catalogue unavailable")
        return
    if origin not in origins[0]:
        raise ValueError("repair origin is no longer publicly listed")
    specs = run.yt_options(herb, "guige", "getHistoryGuige.do", dict(**params, chandi=origin), entry)
    if specs is None or not specs[0]:
        candidate.update(status="error" if specs is None else "empty", reason="fresh specification catalogue unavailable")
        return
    identity = yt_selected_identity(response.text, herb, origin, specification, origins[1], specs[1])
    identity["selection_evidence"] = dict(origins=origins[2]["raw_path"], specifications=specs[2]["raw_path"])
    run.collect_series(candidate, identity, entry, YT + "/price/historyPriceQ!getHistoryPrice.do",
                       dict(**params, chandi=origin, guige=specification))


def repair_candidates(parent_dir, output_root, progress=print):
    """Repair each unresolved candidate once; preserve the verified parent unchanged."""
    parent_root, parent, snapshot, candidates, targets = _parent_scope(parent_dir)
    source = parent["requested_sources"][0]
    known_pages = {c.get("page_url") for c in candidates if c.get("status") in {"collected", "duplicate", "empty"}}
    pages = []
    for target in targets:
        page = target.get("page_url")
        if source == "kmzyw":
            if not isinstance(page, str) or not _KM_PAGE.fullmatch(page):
                raise ValueError("KM repair requires an evidenced official price page URL")
        else:
            page = _yt_page(target, candidates, parent["requests"])
        pages.append(page)
    root = Path(output_root).resolve()
    if root.is_relative_to(parent_root):
        raise ValueError("repair output must be outside its immutable parent batch")
    parent_sha = digest(snapshot["manifest.json"])
    for path in root.glob("*/manifest.json"):
        previous = json.loads(path.read_bytes())
        if previous.get("repair_parent", {}).get("manifest_sha256") == parent_sha:
            raise ValueError("this parent already has an automatic repair attempt")
    herbs = list(dict.fromkeys(target["herb"] for target in targets))
    start, end = (date.fromisoformat(parent["requested_range"][key]) for key in ("start", "end"))
    root.mkdir(parents=True, exist_ok=True)
    destination = root / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination.mkdir(exist_ok=False)
    (destination / "raw").mkdir()
    client = PublicClient()
    run = _Run(destination, herbs, [source], start, end, client)
    run.manifest.update(repair_attempt=1, repair_targets=targets,
                        repair_parent=dict(run_id=parent["run_id"], path=str(parent_root),
                                           manifest_sha256=parent_sha, quality_sha256=digest(snapshot["quality.json"]),
                                           candidates_sha256=digest(snapshot["candidates.json"])))
    try:
        run.checkpoint()
        run.request(source + "-robots", (KM if source == "kmzyw" else YT) + "/robots.txt")
        discovery_herbs = set()
        for target, page in zip(targets, pages):
            try:
                if source == "kmzyw":
                    _km_target(run, target, page, known_pages)
                elif not target.get("origin") or not target.get("specification"):
                    if target["herb"] not in discovery_herbs:
                        discovery_herbs.add(target["herb"])
                        run.yt(target["herb"], {target["herb"]: page})
                elif target["herb"] not in discovery_herbs:
                    _yt_target(run, target, page)
            except (ValueError, httpx.HTTPError, KeyError) as exc:
                pending = next((c for c in reversed(run.candidates) if c["status"] == "pending"), None)
                run.failure(pending or run.candidate(source, target["herb"], page, "parent error"), exc)
            run.checkpoint()
            progress(f"{source} {target['herb']}: 定向补采结果已保存", flush=True)
        if any((parent_root / name).read_bytes() != content for name, content in snapshot.items()):
            raise ValueError("parent changed during repair")
        coverage = run.checkpoint()
        run.manifest["status"] = "complete" if not run.errors and all(not c["missing_herbs"] for c in coverage.values()) else "partial"
    except StopCollection as exc:
        run.manifest["status"] = "blocked"
        for candidate in run.candidates:
            if candidate["status"] == "pending":
                candidate.update(status="blocked", reason=str(exc))
        run.errors.append(dict(error_type="StopCollection", reason=str(exc)))
    except BaseException as exc:
        run.manifest["status"] = "failed"
        run.errors.append(dict(error_type=type(exc).__name__, reason="repair interrupted"))
        raise
    finally:
        try:
            run.checkpoint()
        finally:
            client.__exit__()
    load_verified_batch(destination)
    return destination
