from datetime import date
import sqlite3

import pytest

from scripts import source_comparison as comparison


def test_origin_page_keeps_date_unit_and_county():
    html = """<title> 当归最新产地行情_当归产地行情数据 </title>
    <li class="market-list-item"><a href="/hangqing/cd-1/">
    <span class="time">2026-12-27</span><span class="product">当归</span>
    <span class="place">河北保定市安国市</span><span class="price">30.18元/斤</span></a></li>"""
    day = date(2026, 12, 28)
    assert comparison.parse_origin(html, "当归", day) == [
        dict(
            date="2026-12-27",
            product="当归",
            place="河北保定市安国市",
            price="30.18",
            unit="元/斤",
        )
    ]
    for bad in [
        html.replace("元/斤", "元/公斤"),
        html.replace("30.18", "0"),
        html + html,
        html.replace("12-27", "12-29"),
        html.replace("当归", "党参"),
        "请先登录",
    ]:
        with pytest.raises(ValueError):
            comparison.parse_origin(bad, "当归", day)


def test_comparison_requires_exact_identity_and_keeps_missing_dates():
    with sqlite3.connect(":memory:") as db:
        db.execute("""CREATE TABLE market_quotes_all
            (source, series_code, herb, market, origin, specification, frequency, period, price, unit)""")
        db.executemany(
            "INSERT INTO market_quotes_all VALUES(?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    "zyctd",
                    "a",
                    "当归",
                    "亳州药市",
                    "甘肃",
                    "散把",
                    "daily",
                    "2026-12-26",
                    40,
                    None,
                ),
                (
                    "kmzyw",
                    "b",
                    "当归",
                    "亳州市场",
                    "甘肃",
                    "散把",
                    "daily",
                    "2026-12-26",
                    41,
                    "元/千克",
                ),
                (
                    "kmzyw",
                    "b",
                    "当归",
                    "亳州市场",
                    "甘肃",
                    "散把",
                    "daily",
                    "2026-12-27",
                    42,
                    "元/千克",
                ),
                (
                    "yt1998",
                    "c",
                    "当归",
                    "亳州市场",
                    "甘肃",
                    "草把",
                    "daily",
                    "2026-12-27",
                    20,
                    None,
                ),
                (
                    "yt1998",
                    "d",
                    "当归",
                    "亳州市场",
                    "陕西",
                    "散把",
                    "daily",
                    "2026-12-27",
                    21,
                    None,
                ),
                (
                    "kmzyw",
                    "e",
                    "当归",
                    None,
                    "甘肃",
                    "散把",
                    "monthly",
                    "2026-12",
                    99,
                    "元/千克",
                ),
                (
                    "yt1998",
                    "f",
                    "当归",
                    "成都市场",
                    "甘肃",
                    "散把",
                    "daily",
                    "2026-12-27",
                    22,
                    None,
                ),
            ],
        )
        db.execute("ALTER TABLE market_quotes_all ADD COLUMN live INTEGER DEFAULT 1")
        db.execute("""INSERT INTO market_quotes_all VALUES
            ('zyctd','hidden','当归','亳州药市','甘肃','散把','daily','2026-12-27',99,NULL,0)""")
        groups = comparison.market_groups(db)
        assert len(groups) == 1
        group = groups[0]
        assert group["spec"] == "散把"
        assert group["quotes"]["2026-12-26"] == {"zyctd": 40, "kmzyw": 41}
        assert group["quotes"]["2026-12-27"] == {"kmzyw": 42}
        assert group["units"] == {"zyctd": None, "kmzyw": "元/千克"}
        db.execute(
            "INSERT INTO market_quotes_all SELECT * FROM market_quotes_all WHERE series_code='a'"
        )
        with pytest.raises(ValueError, match="ambiguous"):
            comparison.market_groups(db)


def test_report_does_not_embed_markup_as_executable_data(tmp_path, monkeypatch):
    template = tmp_path / "template.html"
    template.write_text("__SOURCE_DATA__", encoding="utf-8")
    monkeypatch.setattr(comparison, "TEMPLATE", template)
    body = comparison.render([{"name": "</script>"}], {}, date(2026, 12, 28))
    assert b"</script>" not in body
    weekly = comparison.json.loads(body)["weekly"]
    assert len(weekly["periods"]) == 3
    assert len(weekly["items"]) == 17
    assert all(len(item["prices"]) == 3 for item in weekly["items"])
    assert next(
        row["prices"]
        for row in weekly["items"]
        if row["herb"] == "党参" and row["spec"] == "中条"
    ) == [27.14, 25.69, 27.04]


def test_invalid_origin_batch_keeps_last_good_snapshot_and_stops_for_day(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(comparison, "BASE", tmp_path)
    old = {"day": "2026-12-27", "rows": []}
    comparison.write(tmp_path / "origin/latest.json", old)

    def failed(*args, **kwargs):
        raise ValueError("origin identity")

    monkeypatch.setattr(comparison, "origin_batch", failed)
    day = date(2026, 12, 28)
    assert comparison.update_origins(day, fetch=True) == (old, "origin identity")
    monkeypatch.setattr(
        comparison, "origin_batch", lambda *a, **k: pytest.fail("unexpected retry")
    )
    assert comparison.update_origins(day, fetch=True) == (old, "origin identity")


def test_serves_static_comparison_with_configured_data_root(tmp_path):
    from fastapi.testclient import TestClient
    from herb_price_pipeline.api.app import create_app

    app = create_app()
    app.state.data_root = tmp_path
    client = TestClient(app)
    path = "/source-reports/comparison.html"
    assert client.get(path).status_code == 404
    report = tmp_path / "daily_sources" / "comparison.html"
    report.parent.mkdir()
    report.write_text("offline comparison", encoding="utf-8")
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == "offline comparison"
