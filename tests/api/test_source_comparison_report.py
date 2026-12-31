import json

import pytest
from fastapi.testclient import TestClient

from herb_price_pipeline.api.app import create_app


URL = "/api/v1/sources/comparison"


@pytest.fixture
def sample():
    return {
        "generated": "2026-12-28 04:17",
        "groups": [{
            "herb": "当归", "market": "亳州市场", "origin": "甘肃", "spec": "散把",
            "units": {"zyctd": None, "kmzyw": "元/千克", "yt1998": None},
            "quotes": {"2026-12-26": {"zyctd": 30, "kmzyw": 33.5, "yt1998": 35},
                       "2026-12-27": {"zyctd": 30, "yt1998": 35}},
        }],
        "origins": [{
            "date": "2026-12-27", "product": "黄芪", "place": "河北保定市安国市",
            "price": "23.79", "unit": "元/斤", "url": "https://www.cnhnb.com/hangqing/huangqi/",
        }],
        "originCollected": "2026-12-28",
        "weekly": {
            "periods": [{"start": "2026-12-21", "end": "2026-12-25",
                         "url": "https://www.cnfin.com/zs-lb/detail/20261225/4514071_1.html"}],
            "items": [{"herb": "党参", "spec": "中条", "prices": [27.04]}],
        },
    }


def publish(path, payload):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        '<html><script>privateMarkup()</script><script type="application/json" id="source-data">'
        + body + '</script></html>', encoding="utf-8",
    )
    temporary.replace(path)


def test_read_public_payload_and_reload_after_replacement(monkeypatch, tmp_path, sample):
    report = tmp_path / "custom.html"
    monkeypatch.setenv("HERB_SOURCE_COMPARISON", str(report))
    client = TestClient(create_app())
    publish(report, sample)
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == sample
    assert response.headers["content-type"].startswith("application/json")
    assert "no-store" in response.headers["cache-control"]
    assert "privateMarkup" not in response.text
    sample["groups"][0]["quotes"]["2026-12-27"]["yt1998"] = 39
    publish(report, sample)
    assert client.get(URL).json() == sample
    report.unlink()
    assert client.get(URL).status_code == 503


def test_local_data_root_and_older_payload(monkeypatch, tmp_path, sample):
    monkeypatch.delenv("HERB_SOURCE_COMPARISON", raising=False)
    report = tmp_path / "daily_sources" / "comparison.html"
    report.parent.mkdir()
    app = create_app()
    app.state.data_root = tmp_path
    sample.pop("weekly")
    sample.update(origins=[], originCollected=None)
    publish(report, sample)
    assert TestClient(app).get(URL).json() == sample


def test_origin_selection_and_unit_verification(monkeypatch, tmp_path, sample):
    path = tmp_path / "comparison.html"
    monkeypatch.setenv("HERB_SOURCE_COMPARISON", str(path))
    sample["unitVerifiedOn"] = "2026-12-28"
    offers = [dict(source=source, unit="元/千克", spec="统", quotes={"2026-12-27": 10})
              for source in ("zyctd", "kmzyw", "yt1998")]
    sample["baskets"] = [dict(herb="麦冬", market="亳州市场", origin="湖北", offers=offers)]
    client = TestClient(create_app())
    publish(path, sample)
    assert client.get(URL).json() == sample
    offers.append(offers[0])
    publish(path, sample)
    assert client.get(URL).status_code == 503
    offers.pop()
    offers[0]["quotes"] = {"2026-12-26": 11}
    publish(path, sample)
    assert client.get(URL).status_code == 503


@pytest.mark.parametrize("issue", [
    "missing", "broken_html", "invalid_json", "unexpected_field", "bad_quote",
    "bad_source", "invalid_url", "weekly_length", "non_finite", "no_groups",
])
def test_missing_or_malformed_report_is_unavailable(monkeypatch, tmp_path, sample, issue):
    report = tmp_path / "private-folder-name.html"
    monkeypatch.setenv("HERB_SOURCE_COMPARISON", str(report))
    if issue == "broken_html":
        report.write_text("<html>privateMarkup</html>", encoding="utf-8")
    elif issue == "invalid_json":
        report.write_text('<script type="application/json" id="source-data">{</script>', encoding="utf-8")
    elif issue != "missing":
        if issue == "unexpected_field":
            sample["groups"][0]["secret"] = "privateMarkup"
        elif issue == "bad_quote":
            sample["groups"][0]["quotes"]["2026-12-26"]["yt1998"] = "privateMarkup"
        elif issue == "bad_source":
            sample["groups"][0]["quotes"]["2026-12-26"]["other"] = 2
        elif issue == "invalid_url":
            sample["origins"][0]["url"] = "javascript:privateMarkup()"
        elif issue == "weekly_length":
            sample["weekly"]["items"][0]["prices"] = [1, 2]
        elif issue == "non_finite":
            sample["weekly"]["items"][0]["prices"] = [float("nan")]
        elif issue == "no_groups":
            sample["groups"] = []
        publish(report, sample)
    response = TestClient(create_app()).get(URL)
    assert response.status_code == 503
    assert "no-store" in response.headers["cache-control"]
    assert "private-folder-name" not in response.text
    assert "privateMarkup" not in response.text
