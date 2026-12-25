from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.api.workspace import install
from herb_price_pipeline.database.models import HerbDisplayConfig, PriceObservation, PriceSeries

PATH = "/api/v1/assistant"
END = date(2026, 1, 3)


@pytest.fixture
def local(monkeypatch, tmp_path, session_factory, catalog_data):
    monkeypatch.delenv("HERB_LOCAL_MODEL", raising=False)
    app = create_app(session_factory)
    install(app, tmp_path / "workspace")
    with TestClient(app, headers={"X-Herb-Client": "web"}) as client:
        yield client


def ask(client, question):
    response = client.request("POST", PATH, json={"question": question})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def quote(s, sid, days, price):
    s.add(PriceObservation(series_id=sid, quote_date=END - timedelta(days=days),
                           source_price=Decimal(price), unit_status="unknown"))


def test_only_local_and_validated(client, local):
    assert client.post(PATH, json={"question": "党参"}).status_code == 404
    for body in [{"question": " "}, {"question": "字" * 201}, {"question": "党参", "sql": ""}]:
        assert local.post(PATH, json=body).status_code == 422
    assert local.post(PATH, json={"question": "党参"}, headers={"X-Herb-Client": ""}).status_code == 403
    status = local.get(PATH).json()
    assert status["as_of"] == str(END) and status["herbs"] == ["党参", "黄芪"]
    assert status["markets"] == 2


def test_rank_exact_endpoints_primary_only(local, session_factory, catalog_data):
    with session_factory.begin() as s:
        quote(s, catalog_data.anguo_series_id, 30, "65")
        quote(s, catalog_data.bozhou_series_id, 30, "530")
        quote(s, catalog_data.huangqi_series_id, 29, "80")
        quote(s, catalog_data.huangqi_series_id, 0, "40")
    data = ask(local, "最近一个月哪些中药材跌幅最大？")
    assert data["intent"] == "down" and data["start"] == "2025-12-04"
    assert len(data["rows"]) == 1 and data["rows"][0]["change"] == -20
    assert "党参" in data["answer"] and "1 味" in data["note"]
    assert not ask(local, "近30天涨幅前五名")["rows"]
    assert ask(local, "近两天涨得最多的药材")["rows"][0]["change"] == 4


def test_trend_compare_and_gaps(local, session_factory, catalog_data):
    with session_factory.begin() as s:
        quote(s, catalog_data.anguo_series_id, 90, "65")
        quote(s, catalog_data.huangqi_series_id, 90, "40")
        quote(s, catalog_data.huangqi_series_id, 0, "50")
    data = ask(local, "黄芪和党参最近三个月的价格走势有什么不同？")
    assert data["intent"] == "trend" and data["start"] == "2025-10-05"
    assert [r["change"] for r in data["rows"]] == [25, -20]
    assert "45.00 个百分点" in data["answer"]
    points = data["rows"][0]["points"]
    assert len(points) == 91 and points[:2] == [40, None] and points[-1] == 50
    assert ask(local, "亳州党参近7天走势")["rows"][0]["change"] is None


def test_comparable_tied_markets_only(local, session_factory, catalog_data):
    data = ask(local, "四个市场中，哪个市场的党参价格最低？")
    assert data["intent"] == "market" and "安国药市" in data["answer"]
    assert [r["price"] for r in data["rows"]] == [52, 53]
    assert "2 个市场" in data["answer"]
    with session_factory.begin() as s:
        for sid in (catalog_data.anguo_series_id, catalog_data.bozhou_series_id):
            quote(s, sid, -1, "55")
    tied = ask(local, "党参哪里最便宜")
    assert "并列最低" in tied["answer"] and "亳州药市" in tied["answer"]
    with session_factory.begin() as s:
        s.get(PriceSeries, catalog_data.bozhou_series_id).source_unit = "other"
    assert not ask(local, "党参各市场比价")["rows"]


def test_anomalies_include_non_primary_and_no_future_reference(local, session_factory, catalog_data):
    assert "不足" in ask(local, "近期有异动吗")["answer"]
    with session_factory.begin() as s:
        for day in range(3, 65):
            quote(s, catalog_data.bozhou_series_id, day, "49")
    result = ask(local, "哪些药材近期出现了异常波动？")
    assert result["intent"] == "anomaly" and result["start"] == "2025-12-05"
    assert [(r["market"], r["date"], r["change"]) for r in result["rows"]] == [
        ("亳州药市", str(END), 6)
    ]
    assert "3sigma" in result["rows"][0]["rules"] and "人工" in result["note"]
    assert not ask(local, "安国药市党参最近有异动吗")["rows"]


