from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import pandas as pd

from herb_price_pipeline.storage import _validate_series_id


COLUMNS = ["source", "series_id", "herb", "market", "origin", "specification", "frequency", "quote_date", "price",
           "unit", "unit_status", "quote_type", "availability_status", "known_from", "fetched_at", "raw_path", "raw_sha256"]
IDENTITY = ["source", "herb", "market", "origin", "specification", "frequency", "unit", "quote_type"]


def digest(content):
    return hashlib.sha256(content).hexdigest()


def checked_path(root, relative):
    if not isinstance(relative, str) or "\\" in relative or ":" in relative:
        raise ValueError("invalid artifact path")
    parts = PurePosixPath(relative)
    if parts.is_absolute() or ".." in parts.parts or not parts.parts or relative != parts.as_posix():
        raise ValueError("invalid artifact path")
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("artifact path escapes collection root")
    return result


def _validate_price_request(entry, identity):
    from .parsers import KM_MARKETS
    if identity["source"] == "yt1998":
        url = "https://www.yt1998.com/price/historyPriceQ!getHistoryPrice.do"
        params = dict(ycnam=identity.get("source_herb", identity["herb"]),
                      guige=identity["specification"], chandi=identity["origin"], market="1")
        depth = 0
    else:
        monthly = identity["frequency"] == "monthly"
        url = "https://www.kmzyw.com.cn/jiage/resouces/jsp/" + (
            "price_history_list.jsp" if monthly else "price_history_todaylist.jsp")
        params = dict(name=identity["herb"], standard=identity["specification"], origin=identity["origin"])
        if not monthly:
            matches = [site for site, market in KM_MARKETS.items() if market == identity["market"]]
            if len(matches) != 1:
                raise ValueError("price request market identity is unknown")
            params["site"] = matches[0]
        depth = 2 if monthly else 1
    if (entry.get("url") != url or entry.get("method") != "POST" or entry.get("http_status") != 200
            or entry.get("encode_uri_depth") != depth or entry.get("params") != params):
        raise ValueError("price request identity mismatch")


