import pytest
from fastapi.testclient import TestClient

from herb_price_pipeline.api.app import create_app

BASE = "/api/v1/workspace"
USER = {"name": "测试人员", "password": "temporary-test-password"}
HEADERS = {"X-Herb-Client": "web"}


@pytest.fixture
def site(tmp_path, session_factory, catalog_data):
    from herb_price_pipeline.api.workspace import install

    app = create_app(session_factory)
    install(app, tmp_path)
    with TestClient(app, headers=HEADERS) as client:
        yield client


@pytest.fixture(autouse=True)
def offline_by_default(monkeypatch):
    monkeypatch.delenv("HERB_LOCAL_MODEL", raising=False)


@pytest.fixture
def analyst(site, tmp_path):
    from herb_price_pipeline.api.workspace import grant_admin

    assert site.post(BASE + "/register", json=USER).is_success
    assert site.post(BASE + "/brief/preview").status_code == 403
    grant_admin(tmp_path, USER["name"])
    account = dict(USER, name="分析人员")
    site.post(BASE + "/register", json=account)
    site.post(BASE + "/login", json=USER)
    assert site.post(BASE + "/users/2", json={"role": "analyst", "enabled": True}).is_success
    assert site.post(BASE + "/login", json=account).is_success
    return site


def test_local_brief_requires_review(analyst, monkeypatch):
    import httpx

    calls = []
    monkeypatch.setenv("HERB_LOCAL_MODEL", "qwen2.5:3b")

    def generate(client, url, *, json):
        calls.append(url)
        assert json["model"] == "qwen2.5:3b"
        assert "主品规" in json["prompt"] and USER["name"] not in json["prompt"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"done": True, "response": "部分品规缺报，解读时需留意样本范围。"})

    monkeypatch.setattr(httpx.Client, "post", generate)
    draft = analyst.request("POST", BASE + "/brief/preview").json()
    assert draft["mode"] == "local" and "样本范围" in draft["text"]
    assert analyst.get(BASE).json()["brief"] is None
    assert analyst.request("POST", BASE + "/brief").status_code == 409
    body = {"draft_id": draft["draft_id"]}
    assert analyst.request("POST", BASE + "/brief", json=body).is_success
    assert analyst.get(BASE).json()["brief"]["text"] == draft["text"]
    assert analyst.request("POST", BASE + "/brief", json=body).status_code == 409
    assert calls == ["http://127.0.0.1:11434/api/generate"]


@pytest.mark.parametrize("reply", [None, {}, {"response": "预计涨幅为80%"}, {"response": "  "},
                                    {"response": "建议买入"}, {"response": "观察报价", "done": False}])
def test_model_failure_keeps_facts_private_until_review(analyst, monkeypatch, reply):
    import httpx

    monkeypatch.setenv("HERB_LOCAL_MODEL", "qwen2.5:3b")

    def fail(client, url, *, json):
        if reply is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, request=httpx.Request("POST", url), json={"done": True, **reply})

    monkeypatch.setattr(httpx.Client, "post", fail)
    draft = analyst.request("POST", BASE + "/brief/preview").json()
    assert draft["mode"] == "template" and draft["notice"]
    assert "主品规" in draft["text"] and "80%" not in draft["text"]
    assert analyst.get(BASE).json()["brief"] is None


def test_superseded_or_stale_preview_cannot_publish(analyst, monkeypatch):
    from herb_price_pipeline.api import alerts

    old, new = [analyst.post(BASE + "/brief/preview").json() for _ in range(2)]
    assert old["mode"] == new["mode"] == "template"
    assert analyst.post(BASE + "/brief", json={"draft_id": old["draft_id"]}).status_code == 409
    monkeypatch.setattr(alerts, "facts", lambda *_: ("2027-01-01", "行情已更新", "新摘要"))
    assert analyst.post(BASE + "/brief", json={"draft_id": new["draft_id"]}).status_code == 409
    assert analyst.get(BASE).json()["brief"] is None


def test_public_quality(session_factory, catalog_data):
    from herb_price_pipeline.api.quality import quality

    with session_factory() as session:
        report = quality(session)
    assert report["observations"] == 6
    assert report["unknown_units"] == 3
    assert report["empty"] == 1
    assert report["invalid_primary"] == 0
    assert report["duplicates"] == report["missing_days"] == 0


