from hashlib import sha256
import json

import pandas as pd
import pytest

from herb_price_pipeline.training.dataset import IDENTITIES
from scripts.score_market_candidates import score_watch


def test_only_score_complete_sunday_and_never_replace_missing_price(tmp_path):
    pytest.importorskip("sklearn")
    watch = pd.DataFrame(dict(series_id=["a", "b"], market=["A", "B"], herb="砂仁", origin="进口",
                              specification="统", week_end="2026-12-27", target_date="2027-01-03",
                              price_close=10., change_score=[.8, .4], review_rank=[1, 2], alert=[True, False],
                              direction=[1, -1], prior_changed=False))
    file = tmp_path / "pending.csv"
    watch.to_csv(file, index=False)
    report = dict(status="local_change_screen_only", threshold=.7, created_at="2026-12-30T09:00:00+08:00",
                  artifacts={"pending.csv": sha256(file.read_bytes()).hexdigest()})
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    prices = watch.assign(date=pd.to_datetime(["2027-01-03", "2027-01-04"]), actual=12.)
    dates = prices.set_index([*IDENTITIES, "date"]).actual
    rows, stats = score_watch(tmp_path, dates, pd.Timestamp("2027-01-03"))
    assert rows.actual.isna().all() and stats["results"] is None
    rows, stats = score_watch(tmp_path, dates, pd.Timestamp("2027-01-05"))
    assert stats["counts"] == {"missing": 1, "observed": 1}
    assert stats["results"]["alerts"]["tp"] == 1
    assert rows.review_rank.tolist() == [1, 2]
    file.write_bytes(b"modified")
    with pytest.raises(ValueError, match="digest mismatch"):
        score_watch(tmp_path, dates, pd.Timestamp("2027-01-05"))
