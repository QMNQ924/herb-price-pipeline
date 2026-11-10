import json
from datetime import date

import httpx
import pytest

from herb_price_pipeline.multisource.client import PublicClient


def yt_page():
    return '''亳州市场 <script>$.ajax({url:"/price/historyPriceQ!getHistoryPrice.do",
    data:{ycnam:"丹参",guige:"统",chandi:"山东",market:"1"}})</script>'''


def km_page(site="亳州", suffix="01"):
    return f'''<script>var drug_name="丹参";var drug_standard="统";
    var drug_origin="山东";var drug_site="{site}";var measureunit="元/千克";</script>
    <a href="/jiage/history_price_0118-0001-{suffix}.html"><dd
    onclick="setdata('丹参','统','山东',$(this),'A1','0118-0001')">统/山东</dd></a>
    <a href="/jiage/history_price_0118-0001-01.html" data-site="亳州">亳州市场</a>
    <a href="/jiage/history_price_0118-0001-02.html" data-site="安国">安国市场</a>'''


def respond(request):
    path = request.url.path
    if path.endswith("robots.txt"):
        return httpx.Response(200, text="User-agent: *")
    if path == "/pzxq81.html":
        return httpx.Response(200, text=yt_page())
    if path.endswith("getHistoryChandi.do"):
        return httpx.Response(200, json=dict(state="ok", data=[dict(chandi="山东")]))
    if path.endswith("getHistoryGuige.do"):
        return httpx.Response(200, json=dict(state="ok", data=[dict(guige="统")]))
    if path.endswith("getHistoryPrice.do"):
        return httpx.Response(200, json=dict(state="ok", ycnam="丹参", guige="统", chandi="山东", market="1",
                                           data=[dict(Date_time="2025-10-30", DayCapilization="10")]))
    if path.endswith("data.jsp"):
        return httpx.Response(200, json=dict(success="true", rows=[dict(name="丹参", id="0118-0001")]))
    if "history_price_" in path:
        return httpx.Response(200, text=km_page("安国", "02") if "-02.html" in path else km_page())
    if path.endswith("price_history_todaylist.jsp"):
        return httpx.Response(200, json=dict(success=True, standard="统", site="山东", measureunit="元/千克",
                                           data=[[1761753600000, 20]]))
    raise AssertionError(f"unexpected request {request.url}")