def test_public_scan_reuses_only_unpersonalized_events(site, tmp_path, session_factory, catalog_data, monkeypatch):
    from herb_price_pipeline.api import alerts
    from herb_price_pipeline.api.live_reads import PublicStats
    from tests.api.test_anomalies import prices, replace_observations

    db = tmp_path / "market.sqlite3"
    db.write_bytes(b"first")
    sid = catalog_data.anguo_series_id
    replace_observations(session_factory, sid, prices(last="110"))
    site.app.state.public_alerts = PublicStats(db)
    scans = []
    original = alerts._scan

    def record(*args):
        scans.append(1)
        return original(*args)

    monkeypatch.setattr(alerts, "_scan", record)
    assert site.post(BASE + "/register", json=USER).is_success
    response = site.get(BASE)
    assert response.headers["cache-control"] == "no-store"
    first = response.json()["alerts"][0]
    assert not first["watched"]
    assert site.post(BASE + "/watch", json={"series_id": sid, "threshold": 5}).is_success
    assert site.get(BASE).json()["alerts"][0]["watched"]
    assert len(scans) == 1
    assert site.post(BASE + "/feedback", json={"event": first["key"], "note": "我的反馈"}).is_success
    assert site.get(BASE).json()["alerts"][0]["feedback"] == ["我的反馈"]
    assert len(scans) == 2  # POST validates against the live quote store.
    assert site.post(BASE + "/register", json=dict(USER, name="第二位读者")).is_success
    second = site.get(BASE).json()["alerts"][0]
    assert second["feedback"] == [] and not second["watched"]
    assert len(scans) == 2
    replace_observations(session_factory, sid, prices(last="100"))
    db.write_bytes(b"changed")
    assert site.get(BASE).json()["alerts"] == []
    assert len(scans) == 3
    assert site.get(BASE, headers={"Cache-Control": "no-cache"}).is_success
    assert len(scans) == 4
    (tmp_path / "market.sqlite3-wal").touch()
    assert site.get(BASE).is_success and site.get(BASE).is_success
    assert len(scans) == 6


def test_workspace_is_opt_in(client):
    assert client.get(BASE).status_code == 404


def test_role_and_session_lifecycle(site, tmp_path):
    from herb_price_pipeline.api.workspace import grant_admin

    assert site.get(BASE).status_code == 401
    assert site.post(BASE + "/register", json={**USER, "role": "admin"}).status_code == 422
    assert site.post(BASE + "/register", json=USER).status_code == 200
    assert site.get(BASE).json()["user"]["role"] == "reader"
    assert site.post(BASE + "/users/1", json={"role": "admin", "enabled": True}).status_code == 403
    grant_admin(tmp_path, USER["name"])
    assert site.get(BASE).status_code == 401
    assert site.post(BASE + "/login", json=USER).status_code == 200
    dashboard = site.get(BASE).json()
    assert dashboard["user"]["role"] == "admin"
    assert "password" not in str(dashboard)
    assert site.post(BASE + "/users/1", json={"role": "reader", "enabled": True}).status_code == 409
    assert site.post(BASE + "/logout").status_code == 200
    assert site.get(BASE).status_code == 401


def test_dictionary_and_permissions(site, tmp_path, catalog_data):
    from herb_price_pipeline.api.workspace import grant_admin

    site.post(BASE + "/register", json=USER)
    grant_admin(tmp_path, USER["name"])
    other = dict(USER, name="数据维护员")
    site.post(BASE + "/register", json=other)
    site.post(BASE + "/login", json=USER)
    item = {"series_id": catalog_data.anguo_series_id, "category": "根茎类", "note": "重量单位待核实"}
    assert site.post(BASE + "/dictionary", json=item).status_code == 403
    assert site.post(BASE + "/users/2", json={"role": "data", "enabled": True}).status_code == 200
    site.post(BASE + "/login", json=other)
    assert site.post(BASE + "/dictionary", json=item).status_code == 200
    result = site.get(BASE).json()
    assert result["quality"]["observations"] == 6
    assert result["dictionary"][0]["note"] == item["note"]
    assert "users" not in result
    assert site.post(BASE + "/dictionary", json={**item, "series_id": 999}).status_code == 404


def test_task_permissions_and_password(site):
    site.post(BASE + "/register", json=USER)
    assert site.post(BASE + "/collect").status_code == 403
    assert site.post(BASE + "/brief").status_code == 403
    assert (
        site.post(
            BASE + "/password", json={"old": USER["password"], "new": "new-password-01"}
        ).status_code
        == 200
    )
    assert site.get(BASE).status_code == 401
    assert site.post(BASE + "/login", json=USER).status_code == 401


def test_monthly_and_analysis(site, session_factory, catalog_data):
    from herb_price_pipeline.api.research import research

    with session_factory() as session:
        result = research(session, site.app.state.workspace.parent)
    assert result["monthly"] == []
    assert result["summary"]["up"] == 1
    assert result["summary"]["flat"] == result["summary"]["down"] == 0


