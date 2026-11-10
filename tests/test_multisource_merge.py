import hashlib
import json

import pandas as pd
import pytest


def batch(root, herb, run_id):
    from herb_price_pipeline.multisource.storage import COLUMNS
    from multisource_fixtures import write_collection
    config = dict(source="yt1998", series_id="sample-" + herb, herb=herb, market="亳州市场", origin="origin",
                  specification="spec", frequency="daily", unit="", quote_type="market_quote", raw_path="raw.json", raw_sha256="")
    row = dict(config, quote_date="2024-01-01", price="10", unit_status="unknown", known_from="",
               availability_status="unknown", fetched_at="2026-10-29T01:00:00+00:00")
    return write_collection(root, pd.DataFrame([row], columns=COLUMNS), run_id)


def test_merge_preserves_parent_evidence_and_rechecks_expected_scope(tmp_path):
    from herb_price_pipeline.multisource.merge import merge_batches
    from herb_price_pipeline.multisource.storage import load_verified_batch
    one = batch(tmp_path / "one", "a", "20261029T010000000000Z")
    two = batch(tmp_path / "two", "b", "20261029T010001000000Z")
    out = merge_batches([one, two], tmp_path / "out", expected_herbs=["a", "b"], expected_sources=["yt1998"])
    frame, m = load_verified_batch(out)
    assert m["status"] == "complete" and len(frame) == 2
    assert set(frame.herb) == {"a", "b"}
    assert len(m["parent_batches"]) == 2
    assert all((out / e["manifest_copy"]).exists() for e in m["parent_batches"])


def test_merge_rejects_missing_scope_and_overlapping_series_before_output(tmp_path):
    from herb_price_pipeline.multisource.merge import merge_batches
    one = batch(tmp_path / "one", "a", "20261029T010000000000Z")
    two = batch(tmp_path / "two", "a", "20261029T010001000000Z")
    with pytest.raises(ValueError, match="scope"):
        merge_batches([one], tmp_path / "out", expected_herbs=["a", "b"], expected_sources=["yt1998"])
    assert not (tmp_path / "out").exists()
    with pytest.raises(ValueError, match="overlap"):
        merge_batches([one, two], tmp_path / "out", expected_herbs=["a"], expected_sources=["yt1998"])
    assert not (tmp_path / "out").exists()