def test_hidden_series_cannot_shift_window(local, session_factory, catalog_data):
    with session_factory.begin() as s:
        s.get(HerbDisplayConfig, catalog_data.huangqi_id).public_visible = False
        quote(s, catalog_data.huangqi_series_id, -3, "40")
    assert ask(local, "党参走势")["as_of"] == str(END)
    assert ask(local, "黄芪走势")["intent"] == "help"


@pytest.mark.parametrize("question", [
    "哪个市场最低？", "党参明天会涨吗", "党参最近三年走势", "预测下周价格", "天气如何",
    "人参价格走势", "党参和人参对比走势", "党参近30天哪个市场最低", "上个月跌幅排行",
    "人参近期有异动吗", "人参跌幅最大吗", "党参和黄芪的功效", "党参近半年价格变化",
    "党参近今天的走势", "党参9月价格走势", "党参最近一个月的平均价格", "人参和党参价格对比",
    "党参和黄芪和人参近期走势", "党参安国和亳州近一个月对比", "党参2月3日价格",
    "最近人参有没有异动", "党参统货价格走势", "党参近七天和近两个月的走势",
    "党参和黄芪哪个价格最高", "近一周哪些药材涨跌幅最大", "党参市场价格的原因",
])
def test_clarify_instead_of_guessing(local, question):
    data = ask(local, question)
    assert data["intent"] == "help" and data["answer"] and not data["rows"]


def test_local_model_classifies_only_and_falls_back(local, monkeypatch):
    monkeypatch.setenv("HERB_LOCAL_MODEL", "qwen2.5:3b")
    replies = iter(['{"intent":"market"}', '{"intent":"down"}', '{"sql":"bad"}', None])

    def generate(client, endpoint, *, json):
        assert endpoint == "http://127.0.0.1:11434/api/generate"
        assert "党参" not in json["prompt"] and "中条" not in json["prompt"]
        reply = next(replies)
        if reply is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, request=httpx.Request("POST", endpoint),
                              json={"done": True, "response": reply})

    monkeypatch.setattr(httpx.Client, "post", generate)
    data = ask(local, "想看看党参在哪儿更划算")
    assert data["mode"] == "local" and data["intent"] == "market"
    for _ in range(3):
        data = ask(local, "党参价格走势")
        assert data["mode"] == "rules" and data["intent"] == "trend" and data["notice"]


@pytest.mark.parametrize(("question", "intent"), [
    ("最近一个月哪几味药跌得最厉害", "down"),
    ("过去三个月什么中药材跌幅最高？", "down"),
    ("近一个月哪些药材涨幅最高", "up"),
    ("最近哪些药材价格波动比较大", "anomaly"),
    ("近七日涨幅榜", "up"),
    ("最近党参跌了多少", "trend"),
    ("过去1周党参和黄芪走势对比", "trend"),
    ("对比党参和黄芪的走势", "trend"),
    ("党参在安国和亳州哪个更便宜", "market"),
    ("最近一个月有没有波动异常的药材", "anomaly"),
])
def test_variants(local, question, intent):
    assert ask(local, question)["intent"] == intent


def test_tied_cutoff_and_positive_rank(local, session_factory, catalog_data):
    with session_factory.begin() as s:
        quote(s, catalog_data.huangqi_series_id, 2, "25")
        quote(s, catalog_data.huangqi_series_id, 0, "26")
    rows = ask(local, "近两天涨幅前一名")["rows"]
    assert [r["change"] for r in rows] == [4, 4]


def test_incomplete_coverage(local, session_factory, catalog_data):
    with session_factory.begin() as s:
        quote(s, catalog_data.anguo_series_id, -1, "70")
    assert not ask(local, "党参哪个市场最便宜")["rows"]


def test_specific_price_and_highest_market(local):
    assert "52 元" in ask(local, "党参现在多少钱？")["answer"]
    answer = ask(local, "哪个市场的党参最贵？")["answer"]
    assert "亳州药市最高" in answer and "53 元" in answer