def load_verified_batch(directory):
    root = Path(directory).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8-sig"))
    if manifest.get("schema") != "herb-price-multisource" or manifest.get("schema_version") != 1:
        raise ValueError("unsupported collection manifest")
    artifacts = manifest.get("artifacts", {})
    for relative, expected in artifacts.items():
        path = checked_path(root, relative)
        if digest(path.read_bytes()) != expected:
            raise ValueError(f"artifact hash mismatch: {relative}")
    output = manifest.get("output_file")
    if output != "prices.csv" or output not in artifacts:
        raise ValueError("missing hashed collection output")
    frame = pd.read_csv(root / output, dtype=str, keep_default_na=False)
    if list(frame.columns) != COLUMNS or frame.duplicated(["series_id", "quote_date"]).any():
        raise ValueError("invalid collection CSV columns or duplicate dates")
    configs = {s["series_id"]: s for s in manifest["series"]}
    if len(configs) != len(manifest["series"]):
        raise ValueError("duplicate collection identity")
    requests = {r["raw_path"]: r["sha256"] for r in manifest["requests"]}
    request_entries = {r["raw_path"]: r for r in manifest["requests"]}
    if len(requests) != len(manifest["requests"]):
        raise ValueError("duplicate raw request paths")
    for sid, group in frame.groupby("series_id", sort=False):
        _validate_series_id(sid)
        if sid not in configs:
            raise ValueError("CSV series identity absent from manifest")
        config = configs[sid]
        if any(not isinstance(config.get(field), str) for field in IDENTITY):
            raise ValueError("collection identity fields must be strings")
        if any(not group[field].eq(str(config[field])).all() for field in IDENTITY):
            raise ValueError("CSV identity differs from verified collection")
        if config["source"] not in {"yt1998", "kmzyw"} or config["frequency"] not in {"daily", "monthly"}:
            raise ValueError("invalid source or frequency")
        if config["frequency"] == "monthly" and config["market"]:
            raise ValueError("monthly market identity must remain unknown")
        expected_unit = "known" if config["unit"] else "unknown"
        if not group.unit_status.eq(expected_unit).all():
            raise ValueError("unit status differs from declared source unit")
        raw = config.get("raw_path")
        raw_sha = config.get("raw_sha256")
        if raw not in artifacts or raw_sha != artifacts[raw] or not group.raw_path.eq(raw).all() or not group.raw_sha256.eq(raw_sha).all():
            raise ValueError("series raw evidence binding mismatch")
        # Formal batches carry identity pages. Reconstruct the observations to
        # check that processed values really follow their hashed raw response.
        if not config.get("identity_evidence"):
            raise ValueError("series identity evidence is mandatory")
        if config["identity_evidence"]:
            from .parsers import km_identity, parse_km, parse_yt, yt_identity, yt_selected_identity
            evidence = config["identity_evidence"]
            if evidence not in artifacts or requests.get(evidence) != artifacts[evidence]:
                raise ValueError("series identity page is not hashed request evidence")
            text = checked_path(root, evidence).read_text(encoding="utf-8-sig")
            verified = yt_identity(text, config["herb"]) if config["source"] == "yt1998" else km_identity(text, config["herb"], config["frequency"])
            for field in ("source_herb", "alias_basis"):
                if (field in verified) != (field in config) or verified.get(field) != config.get(field):
                    raise ValueError("series alias metadata does not match original public page")
            if "selection_evidence" in config:
                selections = config["selection_evidence"]
                if (config["source"] != "yt1998" or not isinstance(selections, dict)
                        or set(selections) != {"origins", "specifications"}):
                    raise ValueError("invalid series selection evidence")
                catalogues = {}
                expected_params = dict(ycnam=verified.get("source_herb", verified["herb"]), market="1")
                for key, endpoint in (("origins", "Chandi"), ("specifications", "Guige")):
                    relative = selections[key]
                    if (not isinstance(relative, str) or relative not in artifacts
                            or requests.get(relative) != artifacts[relative]):
                        raise ValueError("series selection is not hashed request evidence")
                    request = request_entries[relative]
                    url = urlsplit(request.get("url", ""))
                    params = dict(expected_params)
                    if key == "specifications":
                        params["chandi"] = config["origin"]
                    if (url.scheme not in {"http", "https"} or url.netloc != "www.yt1998.com"
                            or url.path != f"/price/historyPriceQ!getHistory{endpoint}.do"
                            or url.query or url.fragment or request.get("method") != "POST"
                            or request.get("http_status") != 200 or request.get("params") != params):
                        raise ValueError("series selection request identity mismatch")
                    catalogues[key] = json.loads(checked_path(root, relative).read_text(encoding="utf-8-sig"))
                verified = yt_selected_identity(text, config["herb"], config["origin"], config["specification"],
                                                catalogues["origins"], catalogues["specifications"])
            if any(verified[field] != config[field] for field in [*IDENTITY, "series_id"]):
                raise ValueError("series identity does not match original public page")
            _validate_price_request(request_entries.get(raw, {}), verified)
            requested = manifest["requested_range"]
            payload = json.loads(checked_path(root, raw).read_text(encoding="utf-8-sig"))
            parser = parse_yt if config["source"] == "yt1998" else parse_km
            expected_rows, _ = parser(payload, config, date.fromisoformat(requested["start"]), date.fromisoformat(requested["end"]))
            expected_values = {row["quote_date"]: Decimal(row["price"]) for row in expected_rows}
            actual_values = {row.quote_date: Decimal(row.price) for row in group.itertuples()}
            if actual_values != expected_values:
                raise ValueError("processed values do not match original raw response")
    for raw_path, group in frame.groupby("raw_path", sort=False):
        checked_path(root, raw_path)
        if raw_path not in artifacts or requests.get(raw_path) != artifacts[raw_path] or not group.raw_sha256.eq(artifacts[raw_path]).all():
            raise ValueError("CSV raw evidence hash claim mismatch")
    for row in frame.itertuples(index=False):
        try:
            number = Decimal(row.price)
            if not number.is_finite() or number <= 0:
                raise ValueError("price must be positive and finite")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row.quote_date):
                raise ValueError("invalid quote_date")
            quote_day = date.fromisoformat(row.quote_date)
            if row.frequency == "monthly" and quote_day.day != 1:
                raise ValueError("monthly label must be first calendar day")
            fetched = pd.Timestamp(row.fetched_at)
            if pd.isna(fetched) or fetched.tzinfo is None:
                raise ValueError("fetched_at must have a timezone")
            if quote_day > fetched.tz_convert("Asia/Shanghai").date():
                raise ValueError("quote_date is later than collection time")
            if row.availability_status == "unknown":
                if row.known_from:
                    raise ValueError("unknown availability must not claim known_from")
            elif row.availability_status == "verified":
                known = pd.Timestamp(row.known_from)
                if pd.isna(known) or known.tzinfo is None or known > fetched or known.tz_convert("Asia/Shanghai").date() < quote_day:
                    raise ValueError("invalid verified publication time")
            else:
                raise ValueError("invalid availability status")
        except (InvalidOperation, TypeError, OverflowError) as exc:
            raise ValueError("invalid collection value or time") from exc
    return frame, manifest
