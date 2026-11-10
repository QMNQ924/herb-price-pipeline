import numpy as np
import pandas as pd

from herb_price_pipeline.training.lstm_features import harvest_features, weather_features


def test_harvest_is_gated_by_publication_and_exact_area():
    rows = pd.DataFrame({"herb": ["h"] * 3, "origin": ["o"] * 3,
                         "production_area_id": ["a", "a", "b"],
                         "week_end": pd.to_datetime(["2024-07-07", "2024-07-14", "2024-07-14"])})
    record = dict(herb="h", origin="o", area_id="a", start="07-01", end="07-31",
                  known_from="2024-07-10", source_url="https://example.org")
    actual = harvest_features(rows, [record]); np.testing.assert_array_equal(actual.in_harvest_window, [np.nan, 1, np.nan])


def test_weather_uses_exact_previous_days_and_preserves_incomplete_periods():
    dates = pd.date_range("2024-01-01", periods=29)
    daily = pd.DataFrame({"area_id": "a", "weather_date": dates, "precipitation_mm": 1.0,
                          "temperature_min_c": -1.0})
    daily.loc[28, "precipitation_mm"] = 900.0
    result = weather_features(daily)
    assert np.isnan(result.iloc[26].precipitation_sum_28d)
    assert result.iloc[27].precipitation_sum_28d == 28
    assert result.iloc[27].freeze_days_7d == 7
    broken = weather_features(daily.drop(index=10))
    assert np.isnan(broken.iloc[-1].precipitation_sum_28d)
