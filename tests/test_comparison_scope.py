import json
import sqlite3
from datetime import date
import gzip
import io
import sys
from types import SimpleNamespace
import urllib.request

import pytest

from scripts import source_comparison as comparison
from scripts import comparison_extras as extras


def test_additional_zyctd_quotes_are_bound_to_public_spec_and_actual_dates(tmp_path):
    series = extras.load_series(extras.CONFIG)[0]
    identity = dict(MName="白芍", MArea="亳州药市", MSpec="一二级 安徽",
                    MID=13416990000322400, MBID=32, Date="2026-12-28", DayPrice=24)
    payload = dict(code=0, data=dict(TodayPriceInfo=identity, ChartPriceList=[
        dict(CreateDate="2026-12-26", Price=23), dict(CreateDate="2026-12-28", Price=24)
    ]))
    def parse():
        return extras.parse_snapshot(series, json.dumps(payload).encode(), date(2026, 12, 28), tmp_path / "file")
    assert parse() == {"2026-12-26": 23, "2026-12-28": 24}
    identity["MID"] += 1
    with pytest.raises(ValueError):
        parse()
    identity["MID"] -= 1
    identity["MSpec"] = "三四级 安徽"
    with pytest.raises(ValueError):
        parse()
    identity["MSpec"] = "一二级 安徽"
    payload["data"]["ChartPriceList"].append(dict(CreateDate="2026-12-26", Price=31))
    with pytest.raises(ValueError):
        parse()


def db_fixture():
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE market_quotes_all
        (source, series_code, herb, market, origin, specification, frequency, period, price, unit, live)""")
    return db


def test_aliases_are_scoped_and_only_verified_units_are_normalized():
    db = db_fixture()
    db.executemany("INSERT INTO market_quotes_all VALUES(?,?,?,?,?,?,'daily','2026-12-27',?,?,1)", [
        ("zyctd", "z", "玄参", "荷花池药市", "湖北", "统", 15, None),
        ("kmzyw", "k", "玄参", "成都市场", "湖北", "统", 16, "元/千克"),
        ("yt1998", "y", "玄参", "亳州市场", "湖北", "统", 11, None),
        ("kmzyw", "k2", "玄参", "亳州市场", "湖北", "统", 12, "元/千克"),
        ("kmzyw", "k3", "黄芪", "亳州市场", "内蒙古", "统", 21, "元/千克"),
        ("yt1998", "y3", "黄芪", "亳州市场", "内蒙", "统", 22, None),
    ])
    groups = comparison.market_groups(db, units={"z":"元/公斤", "y3":"元/kg"})
    assert len(groups) == 3
    assert next(g for g in groups if g["herb"]=="黄芪")["units"]["yt1998"] == "元/千克"
    assert next(g for g in groups if "zyctd" in g["units"])["units"]["zyctd"] == "元/千克"
    assert next(g for g in groups if g["market"]=="亳州市场" and g["herb"]=="玄参")["units"]["yt1998"] is None
    with pytest.raises(ValueError):
        comparison.market_groups(db, units={"k":"元/斤"})


def test_selection_baskets_require_same_day_and_origin_but_preserve_distinct_specs():
    db = db_fixture()
    db.executemany("INSERT INTO market_quotes_all VALUES(?,?,?,?,?,?,'daily',?,?,?,1)", [
        ("zyctd", "z", "白术", "亳州药市", "安徽", "统个", "2026-12-27", 24, None),
        ("kmzyw", "k", "白术", "亳州市场", "安徽", "统", "2026-12-27", 25, "元/千克"),
        ("yt1998", "y", "白术", "亳州市场", "安徽", "统", "2026-12-26", 21, None),
        ("yt1998", "y2", "白术", "亳州市场", "浙江", "统", "2026-12-27", 22, None),
    ])
    baskets = []
    assert comparison.market_groups(db, baskets=baskets) == []
    assert baskets == []
    db.execute("INSERT INTO market_quotes_all VALUES('yt1998','y','白术','亳州市场','安徽','统','daily','2026-12-27',21,NULL,1)")
    groups = comparison.market_groups(db, baskets=baskets)
    assert len(groups) == 1 and len(groups[0]["units"]) == 2
    assert len(baskets) == 1 and len(baskets[0]["offers"]) == 3
    assert {o["spec"] for o in baskets[0]["offers"]} == {"统", "统个"}
    assert baskets[0]["origin"] == "安徽"


def test_failed_extra_source_only_uses_dated_previous_evidence(monkeypatch):
    from herb_price_pipeline.client import AccessBlocked

    previous = [("zyctd", "z", "白芍", "亳州药市", "安徽", "一二级", "2026-12-26", 40, None)]
    calls = []
    def collect(day, *, fetch):
        calls.append(fetch)
        if fetch:
            raise AccessBlocked("blocked")
        return previous
    monkeypatch.setattr(extras, "collect", collect)
    records, error = extras.for_report(date(2026, 12, 27), fetch=True)
    assert records == previous
    assert calls == [True, False] and "blocked" in error


def test_publication_verifies_both_views_and_restores_last_good_report(tmp_path, monkeypatch):
    data = b'<script type="application/json" id="source-data">{"groups":[1]}</script>'
    folder = tmp_path / "source-reports"
    folder.mkdir()
    target = folder / "comparison.html"
    target.write_bytes(b"previous")
    remote = comparison.REMOTE_REPORT.replace("'/opt/herb-price-pipeline'", repr(str(tmp_path)))
    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(flock=lambda *_: None, LOCK_EX=0))
    monkeypatch.setattr(sys, "argv", ["publish", comparison.sha(data)])

    def simulate(answer):
        def fetch(url, timeout):
            return io.BytesIO(answer if "/api/" in url else target.read_bytes())
        monkeypatch.setattr(urllib.request, "urlopen", fetch)
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(gzip.compress(data))))
        exec(remote, {})

    with pytest.raises(ValueError, match="API data mismatch"):
        simulate(b'{"groups":[]}')
    assert target.read_bytes() == b"previous"
    simulate(b'{"groups":[1]}')
    assert target.read_bytes() == data
