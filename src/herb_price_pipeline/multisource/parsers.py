from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation


IDENTITY_FIELDS = ("source", "herb", "market", "origin", "specification", "frequency", "unit", "quote_type")

# KM's public selector labels drug_site="成都荷花池" as "成都市场".
KM_MARKETS = {
    "亳州": "亳州市场", "安国": "安国市场", "玉林": "玉林市场",
    "普宁": "普宁市场", "廉桥": "廉桥市场", "成都荷花池": "成都市场",
}


def with_id(identity):
    result = dict(identity)
    key = json.dumps([result[k] for k in IDENTITY_FIELDS], ensure_ascii=False, separators=(",", ":"))
    result["series_id"] = result["source"] + "-" + hashlib.sha256(key.encode()).hexdigest()[:20]
    return result


def yt_identity(text, herb):
    match = re.search(r'url\s*:\s*[\'\"](/price/historyPriceQ!getHistoryPrice\.do)[\'\"]\s*,\s*data\s*:\s*\{([^}]+)\}', text)
    if not match:
        raise ValueError("YT identity request not found in public page")
    fields = dict(re.findall(r'(ycnam|guige|chandi|market)\s*:\s*[\'\"]([^\'\"]*)[\'\"]', match.group(2)))
    fields = {k: html.unescape(v) for k, v in fields.items()}
    verified_alias = (herb == "牛膝" and fields.get("ycnam") == "怀牛膝"
                      and re.search(r'\bAchyranthes\s+bidentata\b', text) is not None)
    if (fields.get("ycnam") != herb and not verified_alias) or fields.get("market") != "1" or "亳州市场" not in text or not fields.get("guige") or not fields.get("chandi"):
        raise ValueError("YT page identity mismatch")
    identity = with_id(dict(source="yt1998", herb=herb, market="亳州市场", origin=fields["chandi"],
                            specification=fields["guige"], frequency="daily", unit="", quote_type="market_quote"))
    if verified_alias:
        identity.update(source_herb="怀牛膝", alias_basis="public page botanical name: Achyranthes bidentata")
    return identity


def yt_selected_identity(text, herb, origin, specification, origins_payload, specs_payload):
    """Bind a YT origin/specification to its successful public catalogues."""
    identity = yt_identity(text, herb)
    for payload, field, selected in ((origins_payload, "chandi", origin),
                                     (specs_payload, "guige", specification)):
        if (not isinstance(payload, dict) or payload.get("state") != "ok"
                or not isinstance(payload.get("data"), list)
                or not isinstance(selected, str) or not selected
                or any(not isinstance(row, dict) or not isinstance(row.get(field), str) or not row[field]
                       for row in payload["data"])
                or selected not in [row[field] for row in payload["data"]]):
            raise ValueError("YT selected identity catalogue mismatch")
    return with_id(dict(identity, origin=origin, specification=specification))


def km_identity(text, herb, frequency="daily"):
    variables = dict(re.findall(r'var\s+(drug_\w+|measureunit)\s*=\s*[\'\"]([^\'\"]*)[\'\"]', text))
    variables = {k: html.unescape(v) for k, v in variables.items()}
    if variables.get("drug_name") != herb or not variables.get("drug_standard") or not variables.get("drug_origin"):
        raise ValueError("KM page identity mismatch")
    market = ""
    if frequency == "daily":
        site = variables.get("drug_site")
        market = KM_MARKETS.get(site)
        if market is None:
            raise ValueError("KM page market identity mismatch")
        # Legacy evidence contains only variables. Verify any public selector
        # label when present, without inventing one for those older fixtures.
        for attrs, label in re.findall(r'<a\b([^>]*)>(.*?)</a\s*>', text, re.I | re.S):
            declared = re.search(r'\bdata-site\s*=\s*[\'\"]([^\'\"]*)[\'\"]', attrs, re.I)
            if declared and html.unescape(declared.group(1)) == site:
                visible = html.unescape(re.sub(r'<[^>]+>', '', label)).strip()
                if visible != market:
                    raise ValueError("KM page market identity mismatch")
    if not variables.get("measureunit"):
        raise ValueError("KM page unit identity missing")
    return with_id(dict(source="kmzyw", herb=herb, market=market,
                        origin=variables["drug_origin"], specification=variables["drug_standard"], frequency=frequency,
                        unit=variables["measureunit"], quote_type="market_quote" if frequency == "daily" else "source_monthly_quote"))


def _normalize(rows, start, end):
    observations, invalid, outside = {}, 0, 0
    for day, value in rows:
        try:
            if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise ValueError("date")
            parsed = date.fromisoformat(day)
            if isinstance(value, bool):
                raise ValueError("boolean price")
            price = Decimal(str(value))
            if not price.is_finite() or price <= 0:
                raise ValueError("price")
        except (ValueError, TypeError, InvalidOperation):
            invalid += 1
            continue
        if not start <= parsed <= end:
            outside += 1
            continue
        group = observations.setdefault(day, {})
        group[price] = group.get(price, 0) + 1
    conflicts = sorted(day for day, values in observations.items() if len(values) > 1)
    duplicate = sum(count - 1 for values in observations.values() for count in values.values())
    result = [dict(quote_date=day, price=format(next(iter(values)), "f")) for day, values in sorted(observations.items()) if len(values) == 1]
    return result, dict(raw_rows=len(rows), duplicate_excess=duplicate, conflict_dates=conflicts, invalid_rows=invalid, outside_range=outside)


def parse_yt(payload, identity, start, end):
    if not isinstance(payload, dict) or payload.get("state") != "ok":
        raise ValueError("YT response not successful")
    expected = dict(ycnam=identity.get("source_herb", identity["herb"]), guige=identity["specification"], chandi=identity["origin"], market="1")
    if any(str(payload.get(k)) != str(v) for k, v in expected.items()):
        raise ValueError("YT response identity mismatch")
    if not isinstance(payload.get("data"), list):
        raise ValueError("YT data must be a list")
    return _normalize([(r.get("Date_time"), r.get("DayCapilization")) if isinstance(r, dict) else (None, None) for r in payload["data"]], start, end)


def parse_km(payload, identity, start, end):
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("KM response not successful")
    if payload.get("standard") != identity["specification"] or payload.get("site") != identity["origin"]:
        raise ValueError("KM response identity mismatch")
    rows = []
    if identity["frequency"] == "monthly":
        if identity["market"]:
            raise ValueError("monthly identity must not infer a market")
        if not isinstance(payload.get("datalist"), list):
            raise ValueError("KM monthly datalist must be a list")
        for row in payload["datalist"]:
            try:
                day = date(int(row["year"]), int(row["month"]), 1).isoformat()
                rows.append((day, row["price"]))
            except (KeyError, TypeError, ValueError):
                rows.append((None, None))
    else:
        if payload.get("measureunit") != identity["unit"]:
            raise ValueError("KM response unit mismatch")
        data = payload.get("data")
        if isinstance(data, str):
            data = json.loads(data)  # Never eval the source's chart payload.
        if not isinstance(data, list):
            raise ValueError("KM daily data must be a list")
        for item in data:
            try:
                timestamp, price = item
                if isinstance(timestamp, bool) or not isinstance(timestamp, (float, int)):
                    raise ValueError("timestamp")
                instant = datetime.fromtimestamp(timestamp / 1000, timezone(timedelta(hours=8)))
                if instant.hour or instant.minute or instant.second:
                    raise ValueError("daily timestamp must be local midnight")
                rows.append((instant.date().isoformat(), price))
            except (ValueError, TypeError, OverflowError, OSError):
                rows.append((None, None))
    return _normalize(rows, start, end)