def test_collect_expanded_follows_public_links_and_roundtrip_verifies(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    with PublicClient(transport=httpx.MockTransport(respond), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, start_date=date(2020, 1, 1), end_date=date(2026, 10, 29),
                                client=client, progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert manifest["status"] == "complete"
    assert len(frame) == 3
    km = frame[frame.source.eq("kmzyw")]
    assert set(km.market) == {"亳州市场", "安国市场"}
    assert km.series_id.nunique() == 2
    assert len(manifest["series"]) == 3
    assert "candidates.json" in manifest["artifacts"]


def test_expansion_records_blocked_response_and_stops(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    calls = []
    def blocked(request):
        calls.append(str(request.url))
        return httpx.Response(403, text="blocked")
    with PublicClient(transport=httpx.MockTransport(blocked), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={}, output_root=tmp_path, client=client,
                                progress=lambda *a, **k: None)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "blocked"
    assert len(calls) == 1
    assert manifest["requests"][0]["http_status"] == 403
    assert (root / manifest["requests"][0]["raw_path"]).read_text() == "blocked"


def test_empty_quotes_do_not_claim_herb_coverage(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    def empty(request):
        if request.url.path.endswith("getHistoryPrice.do"):
            return httpx.Response(200, json=dict(state="ok", ycnam="丹参", guige="统", chandi="山东", market="1", data=[]))
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(empty), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    quality = json.loads((root / "quality.json").read_text(encoding="utf-8"))
    assert quality["status"] == "partial"
    assert quality["coverage"]["yt1998"]["missing_herbs"] == ["丹参"]
    assert quality["rows"] == 0


def test_invalid_scope_creates_no_output(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    with pytest.raises(ValueError):
        collect_expanded(["丹参", "丹参"], yt_pages={}, output_root=tmp_path)
    assert not list(tmp_path.iterdir())


def test_monthly_link_and_duplicate_series_keep_independent_evidence(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    from urllib.parse import parse_qs, unquote
    calls = []
    def monthly(request):
        calls.append(request)
        path = request.url.path
        if "month_price_" in path:
            return httpx.Response(200, text=km_page().replace('var drug_site="亳州";', ''))
        if "history_price_" in path:
            # A different URL may declare the same actual series; collect once.
            text = km_page().replace('安国市场', '亳州市场').replace('data-site="安国"', 'data-site="亳州"')
            return httpx.Response(200, text=text + '<a href="/jiage/month_price_0118-0001.html">月价</a>')
        if path.endswith("price_history_list.jsp"):
            params = parse_qs(request.content.decode())
            assert "site" not in params
            assert unquote(unquote(params["name"][0])) == "丹参"
            assert params["name"][0].startswith("%25")
            return httpx.Response(200, json=dict(success=True, standard="统", site="山东",
                                               datalist=[dict(year=2025, month=10, price=18)]))
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(monthly), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={}, output_root=tmp_path,
                                sources=("kmzyw",), client=client, progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert manifest["status"] == "complete"
    assert len(frame) == 2
    assert frame[frame.frequency.eq("monthly")].market.tolist() == [""]
    assert sum(r.url.path.endswith("price_history_todaylist.jsp") for r in calls) == 1
    assert sum("-01.html" in r.url.path for r in calls) == 1
    candidates = json.loads((root / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    assert any(c["status"] == "duplicate" for c in candidates)


def test_verified_yt_alias_is_preserved_and_requested(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    from urllib.parse import parse_qs
    def alias(request):
        if request.url.path == "/pzxq81.html":
            return httpx.Response(200, text=yt_page().replace("丹参", "怀牛膝") + " Achyranthes bidentata")
        if request.url.path.endswith("getHistoryPrice.do"):
            assert parse_qs(request.content.decode())["ycnam"] == ["怀牛膝"]
            return httpx.Response(200, json=dict(state="ok", ycnam="怀牛膝", guige="统", chandi="山东", market="1",
                                               data=[dict(Date_time="2025-10-30", DayCapilization="10")]))
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(alias), sleeper=lambda _: None) as client:
        root = collect_expanded(["牛膝"], yt_pages={"牛膝": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert frame.herb.tolist() == ["牛膝"]
    assert manifest["series"][0]["source_herb"] == "怀牛膝"
    assert "Achyranthes bidentata" in manifest["series"][0]["alias_basis"]


def test_unexpected_exception_keeps_verified_checkpoint(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    def interrupted(request):
        if request.url.path.endswith("data.jsp"):
            raise RuntimeError("interrupted")
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(interrupted), sleeper=lambda _: None) as client:
        with pytest.raises(RuntimeError, match="interrupted"):
            collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                             output_root=tmp_path, client=client, progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(next(tmp_path.iterdir()))
    assert manifest["status"] == "failed"
    assert len(frame) == 1
    candidates = json.loads((next(tmp_path.iterdir()) / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    assert candidates[-1]["status"] == "error"


@pytest.mark.parametrize("payload", [dict(success=False), dict(success=True, rows=[]),
                                    dict(success=False, msg="暂无此药材数据！")])
def test_km_empty_quote_responses_are_audited_without_a_series(tmp_path, payload):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    def empty(request):
        if request.url.path.endswith("price_history_todaylist.jsp"):
            return httpx.Response(200, json=payload)
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(empty), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={}, output_root=tmp_path, sources=("kmzyw",),
                                client=client, progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert frame.empty and manifest["series"] == []
    assert manifest["status"] == "partial"
    candidates = json.loads((root / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    assert sum(c["status"] == "empty" for c in candidates) == 2


def test_canonical_redirects_are_saved_without_refetching_final_url(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    calls = []
    def redirect(request):
        calls.append(request.url.path)
        if request.url.path == "/jiage/history_price_0118-0001.html":
            return httpx.Response(301, headers={"Location": "https://www.kmzyw.com.cn/jiage/history_price_0118-0001-01.html"})
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(redirect), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={}, output_root=tmp_path, sources=("kmzyw",),
                                client=client, progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert len(frame) == 2 and manifest["status"] == "complete"
    assert sum(r["http_status"] == 301 for r in manifest["requests"]) == 1
    assert calls.count("/jiage/history_price_0118-0001-01.html") == 1


@pytest.mark.parametrize("kwargs", [dict(herbs=["丹参"] * 31), dict(herbs=[" 丹参"]),
                                         dict(herbs=["丹参"], sources=("other",)),
                                         dict(herbs=["丹参"], end_date=date(2100, 1, 1)),
                                         dict(herbs=["丹参"], start_date="2020-01-01")])
def test_invalid_inputs_are_rejected_before_creating_a_batch(tmp_path, kwargs):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    with pytest.raises(ValueError):
        collect_expanded(yt_pages={}, output_root=tmp_path, **kwargs)
    assert not list(tmp_path.iterdir())


def test_yt_collects_only_catalogue_declared_origin_specification_pairs(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    from herb_price_pipeline.multisource.storage import load_verified_batch
    from urllib.parse import parse_qs
    prices = []
    def selected(request):
        params = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        if request.url.path.endswith("getHistoryChandi.do"):
            assert params == dict(ycnam="丹参", market="1")
            return httpx.Response(200, json=dict(state="ok", data=[dict(chandi="山东"), dict(chandi="河南"), dict(chandi="山东")]))
        if request.url.path.endswith("getHistoryGuige.do"):
            assert params["ycnam"] == "丹参" and params["market"] == "1"
            specs = ["统", "选"] if params["chandi"] == "山东" else ["统"]
            return httpx.Response(200, json=dict(state="ok", data=[dict(guige=spec) for spec in specs]))
        if request.url.path.endswith("getHistoryPrice.do"):
            prices.append((params["chandi"], params["guige"]))
            return httpx.Response(200, json=dict(state="ok", **params,
                                               data=[dict(Date_time="2025-10-30", DayCapilization="10")]))
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(selected), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert prices == [("山东", "统"), ("山东", "选"), ("河南", "统")]
    assert len(frame) == 3 and manifest["status"] == "complete"
    assert all(set(s["selection_evidence"]) == {"origins", "specifications"} for s in manifest["series"])


@pytest.mark.parametrize("payload,status", [(dict(state="ok", data=[]), "empty"),
                                               (dict(state="error", data=[]), "error")])
def test_yt_catalogue_failure_does_not_guess_default_series(tmp_path, payload, status):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    calls = []
    def unavailable(request):
        calls.append(request.url.path)
        if request.url.path.endswith("getHistoryChandi.do"):
            return httpx.Response(200, json=payload)
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(unavailable), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    candidates = json.loads((root / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    assert manifest["status"] == "partial" and manifest["series"] == []
    assert any(c["status"] == status and "getHistoryChandi.do" in c["page_url"] for c in candidates)
    assert not any(path.endswith("getHistoryPrice.do") for path in calls)


@pytest.mark.parametrize("message", ["暂无数据", "没有数据"])
def test_explicit_yt_no_data_is_empty_without_an_error(tmp_path, message):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    def no_data(request):
        if request.url.path.endswith("getHistoryPrice.do"):
            return httpx.Response(200, json=dict(state="no", msg=message))
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(no_data), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    quality = json.loads((root / "quality.json").read_text(encoding="utf-8"))
    candidates = json.loads((root / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    assert quality["status"] == "partial" and quality["rows"] == 0 and quality["errors"] == []
    assert candidates[-1]["status"] == "empty"


@pytest.mark.parametrize("source,payload", [("yt1998", dict(state="no", msg="服务错误")),
                                             ("yt1998", dict(state="no", msg={"error": "服务错误"})),
                                             ("kmzyw", dict(success=False, msg="服务错误"))])
def test_arbitrary_failure_message_is_a_candidate_error(tmp_path, source, payload):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    def failure(request):
        if request.url.path.endswith(("getHistoryPrice.do", "price_history_todaylist.jsp")):
            return httpx.Response(200, json=payload)
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(failure), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=(source,), client=client,
                                progress=lambda *a, **k: None)
    quality = json.loads((root / "quality.json").read_text(encoding="utf-8"))
    assert quality["rows"] == 0 and quality["status"] == "partial" and quality["errors"]


@pytest.mark.parametrize("error_type", [httpx.ReadTimeout, httpx.RemoteProtocolError])
def test_transient_error_retries_once_and_persists_failure_before_retry(tmp_path, error_type):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    calls = []
    def transient(request):
        if request.url.path.endswith("getHistoryPrice.do"):
            calls.append(request)
            if len(calls) == 1:
                raise error_type("transient", request=request)
            manifest = json.loads((next(tmp_path.iterdir()) / "manifest.json").read_text(encoding="utf-8"))
            assert manifest["request_failures"][0]["attempt"] == 1
            assert manifest["request_failures"][0]["params"]["ycnam"] == "丹参"
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(transient), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert len(calls) == 2 and manifest["status"] == "complete"
    assert len(manifest["request_failures"]) == 1
    assert manifest["request_failures"][0]["error_type"] == error_type.__name__
    assert manifest["request_failures"][0]["failed_at"]


def test_persistent_transient_error_stops_after_one_retry(tmp_path):
    from herb_price_pipeline.multisource.expansion import collect_expanded
    calls = []
    def transient(request):
        if request.url.path.endswith("getHistoryPrice.do"):
            calls.append(request)
            raise httpx.ReadTimeout("persistent", request=request)
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(transient), sleeper=lambda _: None) as client:
        root = collect_expanded(["丹参"], yt_pages={"丹参": "https://www.yt1998.com/pzxq81.html"},
                                output_root=tmp_path, sources=("yt1998",), client=client,
                                progress=lambda *a, **k: None)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert len(calls) == 2 and manifest["status"] == "partial"
    assert [entry["attempt"] for entry in manifest["request_failures"]] == [1, 2]
