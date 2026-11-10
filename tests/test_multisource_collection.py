import hashlib
import json
from datetime import date

import httpx
import pandas as pd
import pytest


def identity(source="yt1998", frequency="daily"):
    return dict(source=source, series_id="sample", herb="麦冬", market="亳州市场" if frequency == "daily" else "",
                origin="四川", specification="统", frequency=frequency,
                unit="" if source == "yt1998" else "元/千克", quote_type="market_quote")


def test_yt_quarantines_conflicts_and_preserves_cross_day_equal_prices():
    from herb_price_pipeline.multisource.parsers import parse_yt
    payload = dict(state="ok", ycnam="麦冬", market="1", chandi="四川", guige="统", data=[
        dict(Date_time="2024-01-01", DayCapilization="10"),
        dict(Date_time="2024-01-01", DayCapilization="10.0"),
        dict(Date_time="2024-01-02", DayCapilization="10"),
        dict(Date_time="2024-01-03", DayCapilization="11"),
        dict(Date_time="2024-01-03", DayCapilization="12"),
        dict(Date_time="2024-01-04", DayCapilization="0"),
    ])
    rows, quality = parse_yt(payload, identity(), date(2020, 1, 1), date(2026, 10, 29))
    assert [(r["quote_date"], r["price"]) for r in rows] == [("2024-01-01", "10"), ("2024-01-02", "10")]
    assert quality["duplicate_excess"] == 1
    assert quality["conflict_dates"] == ["2024-01-03"]
    assert quality["invalid_rows"] == 1
    payload["guige"] = "一级"
    with pytest.raises(ValueError, match="identity"):
        parse_yt(payload, identity(), date(2020, 1, 1), date(2026, 10, 29))


def test_default_collector_uses_verified_source_name_for_niuxi(tmp_path):
    from urllib.parse import parse_qs
    from herb_price_pipeline.multisource.client import PublicClient
    from herb_price_pipeline.multisource.collector import collect_batch
    from herb_price_pipeline.multisource.storage import load_verified_batch
    def respond(request):
        if request.url.path.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent: *")
        if request.url.path.endswith("pzxq852.html"):
            return httpx.Response(200, text='''亳州市场 Achyranthes bidentata Bl.
                <script>$.ajax({url:"/price/historyPriceQ!getHistoryPrice.do",
                data:{ycnam:"怀牛膝",guige:"统",chandi:"河南",market:"1"}})</script>''')
        parameters = parse_qs(request.content.decode())
        assert parameters["ycnam"] == ["怀牛膝"]
        return httpx.Response(200, json=dict(state="ok", ycnam="怀牛膝", guige="统", chandi="河南", market="1",
                                           data=[dict(Date_time="2024-01-01", DayCapilization="10")]))
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        directory = collect_batch(["牛膝"], yt_pages={"牛膝": "https://www.yt1998.com/pzxq852.html"},
                                  sources=("yt1998",), output_root=tmp_path, client=client,
                                  progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(directory)
    assert manifest["status"] == "complete"
    assert frame.herb.tolist() == ["牛膝"]


def test_km_daily_uses_shanghai_calendar_and_declared_unit():
    from herb_price_pipeline.multisource.parsers import parse_km
    payload = dict(success=True, standard="统", site="四川", measureunit="元/千克",
                   data=[[1761753600000, 58]])
    rows, _ = parse_km(payload, identity("kmzyw"), date(2020, 1, 1), date(2026, 10, 29))
    assert rows == [dict(quote_date="2025-10-30", price="58")]
    payload["measureunit"] = "元/斤"
    with pytest.raises(ValueError, match="unit"):
        parse_km(payload, identity("kmzyw"), date(2020, 1, 1), date(2026, 10, 29))


def test_monthly_is_not_a_daily_quote_or_an_inferred_market():
    from herb_price_pipeline.multisource.parsers import parse_km
    payload = dict(success=True, standard="统", site="四川", datalist=[dict(year="2024", month="1", price="12")])
    rows, _ = parse_km(payload, identity("kmzyw", "monthly"), date(2020, 1, 1), date(2026, 10, 29))
    assert rows == [dict(quote_date="2024-01-01", price="12")]


@pytest.mark.parametrize("status", [401, 403, 429])
def test_http_access_status_stops_without_retry(status):
    from herb_price_pipeline.multisource.client import PublicClient, StopCollection
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(status, text="blocked")
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        with pytest.raises(StopCollection):
            client.fetch("https://www.yt1998.com/pzxq81.html")
    assert len(calls) == 1


def test_client_rejects_unsafe_hosts_and_stops_on_login_or_challenge():
    from herb_price_pipeline.multisource.client import PublicClient, StopCollection
    with PublicClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, text='<title>退出中...</title>top.location.href="/ytw/login.jsp";'))) as client:
        with pytest.raises(ValueError, match="host"):
            client.fetch("https://example.org/")
        with pytest.raises(StopCollection):
            client.fetch("https://www.yt1998.com/priceHistory.html")


