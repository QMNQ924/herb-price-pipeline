import json
import pandas as pd
import pytest

from test_multisource_discovery import yt_page


def test_selected_yt_identity_uses_catalogues_and_preserves_baseline_id():
    from herb_price_pipeline.multisource.parsers import yt_identity, yt_selected_identity
    origins = dict(state="ok", data=[dict(chandi="河南"), dict(chandi="河北")])
    specs = dict(state="ok", data=[dict(guige="统"), dict(guige="选")])
    base = yt_identity(yt_page(), "牛膝")
    assert yt_selected_identity(yt_page(), "牛膝", "河南", "统", origins, specs) == base
    chosen = yt_selected_identity(yt_page(), "牛膝", "河北", "选", origins, specs)
    assert chosen["source_herb"] == "怀牛膝"
    assert chosen["alias_basis"] == base["alias_basis"]
    assert chosen["origin"] == "河北" and chosen["specification"] == "选"
    assert chosen["series_id"] != base["series_id"]


@pytest.mark.parametrize("origins,specs", [
    ({"state": "error", "data": [{"chandi": "河北"}]}, {"state": "ok", "data": [{"guige": "选"}]}),
    ({"state": "ok", "data": [{"guige": "河北"}]}, {"state": "ok", "data": [{"guige": "选"}]}),
    ({"state": "ok", "data": [{"chandi": "河南"}]}, {"state": "ok", "data": [{"guige": "选"}]}),
    ({"state": "ok", "data": [{"chandi": "河北"}]}, {"state": "ok", "data": [{"guige": "统"}]}),
    ({"state": "ok", "data": [{"chandi": "河北"}]}, {"state": "error", "data": [{"guige": "选"}]}),
    ({"state": "ok", "data": {}}, {"state": "ok", "data": [{"guige": "选"}]}),
])
def test_selected_yt_identity_rejects_unverified_catalogue_choices(origins, specs):
    from herb_price_pipeline.multisource.parsers import yt_selected_identity
    with pytest.raises(ValueError, match="catalogue"):
        yt_selected_identity(yt_page(), "牛膝", "河北", "选", origins, specs)


def formal_yt_batch(tmp_path, *, selection=False, alias=True):
    from herb_price_pipeline.multisource.parsers import with_id, yt_identity
    from herb_price_pipeline.multisource.storage import COLUMNS, digest
    root = tmp_path / "batch"
    root.mkdir()
    page = yt_page() if alias else yt_page("牛膝", botanical="")
    config = yt_identity(page, "牛膝")
    if selection:
        config = with_id(dict(config, origin="河北", specification="选"))
        config["selection_evidence"] = dict(origins="origins.json", specifications="specs.json")
    payload = dict(state="ok", ycnam=config.get("source_herb", config["herb"]),
                   chandi=config["origin"], guige=config["specification"], market="1",
                   data=[dict(Date_time="2024-01-01", DayCapilization="10")])
    raw_files = {"identity.html": page, "raw.json": json.dumps(payload, ensure_ascii=False)}
    if selection:
        raw_files.update({"origins.json": json.dumps(dict(state="ok", data=[dict(chandi="河北")])),
                          "specs.json": json.dumps(dict(state="ok", data=[dict(guige="选")]))})
    for name, content in raw_files.items():
        (root / name).write_text(content, encoding="utf-8")
    artifacts = {name: digest((root / name).read_bytes()) for name in raw_files}
    config.update(identity_evidence="identity.html", raw_path="raw.json", raw_sha256=artifacts["raw.json"])
    row = {c: "" for c in COLUMNS}
    row.update({k: v for k, v in config.items() if k in COLUMNS})
    row.update(quote_date="2024-01-01", price="10", unit_status="unknown", availability_status="unknown",
               fetched_at="2026-10-29T01:00:00+00:00")
    pd.DataFrame([row], columns=COLUMNS).to_csv(root / "prices.csv", index=False)
    artifacts["prices.csv"] = digest((root / "prices.csv").read_bytes())
    requests = [dict(raw_path=name, sha256=sha) for name, sha in artifacts.items() if name != "prices.csv"]
    for request in requests:
        if request["raw_path"] == "raw.json":
            request.update(method="POST", http_status=200, encode_uri_depth=0,
                           url="https://www.yt1998.com/price/historyPriceQ!getHistoryPrice.do",
                           params=dict(ycnam=config.get("source_herb", config["herb"]),
                                       guige=config["specification"], chandi=config["origin"], market="1"))
        if request["raw_path"] in {"origins.json", "specs.json"}:
            origin_catalogue = request["raw_path"] == "origins.json"
            request.update(method="POST", http_status=200,
                           url="https://www.yt1998.com/price/historyPriceQ!getHistory" + ("Chandi" if origin_catalogue else "Guige") + ".do",
                           params=dict(ycnam=config.get("source_herb", "牛膝"), market="1"))
            if not origin_catalogue:
                request["params"]["chandi"] = config["origin"]
    manifest = dict(schema="herb-price-multisource", schema_version=1, output_file="prices.csv",
                    requested_range=dict(start="2024-01-01", end="2024-01-02"),
                    series=[config], requests=requests, artifacts=artifacts)
    save_manifest(root, manifest)
    return root, manifest


