from datetime import date

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline.training import monthly_selector as ms


def calendar():
    months = pd.period_range("2020-01", "2026-11", freq="M")
    return pd.DataFrame(dict(series_id="a", herb="h", source="z", market="m", origin="q",
                             specification="s", unit="", unit_status="unknown",
                             month=months.astype(str), complete_month=True,
                             price_mean=20. + np.arange(len(months))))


def test_selection_refuses_future_year_and_unpaired_candidates(monkeypatch):
    monkeypatch.setattr(ms, "arima", lambda history, order, steps: np.repeat(history.iloc[-1], steps))
    with pytest.raises(ValueError, match="2025"):
        ms.select(calendar())
    sample = calendar().query("month <= '2025-12'")
    choices, scores, rows = ms.select(sample)
    assert choices[1] == ("momentum", 1.0)
    assert len(scores) == 51
    assert rows.groupby("horizon").size().tolist() == [11, 10, 9]
    with pytest.raises(ValueError, match="coverage"):
        ms.select(sample.iloc[:-1])


def test_ties_favor_baseline_and_invalid_forecasts_fail(monkeypatch):
    monkeypatch.setattr(ms, "arima", lambda history, order, steps: np.repeat(history.iloc[-1], steps))
    sample = calendar().query("month <= '2025-12'").assign(price_mean=20.)
    choices, _, rows = ms.select(sample)
    assert set(choices.values()) == {("last_value", 0.)}
    assert ms.metrics(rows)["changed_mae"] is None
    monkeypatch.setattr(ms, "arima", lambda history, order, steps: np.repeat(np.nan, steps))
    with pytest.raises(ValueError, match="finite"):
        ms.select(sample)


def test_rolling_fit_never_sees_a_later_month_or_compresses_missing_history(monkeypatch):
    data = calendar()
    data.loc[data.month == "2022-01", "complete_month"] = False
    choices = {h: ("arima_110", 0.5) for h in ms.HORIZONS}
    seen = []

    def forecast(history, order, steps):
        assert np.isnan(history.loc["2022-01"])
        seen.append(str(history.index[-1]))
        return np.repeat(history.iloc[-1] + 2, steps)

    monkeypatch.setattr(ms, "arima", forecast)
    rows = ms.replay(data, choices)
    assert seen == [f"2026-{i:02d}" for i in range(1, 11)]
    data.loc[data.month > "2026-05", "price_mean"] += 10_000
    changed = ms.replay(data, choices)
    before = rows.origin_month <= "2026-05"
    pd.testing.assert_series_equal(rows.prediction[before], changed.prediction[before])
    assert rows.groupby("horizon").size().tolist() == [10, 9, 8]
    assert ms.metrics(rows)["baseline_mae"] == pytest.approx((10 + 18 + 24) / 27)


def test_future_excludes_started_target_months_and_has_no_label():
    choices = {h: ("last_value", 0.) for h in ms.HORIZONS}
    pending = ms.pending(calendar(), choices, date(2026, 12, 30))
    assert pending.target_month.tolist() == ["2027-01", "2027-02"]
    assert "actual" not in pending
    assert pending.prediction.eq(pending.baseline).all()
    assert ms.pending(calendar(), choices, date(2027, 2, 1)).empty
    with pytest.raises(ValueError, match="closed"):
        ms.pending(calendar(), choices, date(2026, 11, 30))


@pytest.mark.parametrize("issue", ["duplicate", "identity", "incomplete", "missing"])
def test_refuse_corrupt_calendar(issue):
    data = calendar()
    if issue == "duplicate":
        data = pd.concat([data, data.iloc[:1]])
    if issue == "identity":
        data.loc[0, "specification"] = "different"
    if issue == "incomplete":
        data.loc[data.month == "2026-05", "complete_month"] = False
    if issue == "missing":
        data = data.drop(index=12)
    with pytest.raises(ValueError):
        ms.replay(data, {h: ("last_value", 0.) for h in ms.HORIZONS})


def daily():
    months = calendar().query("month >= '2025-01'")
    dates = pd.date_range("2025-01-01", "2026-11-30")
    records = pd.DataFrame(dict(quote_date=dates.strftime("%Y-%m-%d"), month=dates.strftime("%Y-%m")))
    rows = records.merge(months, on="month")
    rows["price"] = rows.price_mean
    return months, rows.drop(columns=["month"])


@pytest.mark.parametrize("fault", ["missing_end", "duplicate", "mean", "unit"])
def test_closing_price_requires_full_and_matching_daily_evidence(fault):
    monthly, quotes = daily()
    if fault == "missing_end":
        quotes = quotes[quotes.quote_date != "2025-01-31"]
    elif fault == "duplicate":
        quotes = pd.concat([quotes, quotes.iloc[:1]])
    elif fault == "mean":
        quotes.loc[0, "price"] += 0.5
    else:
        quotes.loc[0, "unit"] = "other"
    with pytest.raises(ValueError):
        ms.daily_closes(monthly, quotes)


def test_closing_signal_uses_only_its_own_month_and_rejects_late_labels():
    monthly, quotes = daily()
    quotes.loc[quotes.quote_date == "2025-01-31", "price"] += 2
    quotes.loc[quotes.quote_date == "2025-01-17", "price"] -= 2
    close = ms.daily_closes(monthly, quotes.sample(frac=1, random_state=5))
    january = close[close.origin_month == "2025-01"].iloc[0]
    assert january.close_gap == 2 and january.move14 == 4
    rows = pd.DataFrame([dict(series_id="a", origin_month="2025-01", target_month=f"2025-0{h+1}",
                              horizon=h, baseline=80., actual=82. + h, prediction=81.) for h in ms.HORIZONS])
    data = ms.with_close(rows, close)
    assert data.baseline.eq(82).all()
    choices, _ = ms.select_close(data)
    assert ms.predict_close(data, choices).prediction.iloc[0] == 83
    with pytest.raises(ValueError, match="2025"):
        ms.select_close(data.assign(target_month="2026-01"))