def test_subscription_and_review(site, tmp_path, session_factory, catalog_data):
    from tests.api.test_anomalies import prices, replace_observations
    from herb_price_pipeline.api.workspace import grant_admin

    sid = catalog_data.anguo_series_id
    replace_observations(session_factory, sid, prices(last="110"))
    site.post(BASE + "/register", json=USER)
    assert site.post(BASE + "/watch", json={"series_id": sid, "threshold": 8}).status_code == 200
    data = site.get(BASE).json()
    assert len(data["alerts"]) == 1
    event = data["alerts"][0]
    assert event["watched"] and event["change_percent"] == "10.00"
    body = {"event": event["key"], "status": "confirmed", "note": "核实"}
    assert site.post(BASE + "/review", json=body).status_code == 403
    assert (
        site.post(BASE + "/feedback", json={"event": event["key"], "note": "已查看"}).status_code == 200
    )
    grant_admin(tmp_path, USER["name"])
    analyst = dict(USER, name="分析人员")
    site.post(BASE + "/register", json=analyst)
    site.post(BASE + "/login", json=USER)
    site.post(BASE + "/users/2", json={"role": "analyst", "enabled": True})
    site.post(BASE + "/login", json=analyst)
    assert site.post(BASE + "/review", json=body).status_code == 200
    alert = site.get(BASE).json()["alerts"][0]
    assert alert["status"] == "confirmed" and not alert["watched"]
    assert alert["feedback"] == ["已查看"]
    assert site.post(BASE + "/brief").json()["mode"] == "template"
    assert site.get(BASE).json()["brief"]["text"]


def test_excel(site, catalog_data):
    import zipfile
    import io

    r = site.get("/api/v1/exports/prices.xlsx", params={"series_id": catalog_data.anguo_series_id})
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as book:
        assert book.read("xl/worksheets/sheet1.xml").count(b"<row ") == 4
    assert site.get("/api/v1/exports/prices.xlsx?series_id=999").status_code == 404


def test_model_input_is_closed_and_contiguous():
    from scripts.build_insights import window, explore
    import pandas as pd
    import numpy as np

    months = pd.period_range("2024-01", periods=25, freq="M")
    prices = pd.DataFrame({str(i): np.arange(25) + i + 1 for i in range(6)}, index=months)
    assert window(prices, ["1"], months[-2])[-1, 0] == 25
    result = explore(prices)
    assert len(result["points"]) == 6
    assert sum(result["importance"].values()) == pytest.approx(1)
    prices.loc[months[-3], "1"] = None
    with pytest.raises(ValueError):
        window(prices, ["1"], months[-2])


def test_single_port_and_no_access_to_raw_files(tmp_path):
    from scripts.serve_live_api import mount_site

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("test build")
    app = create_app()
    mount_site(app, tmp_path)
    with TestClient(app) as browser:
        assert browser.get("/research").text == "test build"
        assert browser.get("/source-comparison").text == "test build"
        assert browser.get("/workspace").text == "test build"
        assert browser.get("/data/live/market.sqlite3").status_code == 404


def test_research_update_rules(tmp_path):
    from scripts.build_insights import needs_monthly

    assert needs_monthly(tmp_path, "new")
    (tmp_path / "current.json").write_text('{"input":"new"}')
    assert not needs_monthly(tmp_path, "new")
    assert needs_monthly(tmp_path, "revised")


def test_live_comparison_uses_closed_months_only():
    import pandas as pd
    from scripts.build_insights import comparison_inputs
    from herb_price_pipeline.training.monthly_baseline import IDENTITY

    calendar = pd.period_range("2020-01", "2026-12", freq="M")
    prices = pd.DataFrame({"z": range(1, 85)}, index=calendar)
    identity = pd.DataFrame([{k: "z" for k in IDENTITY}])
    history, samples, row = comparison_inputs(prices, identity, calendar[-2], 3)
    assert history.month.max() == samples.target_month[samples.eligible].max() == "2026-11"
    assert row["target_month"] == "2027-02" and row["lag_0"] == 83 and row["lag_11"] == 72
    assert "actual" not in row


def test_series_profile_preserves_dimensions(site, catalog_data):
    response = site.get("/api/v1/profile/" + str(catalog_data.anguo_series_id))
    assert response.status_code == 200
    profile = response.json()
    assert profile["identity"]["herb"] == "党参" and profile["identity"]["market"] == "安国药市"
    assert profile["monthly"] == [] and profile["seasonality"] == []
    assert len(profile["comparison"]["markets"]) == 2
    assert site.get("/api/v1/profile/999").status_code == 404