def save_manifest(root, manifest):
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def test_storage_replays_selected_catalogue_identity(tmp_path):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root, _ = formal_yt_batch(tmp_path, selection=True)
    frame, _ = load_verified_batch(root)
    assert frame.origin.tolist() == ["河北"]
    assert frame.specification.tolist() == ["选"]


@pytest.mark.parametrize("alias", [False, True])
def test_storage_replays_unselected_default_identity(tmp_path, alias):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root, _ = formal_yt_batch(tmp_path, alias=alias)
    frame, _ = load_verified_batch(root)
    assert frame.origin.tolist() == ["河南"]


@pytest.mark.parametrize("field", ["source_herb", "alias_basis"])
def test_storage_rejects_alias_metadata_added_to_unaliased_page(tmp_path, field):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root, manifest = formal_yt_batch(tmp_path, alias=False)
    manifest["series"][0][field] = "牛膝"
    save_manifest(root, manifest)
    with pytest.raises(ValueError, match="alias"):
        load_verified_batch(root)


def test_storage_does_not_ignore_invalid_selection_evidence_on_default_dimensions(tmp_path):
    from herb_price_pipeline.multisource.storage import load_verified_batch
    root, manifest = formal_yt_batch(tmp_path)
    manifest["series"][0]["selection_evidence"] = {"origins": "missing.json", "specifications": "missing-specs.json"}
    save_manifest(root, manifest)
    with pytest.raises(ValueError, match="selection"):
        load_verified_batch(root)


@pytest.mark.parametrize("field,mutation", [("source_herb", "forged"), ("source_herb", None),
                                            ("alias_basis", "forged"), ("alias_basis", None)])
def test_storage_rejects_alias_metadata_forgery_even_with_matching_raw_hashes(tmp_path, field, mutation):
    from herb_price_pipeline.multisource.storage import digest, load_verified_batch
    root, manifest = formal_yt_batch(tmp_path)
    config = manifest["series"][0]
    if mutation is None:
        del config[field]
    else:
        config[field] = mutation
    # Keep the response internally consistent with the forged config. A page
    # replay must independently reject the unbound alias metadata.
    if field == "source_herb":
        payload = json.loads((root / "raw.json").read_text(encoding="utf-8"))
        payload["ycnam"] = config.get("source_herb", config["herb"])
        (root / "raw.json").write_text(json.dumps(payload), encoding="utf-8")
        sha = digest((root / "raw.json").read_bytes())
        manifest["artifacts"]["raw.json"] = sha
        config["raw_sha256"] = sha
        next(r for r in manifest["requests"] if r["raw_path"] == "raw.json")["sha256"] = sha
        frame = pd.read_csv(root / "prices.csv", dtype=str, keep_default_na=False)
        frame["raw_sha256"] = sha
        frame.to_csv(root / "prices.csv", index=False)
        manifest["artifacts"]["prices.csv"] = digest((root / "prices.csv").read_bytes())
    save_manifest(root, manifest)
    with pytest.raises(ValueError, match="alias"):
        load_verified_batch(root)


@pytest.mark.parametrize("mutation", ["missing", "request_hash", "endpoint", "external", "method", "source_name", "market", "origin", "catalogue"])
def test_storage_rejects_unbound_selection_evidence(tmp_path, mutation):
    from herb_price_pipeline.multisource.storage import digest, load_verified_batch
    root, manifest = formal_yt_batch(tmp_path, selection=True)
    config = manifest["series"][0]
    request = next(r for r in manifest["requests"] if r["raw_path"] == "specs.json")
    if mutation == "missing":
        del config["selection_evidence"]
    elif mutation == "request_hash":
        request["sha256"] = "0" * 64
    elif mutation == "endpoint":
        request["url"] = request["url"].replace("Guige", "Chandi")
    elif mutation == "external":
        request["url"] = request["url"].replace("www.yt1998.com", "evil.example")
    elif mutation == "method":
        request["method"] = "GET"
    elif mutation == "source_name":
        request["params"]["ycnam"] = "牛膝"
    elif mutation == "market":
        request["params"]["market"] = "2"
    elif mutation == "origin":
        request["params"]["chandi"] = "河南"
    elif mutation == "catalogue":
        (root / "specs.json").write_text(json.dumps(dict(state="ok", data=[dict(guige="统")])) , encoding="utf-8")
        sha = digest((root / "specs.json").read_bytes())
        manifest["artifacts"]["specs.json"] = request["sha256"] = sha
    save_manifest(root, manifest)
    with pytest.raises(ValueError):
        load_verified_batch(root)