def test_client_spaces_same_host_requests():
    from herb_price_pipeline.multisource.client import PublicClient
    delays = []
    with PublicClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, text="hello")),
                      sleeper=delays.append, monotonic=lambda: 1.0) as client:
        client.fetch("https://www.yt1998.com/pzxq81.html")
        client.fetch("https://www.yt1998.com/pzxq95.html")
    assert delays == [3.0]


def test_client_only_follows_verified_same_series_canonical_redirect():
    from herb_price_pipeline.multisource.client import PublicClient, StopCollection
    def respond(request):
        if request.url.path.endswith("-01.html"):
            return httpx.Response(200, text="public price page")
        return httpx.Response(301, headers={"Location": "https://www.kmzyw.com.cn/jiage/history_price_0118-0001-01.html"})
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        response = client.fetch("https://www.kmzyw.com.cn/jiage/history_price_0118-0001.html")
    assert response.status_code == 200
    assert len(response.history) == 1
    with PublicClient(transport=httpx.MockTransport(lambda _: httpx.Response(302, headers={"Location": "https://www.kmzyw.com.cn/login.jsp"}))) as client:
        with pytest.raises(StopCollection):
            client.fetch("https://www.kmzyw.com.cn/jiage/history_price_0118-0001.html")


def test_body_challenge_stops_entire_collection(tmp_path):
    from herb_price_pipeline.multisource.client import PublicClient
    from herb_price_pipeline.multisource.collector import collect_batch
    calls = []
    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(200, text='<title>访问验证</title><form>请输入验证码</form>')
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        root = collect_batch(["丹参", "麦冬"], yt_pages={}, output_root=tmp_path, client=client, progress=lambda *a, **k: None)
    m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert m["status"] == "blocked"
    assert len(calls) == 1
    assert m["requests"][0]["label"].endswith("blocked")


def test_canonical_then_blocked_keeps_both_http_responses(tmp_path):
    from herb_price_pipeline.multisource.client import PublicClient, StopCollection
    def respond(request):
        if request.url.path.endswith("-01.html"):
            return httpx.Response(403, text="blocked")
        return httpx.Response(301, headers={"Location": "https://www.kmzyw.com.cn/jiage/history_price_0118-0001-01.html"})
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        with pytest.raises(StopCollection) as caught:
            client.fetch("https://www.kmzyw.com.cn/jiage/history_price_0118-0001.html")
    assert len(caught.value.response.history) == 1
    assert caught.value.response.history[0].status_code == 301


def test_monthly_quality_counts_consecutive_month_changes():
    from herb_price_pipeline.multisource.collector import _series_quality
    rows = [dict(quote_date="2024-01-01", price="12"), dict(quote_date="2024-02-01", price="17")]
    parsed = dict(raw_rows=2, duplicate_excess=0, conflict_dates=[], invalid_rows=0, outside_range=0)
    result = _series_quality(identity("kmzyw", "monthly"), rows, parsed, date(2024, 1, 1), date(2024, 12, 31))
    assert result["price_changes"] == 1
    assert result["adjacent_day_pairs"] is None


def stored_batch(tmp_path):
    from multisource_fixtures import write_collection
    from herb_price_pipeline.multisource.storage import COLUMNS
    row = {c: "" for c in COLUMNS}
    row.update(identity(), quote_date="2024-01-01", price="10", unit_status="unknown",
               availability_status="unknown", fetched_at="2026-10-29T01:00:00+00:00")
    return write_collection(tmp_path / "batch", pd.DataFrame([row], columns=COLUMNS))


def test_batch_verifies_all_hashes_identity_and_no_traversal(tmp_path):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root = stored_batch(tmp_path)
    frame, manifest = load_verified_batch(root)
    assert frame.price.tolist() == ["10"]
    (root / "raw.json").write_text("tampered")
    with pytest.raises(ValueError, match="hash"):
        load_verified_batch(root)
    manifest["artifacts"] = {"../escape.json": "0" * 64}
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="path"):
        load_verified_batch(root)


@pytest.mark.parametrize("field,value", [("price", "-1"), ("quote_date", "2024-99-01"),
                                         ("availability_status", "unknown-but-assumed"), ("known_from", "2024-01-01")])
