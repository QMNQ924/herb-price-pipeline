from pathlib import Path

import pytest


def km_page(site="亳州", *, origin="四川", extra=""):
    return (
        f'<script>var drug_name="麦冬";var drug_standard="统";'
        f'var drug_origin="{origin}";var drug_site="{site}";'
        'var measureunit="元/千克";</script>' + extra
    )


def spec_link(path="/jiage/history_price_0038-0001-01.html", *, herb="麦冬", code="0038-0001"):
    return (
        f'<a href="{path}"><dd class="spec-active" '
        f"onclick=\"setdata('{herb}','统','四川',$(this),'A-001','{code}')\">统/四川</dd></a>"
    )


@pytest.mark.parametrize("site,market", [
    ("亳州", "亳州市场"), ("安国", "安国市场"), ("玉林", "玉林市场"),
    ("普宁", "普宁市场"), ("廉桥", "廉桥市场"), ("成都荷花池", "成都市场"),
])
def test_km_identity_accepts_official_markets_and_verifies_visible_label(site, market):
    from herb_price_pipeline.multisource.parsers import km_identity
    page = km_page(site, extra=f'<a data-site="{site}">{market}</a>')
    assert km_identity(page, "麦冬")["market"] == market


def test_km_default_market_identity_id_is_unchanged_and_monthly_has_no_market():
    from herb_price_pipeline.multisource.parsers import km_identity, with_id
    expected = with_id(dict(source="kmzyw", herb="麦冬", market="亳州市场", origin="四川",
                            specification="统", frequency="daily", unit="元/千克", quote_type="market_quote"))
    assert km_identity(km_page(), "麦冬") == expected
    assert km_identity(km_page(), "麦冬", "monthly")["market"] == ""


@pytest.mark.parametrize("page", [
    km_page("未知"), km_page(""),
    km_page("安国", extra='<a data-site="安国">亳州市场</a>'),
    km_page("成都荷花池", extra='<a data-site="成都荷花池">未知市场</a>'),
])
def test_km_identity_rejects_unknown_or_mismatched_market(page):
    from herb_price_pipeline.multisource.parsers import km_identity
    with pytest.raises(ValueError, match="market identity"):
        km_identity(page, "麦冬")


def test_km_links_are_ordered_unique_and_limited_to_validated_herb_prefix():
    from herb_price_pipeline.multisource.discovery import km_price_links
    page = km_page(extra=spec_link() + '''
        <a href="/jiage/month_price_0038-0002.html">月</a>
        <a href="https://www.kmzyw.com.cn/jiage/history_price_0038-0002-02.html">安国</a>
        <a href="//www.kmzyw.com.cn/jiage/history_price_0038-0002-02.html">重复</a>
        <a href="history_price_0038-0003-04.html">玉林</a>
        <a href="/jiage/history_price_0118-0001-01.html">丹参侧栏</a>
        <a href="https://evil.example/jiage/month_price_0038-0009.html">外站</a>
        <a href="javascript:open('/jiage/month_price_0038-0008.html')">脚本</a>
        <a href="https://www.kmzyw.com.cn@evil.example/jiage/month_price_0038-0007.html">伪装</a>
        <a href="/jiage/history_price_0038-0001.html">无市场代码</a>
        <a href="/jiage/month_price_0038-0001.html?next=evil">查询参数</a>
        <script>var ignored='<a href="/jiage/month_price_0038-0006.html">';</script>
    ''')
    assert km_price_links(page, "麦冬") == [
        "/jiage/history_price_0038-0001-01.html", "/jiage/month_price_0038-0002.html",
        "/jiage/history_price_0038-0002-02.html", "/jiage/history_price_0038-0003-04.html",
    ]


def test_km_links_require_page_identity_and_evidence_for_herb_prefix():
    from herb_price_pipeline.multisource.discovery import km_price_links
    with pytest.raises(ValueError, match="identity"):
        km_price_links(km_page(extra=spec_link()), "丹参")
    with pytest.raises(ValueError, match="prefix"):
        km_price_links(km_page(extra='<a href="/jiage/history_price_0038-0001-01.html">价格</a>'), "麦冬")
    with pytest.raises(ValueError, match="prefix"):
        km_price_links(km_page(extra=spec_link(herb="丹参")), "麦冬")
    with pytest.raises(ValueError, match="prefix"):
        km_price_links(km_page(extra=spec_link(path="/jiage/history_price_0118-0001-01.html")), "麦冬")


