"""Small, complete public-response fixtures for consumer integration tests."""
import hashlib
import json

import pandas as pd


def write_collection(folder, quotes, run_id="20261029T010000000000Z"):
    from herb_price_pipeline.multisource.parsers import yt_identity
    from herb_price_pipeline.multisource.storage import COLUMNS
    folder.mkdir()
    quotes = quotes.copy()
    row = quotes.iloc[0]
    herb, origin, specification = row.herb, row.origin, row.specification
    page = f'''亳州市场 <script>$.ajax({{url:"/price/historyPriceQ!getHistoryPrice.do",data:{{ycnam:"{herb}",guige:"{specification}",chandi:"{origin}",market:"1"}}}})</script>'''
    config = yt_identity(page, herb)
    quotes = quotes.assign(series_id=config["series_id"], market="亳州市场", quote_type="market_quote")
    payload = dict(state="ok", ycnam=herb, guige=specification, chandi=origin, market="1",
                   data=[dict(Date_time=r.quote_date, DayCapilization=r.price) for r in quotes.itertuples()])
    (folder / "raw.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (folder / "identity.html").write_text(page, encoding="utf-8")
    sha = hashlib.sha256((folder / "raw.json").read_bytes()).hexdigest()
    config.update(raw_path="raw.json", raw_sha256=sha, identity_evidence="identity.html")
    quotes = quotes.assign(raw_path="raw.json", raw_sha256=sha)
    quotes[COLUMNS].to_csv(folder / "prices.csv", index=False)
    parsed = dict(series_id=config["series_id"], raw_rows=len(quotes), duplicate_excess=0,
                  conflict_dates=[], invalid_rows=0, outside_range=0)
    (folder / "quality.json").write_text(json.dumps(dict(series=[parsed])), encoding="utf-8")
    artifacts = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
    manifest = dict(schema="herb-price-multisource", schema_version=1, status="complete", run_id=run_id,
                    requested_range=dict(start="2020-01-01", end="2026-10-29"), output_file="prices.csv", series=[config],
                    requests=[dict(raw_path="raw.json", sha256=artifacts["raw.json"],
                                   url="https://www.yt1998.com/price/historyPriceQ!getHistoryPrice.do",
                                   method="POST", http_status=200, encode_uri_depth=0,
                                   params=dict(ycnam=herb, guige=specification, chandi=origin, market="1")),
                              dict(raw_path="identity.html", sha256=artifacts["identity.html"])], artifacts=artifacts)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder
