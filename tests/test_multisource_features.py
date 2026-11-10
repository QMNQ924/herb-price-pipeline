import pandas as pd
import pytest


def base_frame():
    return pd.DataFrame(dict(
        series_id=["target-a"] * 3, herb=["丹参"] * 3,
        week_end=pd.to_datetime(["2025-02-02", "2025-02-09", "2025-03-02"]),
        target_price_1w=[12.0, 13.0, 14.0], split=["validation"] * 3,
        specification=["different target specification"] * 3,
    ), index=[7, 8, 9])


def quotes_frame(*, known=False):
    days = ["2025-01-04", "2025-01-25", "2025-02-01", "2025-02-02", "2025-02-08", "2025-02-10"]
    return pd.DataFrame([
        dict(source="yt1998", series_id="yt-independent", herb="丹参", market="亳州",
             origin="source-origin", specification="unverified comparability", frequency="daily",
             quote_date=day, price=str(price), unit="", unit_status="unknown", quote_type="market",
             availability_status="verified" if known else "unknown",
             known_from=day + "T12:00:00+08:00" if known else "",
             fetched_at="2026-10-29T00:00:00+08:00", raw_path="raw.json", raw_sha256="a" * 64)
        for day, price in zip(days, [50, 80, 100, 9999, 120, 100000])
    ])


def test_strict_excludes_unknown_publication_and_preserves_base():
    from herb_price_pipeline.multisource.features import enrich_features
    base, quotes = base_frame(), quotes_frame()
    original = quotes.copy(deep=True)
    result, names, audit = enrich_features(base, quotes)
    pd.testing.assert_frame_equal(result[base.columns], base)
    pd.testing.assert_frame_equal(quotes, original)
    assert result.ms_yt1998_missing.eq(1).all()
    assert result.ms_yt1998_quote_age_days.isna().all()
    assert audit["excluded_unknown_availability"] == len(quotes)
    assert set(names) == {f"ms_{source}_{field}" for source in ("yt1998", "kmzyw")
                          for field in ("return_1w", "return_4w", "quote_age_days", "missing")}


def test_retrospective_next_day_is_explicit_and_within_source_dimensionless():
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame()
    result, _, audit = enrich_features(base_frame(), quotes, "retrospective_next_day")
    assert result.loc[7, "ms_yt1998_return_1w"] == pytest.approx(100 / 80 - 1)
    assert result.loc[7, "ms_yt1998_return_4w"] == pytest.approx(100 / 50 - 1)
    assert result.loc[7, "ms_yt1998_quote_age_days"] == 1
    assert result.loc[8, "ms_yt1998_return_1w"] == pytest.approx(120 / 100 - 1)
    assert audit["assumed_next_day_rows"] == len(quotes)
    assert quotes.known_from.eq("").all()
    assert not any("spread" in c or "absolute" in c for c in result.columns)


def test_verified_publication_cutoff_future_invariance_and_monthly_exclusion():
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame(known=True)
    quotes.loc[3, "known_from"] = "2025-02-03T01:00:00+08:00"
    monthly = quotes.iloc[[0]].assign(frequency="monthly", market="", price="999999")
    first, _, audit = enrich_features(base_frame(), pd.concat([quotes, monthly]))
    assert first.loc[7, "ms_yt1998_return_1w"] == pytest.approx(.25)
    quotes.loc[5, "price"] = "555555555"
    second, _, _ = enrich_features(base_frame(), quotes)
    pd.testing.assert_series_equal(first.loc[7], second.loc[7])
    assert audit["excluded_monthly"] == 1


def test_stale_quotes_and_stale_change_anchor_remain_missing():
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame().iloc[[0, 2]]
    result, _, _ = enrich_features(base_frame(), quotes, "retrospective_next_day")
    assert pd.isna(result.loc[7, "ms_yt1998_return_1w"])
    assert result.loc[9, "ms_yt1998_missing"] == 1
    assert pd.isna(result.loc[9, "ms_yt1998_quote_age_days"])


def test_rejects_multiple_daily_series_and_invalid_prices():
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame()
    with pytest.raises(ValueError, match="one daily series"):
        enrich_features(base_frame(), pd.concat([quotes, quotes.assign(series_id="other")]))
    with pytest.raises(ValueError, match="positive finite"):
        enrich_features(base_frame(), quotes.assign(price="0"))
    with pytest.raises(ValueError, match="availability_mode"):
        enrich_features(base_frame(), quotes, "silently_assume")


def test_rejects_overflowing_dimensionless_return():
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame().iloc[[1, 2]].copy()
    quotes["price"] = ["1e-308", "1e308"]
    with pytest.raises(ValueError, match="return must be finite"):
        enrich_features(base_frame(), quotes, "retrospective_next_day")


@pytest.mark.parametrize("known_from,expected_missing", [
    ("2025-02-02T15:59:59.999999+00:00", 0),
    ("2025-02-02T16:00:00+00:00", 1),
])
def test_verified_utc_publication_respects_shanghai_day_boundary(known_from, expected_missing):
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame(known=True).iloc[[2]].assign(known_from=known_from)
    result, _, _ = enrich_features(base_frame().iloc[[0]], quotes)
    assert result.ms_yt1998_missing.iloc[0] == expected_missing


@pytest.mark.parametrize("known_from", ["2025-02-01", "2025-01-31T23:59:59+08:00", ""])
def test_verified_publication_requires_zoned_timestamp_not_before_quote(known_from):
    from herb_price_pipeline.multisource.features import enrich_features
    quotes = quotes_frame(known=True).iloc[[2]].assign(known_from=known_from)
    with pytest.raises(ValueError, match="known_from"):
        enrich_features(base_frame(), quotes)