def test_km_links_support_monthly_page_without_drug_site():
    from herb_price_pipeline.multisource.discovery import km_price_links
    page = km_page(extra=spec_link(path="/jiage/month_price_0038-0001.html")).replace('var drug_site="亳州";', "")
    assert km_price_links(page, "麦冬") == ["/jiage/month_price_0038-0001.html"]


def test_saved_km_pages_discover_only_their_verified_variety():
    import json
    from herb_price_pipeline.multisource.discovery import km_price_links
    root = Path(__file__).parents[1] / "data/multisource/20261029T043300928765Z"
    if not root.exists():
        pytest.skip("local real-page evidence is not distributed")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    checked = 0
    for entry in manifest["series"]:
        if entry["source"] != "kmzyw":
            continue
        evidence = entry["identity_evidence"]
        page = (root / evidence).read_text(encoding="utf-8")
        links = km_price_links(page, entry["herb"])
        assert links
        prefixes = {link.split("price_")[1][:4] for link in links}
        assert len(prefixes) == 1
        checked += 1
    assert checked > 0


def yt_page(source_herb="怀牛膝", *, botanical="Achyranthes bidentata Bl."):
    return (
        f'亳州市场 {botanical}<script>$.ajax({{url:"/price/historyPriceQ!getHistoryPrice.do",'
        f'data:{{ycnam:"{source_herb}",guige:"统",chandi:"河南",market:"1"}}}})</script>'
    )


def test_yt_niuxi_alias_requires_botanical_evidence_and_preserves_canonical_hash():
    from herb_price_pipeline.multisource.parsers import yt_identity, with_id
    result = yt_identity(yt_page(), "牛膝")
    assert result["herb"] == "牛膝"
    assert result["source_herb"] == "怀牛膝"
    assert "Achyranthes bidentata" in result["alias_basis"]
    assert result["series_id"] == with_id(dict(result, source_herb="ignored"))["series_id"]


@pytest.mark.parametrize("source_herb,botanical", [
    ("怀牛膝", ""), ("川牛膝", "Achyranthes bidentata Bl."),
    ("土牛膝", "Achyranthes bidentata Bl."), ("怀牛膝", "Achyranthes bidentatax"),
])
def test_yt_niuxi_alias_rejects_other_species_or_missing_evidence(source_herb, botanical):
    from herb_price_pipeline.multisource.parsers import yt_identity
    with pytest.raises(ValueError, match="identity"):
        yt_identity(yt_page(source_herb, botanical=botanical), "牛膝")


def test_yt_alias_payload_uses_exact_source_name():
    from datetime import date
    from herb_price_pipeline.multisource.parsers import parse_yt, yt_identity
    identity = yt_identity(yt_page(), "牛膝")
    payload = dict(state="ok", ycnam="怀牛膝", guige="统", chandi="河南", market="1",
                   data=[dict(Date_time="2024-01-01", DayCapilization="10")])
    rows, _ = parse_yt(payload, identity, date(2024, 1, 1), date(2024, 1, 2))
    assert rows == [dict(quote_date="2024-01-01", price="10")]
    payload["ycnam"] = "牛膝"
    with pytest.raises(ValueError, match="identity"):
        parse_yt(payload, identity, date(2024, 1, 1), date(2024, 1, 2))


def test_saved_yt_niuxi_alias_matches_botanical_evidence():
    from herb_price_pipeline.multisource.parsers import yt_identity
    path = Path(__file__).parents[1] / "data/source_probes/thirty-herb-expansion-20261029/yt-niuxi.html"
    if not path.exists():
        pytest.skip("local real-page evidence is not distributed")
    assert yt_identity(path.read_text(encoding="utf-8"), "牛膝")["source_herb"] == "怀牛膝"
