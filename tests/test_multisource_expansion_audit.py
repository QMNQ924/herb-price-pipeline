import pandas as pd


def test_increment_counts_do_not_double_count_overlapping_or_revised_quotes():
    from herb_price_pipeline.multisource.expansion_audit import compare_quotes
    old = pd.DataFrame([dict(source="yt1998", series_id="a", quote_date="2024-01-01", price="10.0"),
                        dict(source="yt1998", series_id="a", quote_date="2024-01-02", price="11")])
    new = pd.DataFrame([dict(source="yt1998", series_id="a", quote_date="2024-01-01", price="10"),
                        dict(source="yt1998", series_id="a", quote_date="2024-01-02", price="12"),
                        dict(source="yt1998", series_id="b", quote_date="2024-01-01", price="10")])
    result = compare_quotes(old, new)
    assert result == dict(baseline_unique_records=2, expanded_unique_records=3, added_records=1,
                          overlapping_identical_records=1, overlapping_changed_records=1,
                          baseline_only_records=0, combined_unique_records=3)


def test_summary_reports_real_herb_sets_and_frequency_separately():
    from herb_price_pipeline.multisource.expansion_audit import summarize_quotes
    frame = pd.DataFrame([
        dict(source="kmzyw", series_id="a", herb="丹参", market="亳州市场", origin="山东", specification="统",
             frequency="daily", quote_date="2024-01-01", price="10"),
        dict(source="kmzyw", series_id="a", herb="丹参", market="亳州市场", origin="山东", specification="统",
             frequency="daily", quote_date="2024-01-02", price="10"),
        dict(source="kmzyw", series_id="b", herb="丹参", market="", origin="山东", specification="统",
             frequency="monthly", quote_date="2024-01-01", price="11"),
    ])
    summary = summarize_quotes(frame, ["丹参", "牛膝"])
    assert summary["rows"] == 3
    assert summary["sources"]["kmzyw"]["missing_herbs"] == ["牛膝"]
    assert summary["sources"]["kmzyw"]["frequency_rows"] == {"daily": 2, "monthly": 1}
    assert summary["sources"]["kmzyw"]["series"] == 2


def test_cross_batch_conflicts_are_quarantined_with_original_batch_evidence():
    from herb_price_pipeline.multisource.expansion_audit import quarantine_conflicts
    frame = pd.DataFrame([
        dict(source="yt1998", series_id="a", quote_date="2024-01-01", price="10", input_batch="old"),
        dict(source="yt1998", series_id="a", quote_date="2024-01-01", price="11", input_batch="new"),
        dict(source="yt1998", series_id="b", quote_date="2024-01-01", price="12.0", input_batch="old"),
        dict(source="yt1998", series_id="b", quote_date="2024-01-01", price="12", input_batch="new"),
    ])
    clean, conflicts = quarantine_conflicts(frame)
    assert clean.series_id.tolist() == ["b"]
    assert conflicts.series_id.tolist() == ["a", "a"]
    assert conflicts.input_batch.tolist() == ["old", "new"]