def test_verified_storage_rejects_invalid_semantics_even_with_updated_csv_hash(tmp_path, field, value):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root = stored_batch(tmp_path)
    frame, manifest = load_verified_batch(root)
    frame.loc[0, field] = value
    frame.to_csv(root / "prices.csv", index=False)
    manifest["artifacts"]["prices.csv"] = hashlib.sha256((root / "prices.csv").read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        load_verified_batch(root)


def test_storage_rejects_raw_reference_swapped_between_series(tmp_path):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root = stored_batch(tmp_path)
    frame, manifest = load_verified_batch(root)
    other = root / "other.json"; other.write_text('{"wrong":"other source"}')
    sha = hashlib.sha256(other.read_bytes()).hexdigest()
    frame.loc[0, ["raw_path", "raw_sha256"]] = ["other.json", sha]
    frame.to_csv(root / "prices.csv", index=False)
    manifest["requests"].append(dict(raw_path="other.json", sha256=sha))
    manifest["artifacts"].update({"other.json": sha, "prices.csv": hashlib.sha256((root / "prices.csv").read_bytes()).hexdigest()})
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="series raw"):
        load_verified_batch(root)


def test_identity_evidence_cannot_be_deleted_to_bypass_raw_value_check(tmp_path):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root = stored_batch(tmp_path)
    frame, manifest = load_verified_batch(root)
    del manifest["series"][0]["identity_evidence"]
    frame.loc[0, "price"] = "999999"
    frame.to_csv(root / "prices.csv", index=False)
    manifest["artifacts"]["prices.csv"] = hashlib.sha256((root / "prices.csv").read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="identity"):
        load_verified_batch(root)


def test_page_identity_is_extracted_without_executing_javascript():
    from herb_price_pipeline.multisource.parsers import yt_identity, km_identity
    html = '''亳州市场 <script>$.ajax({url:"/price/historyPriceQ!getHistoryPrice.do",data:{ycnam:"麦冬",guige:"统",chandi:"四川",market:"1"}})</script>'''
    assert yt_identity(html, "麦冬")["specification"] == "统"
    km = 'var drug_name="麦冬";var drug_standard="统";var drug_origin="四川";var drug_site="亳州";var measureunit="元/千克";'
    assert km_identity(km, "麦冬")["origin"] == "四川"
    with pytest.raises(ValueError, match="identity"):
        km_identity(km, "丹参")


def test_real_probe_replays_into_verified_formal_collection(tmp_path):
    from pathlib import Path
    from herb_price_pipeline.multisource.client import PublicClient
    from herb_price_pipeline.multisource.collector import collect_batch
    from herb_price_pipeline.multisource.storage import load_verified_batch
    # The private real-data evidence is optional; synthetic unit tests above run everywhere.
    evidence = Path(__file__).parents[1] / "data/source_probes/20261028T215129808569Z"
    if not evidence.exists():
        pytest.skip("local probe evidence is not distributed")
    def respond(request):
        path = request.url.path
        if path.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent:*\nAllow:/")
        if path.endswith("pzxq86.html"):
            filename = "yt_chuanxiong_page.html"
        elif path.endswith("getHistoryPrice.do"):
            filename = "yt_chuanxiong_daily.json"
        elif path.endswith("data.jsp"):
            return httpx.Response(200, json={"success": "true", "rows": [{"id": "0092-0001", "name": "川芎"}]})
        elif path.endswith("history_price_0092-0001.html"):
            filename = "km_chuanxiong_page.html"
        elif path.endswith("month_price_0092-0001.html"):
            filename = "km_chuanxiong_month_page.html"
        elif path.endswith("price_history_todaylist.jsp"):
            filename = "km_chuanxiong_daily.json"
        elif path.endswith("price_history_list.jsp"):
            filename = "km_chuanxiong_monthly.json"
        else:
            raise AssertionError(path)
        return httpx.Response(200, content=(evidence / filename).read_bytes(), headers={"Content-Type": "text/html; charset=utf-8"})
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        result = collect_batch(["川芎"], yt_pages={"川芎": "https://www.yt1998.com/pzxq86.html"},
                               output_root=tmp_path, start_date=date(2020, 1, 1), end_date=date(2026, 10, 29),
                               client=client, progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(result)
    assert manifest["status"] == "complete"
    assert len(frame) == 1096 + 364 + 35
    assert frame.known_from.eq("").all()
    assert set(frame.frequency) == {"daily", "monthly"}
    quality = json.loads((result / "quality.json").read_text(encoding="utf-8"))
    assert not quality["full_requested_range_covered"]
    assert quality["series"][0]["duplicate_excess"] == 1
    assert quality["series"][0]["years"]["2020"]["observed"] == 0


def test_collection_stops_entire_batch_and_saves_blocked_evidence(tmp_path):
    from herb_price_pipeline.multisource.client import PublicClient
    from herb_price_pipeline.multisource.collector import collect_batch
    calls = []
    def respond(request):
        calls.append(str(request.url))
        if request.url.path.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent:*\nAllow:/")
        return httpx.Response(429, text="rate limited")
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        path = collect_batch(["丹参", "麦冬"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                             output_root=tmp_path, client=client, progress=lambda *a, **k: None)
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "blocked"
    assert len(calls) == 3  # two robots files, then stop on first variety page
    assert manifest["requests"][-1]["http_status"] == 429