def test_issued_forecast_uses_first_pre_month_issue_only(tmp_path):
    import json
    import pandas as pd
    from scripts.build_insights import score_issued

    prices = pd.DataFrame({"code": [11.0]}, index=pd.period_range("2027-02", periods=1, freq="M"))
    for i, target in enumerate(("2027-02", "2027-02", "2027-01")):
        (tmp_path / f"{i}.json").write_text(
            json.dumps(
                {
                    "created": f"2027-01-0{i + 1}T00:00:00+00:00",
                    "monthly": [
                        {
                            "month": "2026-11",
                            "target": target,
                            "code": "code",
                            "horizon": 3,
                            "forecast": {"last_value": 10 + i},
                        }
                    ],
                }
            )
        )
    result = score_issued(tmp_path, prices)
    assert len(result) == 1 and result[0]["mae"] == 1 and result[0]["count"] == 1


def test_overlapping_requests_have_independent_read_only_connections(tmp_path):
    import sqlite3
    from sqlalchemy.exc import OperationalError
    from scripts.serve_live_api import live_engine

    market = tmp_path / "market.sqlite3"
    with sqlite3.connect(market) as db:
        db.execute("create table prices(id INTEGER)")
    db.close()
    engine = live_engine(market)
    try:
        with engine.connect() as first, engine.connect() as second:
            assert first.connection.driver_connection is not second.connection.driver_connection
            with pytest.raises(OperationalError, match="readonly"):
                second.exec_driver_sql("insert into prices values (1)")
            assert first.exec_driver_sql("select count(*) from prices").scalar_one() == 0
    finally:
        engine.dispose()

def test_flat_primary_quotes_and_historical_events_remain_distinct(monkeypatch):
    import httpx
    from herb_price_pipeline.api import alerts

    monkeypatch.setenv("HERB_LOCAL_MODEL", "qwen2.5:3b")
    monkeypatch.setattr(alerts, "research", lambda *_: {
        "summary": dict(day="2026-12-24", up=0, down=0, flat=30, missing=0),
        "monthly": [],
    })
    monkeypatch.setattr(alerts, "catalog", lambda *_: [])
    monkeypatch.setattr(alerts, "events", lambda *_: [
        dict(date="2026-12-24", herb="白芷", market="荷花池药市", change_percent="-16.67")
    ])
    day, message, context = alerts.facts(None, None)
    assert "30 味持平" in message and "-16.67%" in message
    assert "全部持平" in context and "有统计异动" in context

    def respond(client, url, *, json):
        assert "白芷" not in json["prompt"] and "16.67" not in json["prompt"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"done": True, "response": "主品规普遍下跌。"})
    monkeypatch.setattr(httpx.Client, "post", respond)
    result = alerts.generate(day, message, context)
    assert result["mode"] == "template"
    assert result["text"] == message

def test_anomaly_reading_is_bound_to_event_and_excludes_future_data(
    site, monkeypatch, session_factory, catalog_data,
):
    import httpx
    from tests.api.test_anomalies import prices, replace_observations

    sid = catalog_data.anguo_series_id
    rows = prices(100, "120")
    replace_observations(session_factory, sid, rows)
    monkeypatch.setenv("HERB_LOCAL_MODEL", "qwen2.5:3b")
    report = site.get("/api/v1/anomalies/report", params={"series_id": sid})
    assert report.status_code == 200
    event = report.json()["items"][0]
    site.post(BASE + "/register", json=USER)
    inbox = site.get(BASE).json()
    assert inbox["alerts"][0]["risk"] == event["risk"]
    assert inbox["alerts"][0]["follow_up"] == event["follow_up"]
    assert inbox["alert_end"] == event["date"]
    url = f"/api/v1/profile/{sid}/anomalies/{event['date']}"
    version = {"version": event["risk"]["version"]}
    reply = "最新报价与七天前、三十天前和九十天前相比均上涨。"

    def generate(client, url, *, json):
        assert "120" not in json["prompt"] and "党参" not in json["prompt"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"done": True, "response": reply})

    monkeypatch.setattr(httpx.Client, "post", generate)
    result = site.request("POST", url, json=version).json()
    assert result["mode"] == "local" and "异动日报价" in result["text"]
    reply = "最新报价与七天前、三十天前和九十天前相比均下跌。"
    assert site.request("POST", url, json=version).json()["mode"] == "template"
    replace_observations(session_factory, sid, prices(100, "130"))
    assert site.request("POST", url, json=version).status_code == 409
    assert site.request("POST", url, json=version, headers={"X-Herb-Client": ""}).status_code == 403
