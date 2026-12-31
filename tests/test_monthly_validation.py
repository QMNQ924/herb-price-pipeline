import pandas as pd
import pytest

from herb_price_pipeline.training import monthly_validation as v


def panel():
    return pd.DataFrame([
        dict(code="s", herb="A", group="core", model=model, h=h,
             target=str(month), origin=str(month-h), actual=12., base=10., prediction=value)
        for month in pd.period_range("2026-02", "2026-10", freq="M")
        for h in (1, 2, 3) if str(month-h) >= "2026-01"
        for model, value in [("both", 11.), ("last_value", 10.)]
    ])


def test_align_same_target_months_and_compare():
    shared = v.common_targets(panel())
    assert set(shared.target) == set(pd.period_range("2026-04", "2026-10", freq="M").astype(str))
    stats = v.summarize(shared)
    assert len(stats) == 6
    assert set(stats.n) == {7}
    assert set(stats[stats.model == "both"].da) == {100}
    assert set(stats[stats.model == "both"].delta_mape.round(2)) == {-8.33}


@pytest.mark.parametrize("problem", ["missing", "repeat", "actual", "base", "shift", "nan"])
def test_reject_unpaired_forecasts(problem):
    d = panel()
    if problem == "missing":
        d = d.iloc[:-1]
    elif problem == "repeat":
        d = pd.concat([d, d.iloc[:1]])
    elif problem == "shift":
        d.loc[0, "origin"] = "2025-12"
    elif problem == "nan":
        d.loc[0, "prediction"] = float("nan")
    else:
        d.loc[0, problem] += 1.
    with pytest.raises(ValueError):
        v.common_targets(d)


def test_frozen_fit_excludes_any_2026_label_and_all_transfer():
    d = pd.DataFrame(dict(target=["2025-12","2026-01","2025-09","2025-09"],
                          group=["core","core","transfer","core"], h=[2,2,2,1],
                          base=[1.]*4, actual=[2.]*4))
    train, moved = v.frozen_masks(d, 2)
    assert list(train) == list(moved) == [True,False,False,False]


def test_target_due_date_and_incomplete_identity():
    rows = panel().query("h==2 and target=='2026-04'").drop(columns="actual").assign(
        issued="2026-03-31T23:00:00+08:00")
    actual = pd.DataFrame([dict(code="s", month="2026-04", price=12.)])
    assert set(v.follow_up(rows, actual, "2026-04-30").status) == {"pending"}
    assert set(v.follow_up(rows, actual.iloc[:0], "2026-05-01").status) == {"missing"}
    assert set(v.follow_up(rows, actual, "2026-05-01").status) == {"scored"}
    with pytest.raises(ValueError):
        v.follow_up(rows.assign(issued="2026-03-31T16:01:00+00:00"), actual, "2026-05-01")
