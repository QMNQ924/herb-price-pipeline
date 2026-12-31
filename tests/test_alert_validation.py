from datetime import date, timedelta
from decimal import Decimal

from herb_price_pipeline.analysis.alert_validation import build_cases, blind, metrics
from herb_price_pipeline.api.pricing import ObservationPoint

DAY = date(2026, 12, 1)
ITEM = dict(series_id=9, code="zyctd-s", herb="甲", market="甲地", origin="产地",
            specification="统", unit_status="unknown", source="zyctd")


def test_changes_include_misses_and_exact_followup_only():
    prices = [ObservationPoint(DAY+timedelta(days=i), Decimal(100 if i<0 else 106 if i==0 else 107))
              for i in range(-61,9) if i != 7]
    rows, n = build_cases([ITEM], {9:prices}, DAY, DAY+timedelta(days=8))
    assert n == 7 and len(rows) == 2
    assert [r["hit"] for r in rows] == [True,False]
    assert rows[0]["state"] == "missing" and rows[0]["after"] is None
    assert rows[1]["state"] == "retained"
    assert not ({"hit","level","rules","state","after","persistent"} & blind(rows[0]).keys())
    early, _ = build_cases([ITEM], {9:prices}, DAY, DAY)
    assert early[0]["state"] == "pending"
    assert blind(early[0]) == blind(rows[0])


def test_binary_metrics_and_undefined_denominators():
    assert metrics([])["f1"] is None
    assert metrics([(False, False)])["precision"] is None
    assert metrics([(True, False)])["recall"] is None
    r = metrics([(True,True), (True,False), (False,True), (False,True), (False,False)])
    assert (r["tp"], r["fp"], r["tn"], r["fn"]) == (1,1,1,2)
    assert r["accuracy"] == r["f1"] == .4
    assert r["precision"] == r["fpr"] == .5
    assert r["recall"] == 1/3
