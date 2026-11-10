import json
from pathlib import Path

import httpx
import pytest


def parent(tmp_path, status=200):
    from herb_price_pipeline.multisource.storage import digest
    root = tmp_path / "old"
    root.mkdir()
    content = b'{"data":[],"state":"ok"}'
    (root / "raw.json").write_bytes(content)
    request = dict(url="https://www.yt1998.com/price/historyPriceQ!getHistoryChandi.do", method="POST",
                   params=dict(ycnam="丹参", market="1"), encode_uri_depth=0, http_status=status,
                   raw_path="raw.json", sha256=digest(content), fetched_at="2026-10-29T01:00:00+00:00")
    (root / "manifest.json").write_text(json.dumps(dict(run_id="old", status="running", artifacts={"raw.json":digest(content)}, requests=[request])), encoding="utf-8")
    return root, request


def test_replay_uses_exact_raw_bytes_and_original_time_without_network(tmp_path):
    from herb_price_pipeline.multisource.replay_client import ReplayClient
    root, entry = parent(tmp_path)
    calls = []
    with ReplayClient([root], transport=httpx.MockTransport(lambda r: calls.append(r))) as client:
        response = client.fetch(entry["url"], entry["params"])
    assert not calls
    assert response.content == (root / "raw.json").read_bytes()
    assert response.extensions["original_fetched_at"] == entry["fetched_at"]
    assert response.extensions["replayed_from"]["run_id"] == "old"


def test_run_preserves_replayed_collection_time_in_saved_request(tmp_path):
    from datetime import date
    from herb_price_pipeline.multisource.expansion import _Run
    root = tmp_path / "output"
    (root / "raw").mkdir(parents=True)
    run = _Run(root, ["丹参"], ("yt1998",), date(2020, 1, 1), date(2026, 10, 29), None)
    response = httpx.Response(200, text="ok", request=httpx.Request("GET", "https://www.yt1998.com/"),
                              extensions=dict(original_fetched_at="2026-10-29T01:00:00+00:00",
                                              replayed_from=dict(run_id="parent", raw_path="raw.json")))
    _, entry = run.save_response("cached", response, "2026-10-29T02:00:00+00:00", None, 0, None)
    assert entry["fetched_at"] == "2026-10-29T01:00:00+00:00"
    assert entry["replayed_at"] == "2026-10-29T02:00:00+00:00"


def test_replay_miss_requests_network_and_does_not_reuse_other_parameters(tmp_path):
    from herb_price_pipeline.multisource.replay_client import ReplayClient
    root, entry = parent(tmp_path)
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=dict(state="ok", data=[dict(chandi="四川")]))
    with ReplayClient([root], transport=httpx.MockTransport(respond)) as client:
        response = client.fetch(entry["url"], dict(ycnam="麦冬", market="1"))
    assert len(calls) == 1
    assert "original_fetched_at" not in response.extensions


def test_replay_rejects_tampered_raw_or_blocked_parent(tmp_path):
    from herb_price_pipeline.multisource.replay_client import ReplayClient
    root, _ = parent(tmp_path)
    (root / "raw.json").write_text("changed")
    with pytest.raises(ValueError, match="hash"):
        ReplayClient([root])


def test_non_successful_response_is_never_replayed(tmp_path):
    from herb_price_pipeline.multisource.replay_client import ReplayClient
    root, entry = parent(tmp_path, 403)
    m = json.loads((root / "manifest.json").read_text())
    m["status"] = "blocked"
    (root / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ValueError, match="blocked"):
        ReplayClient([root])
