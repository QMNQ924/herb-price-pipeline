import json
from urllib.parse import parse_qs

import httpx
import pytest

from herb_price_pipeline.multisource.client import PublicClient
from herb_price_pipeline.multisource.expansion import collect_expanded
from herb_price_pipeline.multisource.storage import digest, load_verified_batch
from test_multisource_expansion import respond, yt_page


def km_parent(tmp_path):
    def partial(request):
        if request.url.path.endswith("price_history_todaylist.jsp") and "安国" in parse_qs(request.content.decode()).get("site", [""])[0]:
            # KM uses one encodeURI layer before normal form encoding.
            return httpx.Response(500, text="temporary server error")
        if request.url.path.endswith("price_history_todaylist.jsp") and "%E5%AE%89%E5%9B%BD" in parse_qs(request.content.decode()).get("site", [""])[0]:
            return httpx.Response(500, text="temporary server error")
        return respond(request)
    with PublicClient(transport=httpx.MockTransport(partial), sleeper=lambda _: None) as client:
        parent = collect_expanded(["丹参"], yt_pages={}, sources=("kmzyw",),
                                  output_root=tmp_path / "parents", client=client,
                                  progress=lambda *a, **k: None)
    assert json.loads((parent / "manifest.json").read_text(encoding="utf-8"))["status"] == "partial"
    return parent


def install_transport(monkeypatch, responder):
    import herb_price_pipeline.multisource.repair as repair
    monkeypatch.setattr(repair, "PublicClient", lambda: PublicClient(transport=httpx.MockTransport(responder), sleeper=lambda _: None))
    return repair


def test_km_repair_targets_only_failed_page_and_roundtrip_verifies(tmp_path, monkeypatch):
    parent = km_parent(tmp_path)
    before = {p.name: digest(p.read_bytes()) for p in parent.iterdir() if p.is_file()}
    calls = []
    def repaired(request):
        calls.append(request.url.path)
        return respond(request)
    repair = install_transport(monkeypatch, repaired)
    root = repair.repair_candidates(parent, tmp_path / "repairs", progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert manifest["status"] == "complete" and frame.market.tolist() == ["安国市场"]
    assert "/jiage/history_price_0118-0001-02.html" in calls
    assert not any("-01.html" in path or path.endswith("data.jsp") for path in calls)
    assert manifest["repair_attempt"] == 1
    assert manifest["repair_parent"]["manifest_sha256"] == before["manifest.json"]
    assert manifest["repair_parent"]["quality_sha256"] == before["quality.json"]
    assert len(manifest["repair_targets"]) == 1
    assert before == {p.name: digest(p.read_bytes()) for p in parent.iterdir() if p.is_file()}
    with pytest.raises(ValueError, match="already"):
        repair.repair_candidates(parent, tmp_path / "repairs", progress=lambda *a, **k: None)
    with pytest.raises(ValueError, match="repair"):
        repair.repair_candidates(root, tmp_path / "again", progress=lambda *a, **k: None)
    assert not (tmp_path / "again").exists()


def test_repair_discovers_previously_unseen_links_from_recovered_page(tmp_path, monkeypatch):
    from test_multisource_expansion import km_page
    parent = km_parent(tmp_path)
    calls = []
    def repaired(request):
        calls.append(request.url.path)
        if request.url.path.endswith("-02.html"):
            return httpx.Response(200, text=km_page("安国", "02") +
                                  '<a href="/jiage/history_price_0118-0001-04.html" data-site="玉林">玉林市场</a>')
        if request.url.path.endswith("-04.html"):
            return httpx.Response(200, text=km_page("玉林", "04"))
        return respond(request)
    repair = install_transport(monkeypatch, repaired)
    root = repair.repair_candidates(parent, tmp_path / "repairs", progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert manifest["status"] == "complete"
    assert set(frame.market) == {"安国市场", "玉林市场"}
    assert "/jiage/history_price_0118-0001-04.html" in calls
    assert not any(path.endswith("-01.html") for path in calls)


def test_repair_rejects_blocked_parent_without_output(tmp_path):
    from herb_price_pipeline.multisource.repair import repair_candidates
    parent = km_parent(tmp_path)
    manifest = json.loads((parent / "manifest.json").read_text(encoding="utf-8"))
    manifest["status"] = "blocked"
    (parent / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="blocked|completed"):
        repair_candidates(parent, tmp_path / "repairs")
    assert not (tmp_path / "repairs").exists()


def test_yt_repair_refreshes_selection_and_preserves_alias(tmp_path, monkeypatch):
    def alias(request):
        if request.url.path == "/pzxq81.html":
            return httpx.Response(200, text=yt_page().replace("丹参", "怀牛膝") + " Achyranthes bidentata")
        if request.url.path.endswith("getHistoryPrice.do"):
            params = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert params["ycnam"] == "怀牛膝"
            return httpx.Response(200, json=dict(state="ok", **params,
                                               data=[dict(Date_time="2025-10-30", DayCapilization="10")]))
        return respond(request)
    def partial(request):
        if request.url.path.endswith("getHistoryPrice.do"):
            return httpx.Response(500, text="temporary server error")
        return alias(request)
    with PublicClient(transport=httpx.MockTransport(partial), sleeper=lambda _: None) as client:
        parent = collect_expanded(["牛膝"], yt_pages={"牛膝": "https://www.yt1998.com/pzxq81.html"},
                                  sources=("yt1998",), output_root=tmp_path / "parents", client=client,
                                  progress=lambda *a, **k: None)
    calls = []
    def repaired(request):
        calls.append(request)
        return alias(request)
    repair = install_transport(monkeypatch, repaired)
    root = repair.repair_candidates(parent, tmp_path / "repairs", progress=lambda *a, **k: None)
    frame, manifest = load_verified_batch(root)
    assert manifest["status"] == "complete" and frame.herb.tolist() == ["牛膝"]
    config = manifest["series"][0]
    assert config["source_herb"] == "怀牛膝"
    assert set(config["selection_evidence"]) == {"origins", "specifications"}
    for request in calls:
        if request.method == "POST":
            assert parse_qs(request.content.decode())["ycnam"] == ["怀牛膝"]


def test_parent_mutation_during_verification_is_rejected(tmp_path, monkeypatch):
    import herb_price_pipeline.multisource.repair as repair
    parent = km_parent(tmp_path)
    original = repair.load_verified_batch
    def changed(directory):
        result = original(directory)
        path = parent / "manifest.json"
        path.write_bytes(path.read_bytes() + b"\n")
        return result
    monkeypatch.setattr(repair, "load_verified_batch", changed)
    with pytest.raises(ValueError, match="changed"):
        repair.repair_candidates(parent, tmp_path / "repairs")
    assert not (tmp_path / "repairs").exists()


def test_external_candidate_url_is_rejected_even_when_hashed(tmp_path):
    from herb_price_pipeline.multisource.repair import repair_candidates
    parent = km_parent(tmp_path)
    path = parent / "candidates.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    next(c for c in payload["candidates"] if c["status"] == "error")["page_url"] = "https://evil.example/jiage/history_price_0118-0001-02.html"
    path.write_text(json.dumps(payload), encoding="utf-8")
    manifest_path = parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"]["candidates.json"] = digest(path.read_bytes())
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="URL|page"):
        repair_candidates(parent, tmp_path / "repairs")
    assert not (tmp_path / "repairs").exists()
