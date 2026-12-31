import hashlib
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from herb_price_pipeline import cli
from herb_price_pipeline.features.builder import (
    _mask_cross_split_targets,
    _split_for_week,
    _stable_output_columns,
)
from herb_price_pipeline.features.prices import build_weekly_price_features


def write_batch(folder: Path, *, test_offset=0, mutation=None):
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for series, offset in (("a", 0), ("b", 30)):
        for i, day in enumerate(pd.date_range("2024-06-02", "2026-02-01", freq="W-SUN")):
            rows.append(dict(series_id=series, herb="herb-" + series, market="market",
                             origin="origin", specification="spec", quote_date=day,
                             price=10 + offset + (i // 3) % 5 + (test_offset if day.year == 2026 else 0)))
    frame = build_weekly_price_features(pd.DataFrame(rows))
    frame["production_area_id"] = "area"
    frame["split"] = [_split_for_week(day, i) for i, day in enumerate(frame.week_end)]
    _mask_cross_split_targets(frame)
    frame["temperature_mean_c"] = np.where(frame.index % 3 == 0, np.nan, 15.0)
    frame["weather_missing"] = frame.temperature_mean_c.isna()
    frame["production_area_mu"] = np.nan
    frame["production_area_mu_missing"] = True
    frame["production_area_mu_known_from"] = ""
    columns, features, audits = _stable_output_columns(frame)
    frame = frame[columns]
    if mutation:
        mutation(frame)
    path = folder / "weekly_features.csv"
    frame.to_csv(path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
    manifest = dict(schema="herb-price-weekly-features", schema_version=1,
                    run_id="20261026T162849776462Z", output_rows=len(frame),
                    output_path=path.name, output_columns=columns,
                    output_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    feature_columns=features, audit_columns=audits,
                    identity_columns=["series_id", "herb", "market", "origin", "specification", "production_area_id", "week_end"],
                    target_columns=["target_price_1w", "target_price_4w"], split_column="split",
                    week_definition="W-SUN")
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_metric_hand_calculation_and_zero_denominator():
    from herb_price_pipeline.training.metrics import score
    result = score([10, 12, 10], [10, 11, 11], [10, 10, 10])
    assert result["n"] == 3
    assert result["mae"] == pytest.approx(2 / 3)
    assert result["rmse"] == pytest.approx(np.sqrt(2 / 3))
    assert result["smape_pct"] == pytest.approx((200 / 23 + 200 / 21) / 3)
    assert result["changed_n"] == 1
    assert result["changed_mae"] == 1
    assert result["mae_improvement_pct"] == pytest.approx(0)
    assert score([10], [10], [10])["mae_improvement_pct"] is None
    assert score([], [], [])["mae"] is None
    assert score([10], [10], [10])["changed_mae"] is None


@pytest.mark.parametrize("actual,prediction,current", [([1], [float("nan")], [1]), ([1], [], [1]), ([1], [float("inf")], [1])])
def test_metrics_reject_invalid_predictions(actual, prediction, current):
    from herb_price_pipeline.training.metrics import score
    with pytest.raises(ValueError):
        score(actual, prediction, current)


def test_load_batch_and_missingness(tmp_path):
    from herb_price_pipeline.training.dataset import load_dataset, feature_columns
    data = load_dataset(write_batch(tmp_path))
    assert data.frame.production_area_mu.isna().all()
    assert set(data.frame.weather_missing.unique()) == {0.0, 1.0}
    assert data.frame.week_end.is_monotonic_increasing
    assert "production_area_mu" not in feature_columns(data, "price_weather")
    assert "temperature_mean_c" in feature_columns(data, "price_weather")
    assert "target_price_1w" not in feature_columns(data, "all")


def test_repeated_numeric_tokens_preserve_order_precision_and_missing_values(tmp_path):
    from herb_price_pipeline.training.dataset import load_dataset
    tokens = ["", "0", "0.23000000000000003", "-1.5e-2", "1.23", "1.2300"]

    def set_tokens(frame):
        frame["temperature_mean_c"] = np.resize(tokens, len(frame))

    path = write_batch(tmp_path, mutation=set_tokens)
    frame = load_dataset(path).frame
    original = pd.read_csv(path, dtype=str, keep_default_na=False).sort_values(["week_end", "series_id"])
    raw = original["temperature_mean_c"]
    expected = pd.to_numeric(raw.where(raw.ne(""), np.nan), errors="raise").astype(float)
    np.testing.assert_array_equal(frame["temperature_mean_c"].to_numpy(), expected.to_numpy())


def test_hash_mismatch_rejected(tmp_path):
    from herb_price_pipeline.training.dataset import load_dataset
    path = write_batch(tmp_path)
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="SHA-256"):
        load_dataset(path)


@pytest.mark.parametrize("mutation,match", [
    (lambda f: f.__setitem__("split", "train"), "split"),
    (lambda f: f.__setitem__("target_price_1w", 999), "target_price_1w"),
    (lambda f: f.__setitem__("temperature_mean_c", "oops"), "temperature_mean_c"),
    (lambda f: f.__setitem__("temperature_mean_c", "inf"), "finite"),
    (lambda f: f.__setitem__("weather_missing", "unknown"), "weather_missing"),
    (lambda f: f.__setitem__("production_area_mu_known_from", "2099-01-01"), "future information"),
    (lambda f: f.__setitem__("series_id", "same"), "duplicate"),
    (lambda f: f.__setitem__("herb", ""), "herb"),
])
def test_data_contract_rejects_invalid_batch(tmp_path, mutation, match):
    from herb_price_pipeline.training.dataset import load_dataset
    with pytest.raises(ValueError, match=match):
        load_dataset(write_batch(tmp_path, mutation=mutation))


def test_feature_manifest_cannot_include_target(tmp_path):
    from herb_price_pipeline.training.dataset import load_dataset
    path = write_batch(tmp_path)
    mpath = path.with_name("manifest.json")
    manifest = json.loads(mpath.read_text())
    manifest["feature_columns"].append("target_price_1w")
    mpath.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="feature_columns"):
        load_dataset(path)


@pytest.mark.parametrize("column", ["split", "price_close", "price_lag_1w", "price_rolling_mean_4w"])
def test_missing_required_column_has_clear_error(tmp_path, column):
    from herb_price_pipeline.training.dataset import load_dataset
    path = write_batch(tmp_path)
    mpath = path.with_name("manifest.json")
    frame = pd.read_csv(path).drop(columns=[column])
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    manifest["output_columns"] = frame.columns.tolist()
    manifest["output_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    mpath.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="required columns"):
        load_dataset(path)


def test_bad_csv_quotes_have_cli_error_not_traceback(tmp_path, capsys):
    path = write_batch(tmp_path)
    path.write_bytes(path.read_bytes() + b'"unterminated')
    mpath = path.with_name("manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    manifest["output_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    mpath.write_text(json.dumps(manifest), encoding="utf-8")
    assert cli.main(["train", "--features", str(path), "--model", "baseline"]) == 1
    assert "Traceback" not in capsys.readouterr().err


def test_baseline_predictions_use_current_and_trailing_values():
    from herb_price_pipeline.training.models import baseline_predictions
    frame = pd.DataFrame(dict(price_close=[10, 20], price_rolling_mean_4w=[8, 16],
                              price_rolling_mean_8w=[7, 14], price_rolling_mean_13w=[6, 12]))
    result = baseline_predictions(frame)
    np.testing.assert_equal(result["naive"], [10, 20])
    np.testing.assert_equal(result["ma_4w"], [8, 16])
    np.testing.assert_equal(result["ma_13w"], [6, 12])


def test_baseline_run_artifacts_and_test_isolation(tmp_path):
    from herb_price_pipeline.training.runner import train
    path = write_batch(tmp_path / "input")
    result = train(path, model="baseline", output_root=tmp_path / "out")
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    predictions = pd.read_csv(result.predictions_path)
    assert set(predictions.split) == {"validation"}
    assert set(predictions.model) == {"naive", "ma_4w", "ma_8w", "ma_13w"}
    assert (pd.to_datetime(predictions.target_date) - pd.to_datetime(predictions.week_end)).dt.days.eq(7).all()
    assert manifest["test_evaluated"] is False
    assert manifest["row_counts"]["train"]["used"] > 0
    for name, digest in manifest["artifacts"].items():
        assert hashlib.sha256((result.directory / name).read_bytes()).hexdigest() == digest
    metrics = json.loads(result.metrics_path.read_text())
    assert "by_series" in metrics["naive"]["validation"]
    assert "by_origin_quarter" in metrics["naive"]["validation"]
    assert len(list((tmp_path / "out").iterdir())) == 1
    changed = train(write_batch(tmp_path / "changed", test_offset=1000), model="baseline", output_root=tmp_path / "out")
    pd.testing.assert_frame_equal(predictions, pd.read_csv(changed.predictions_path))


def test_explicit_test_evaluation_and_four_week_target(tmp_path):
    from herb_price_pipeline.training.runner import train
    result = train(write_batch(tmp_path / "input"), model="baseline", target="target_price_4w",
                   evaluate_test=True, output_root=tmp_path / "out")
    frame = pd.read_csv(result.predictions_path)
    assert set(frame.split) == {"validation", "test"}
    assert (pd.to_datetime(frame.target_date) - pd.to_datetime(frame.week_end)).dt.days.eq(28).all()
    assert json.loads(result.manifest_path.read_text(encoding="utf-8"))["test_evaluated"] is True


def test_run_collision_preserves_existing_and_failure_cleans_owned_output(tmp_path, monkeypatch):
    from herb_price_pipeline.training import runner
    path = write_batch(tmp_path / "input")
    monkeypatch.setattr(runner, "new_run_id", lambda: "20261027T010000000000Z")
    result = runner.train(path, model="baseline", output_root=tmp_path / "out")
    before = result.manifest_path.read_bytes()
    with pytest.raises(FileExistsError):
        runner.train(path, model="baseline", output_root=tmp_path / "out")
    assert result.manifest_path.read_bytes() == before
    def fail(*args, **kwargs):
        raise OSError("disk write failure")
    monkeypatch.setattr(runner, "write_json", fail)
    with pytest.raises(OSError, match="disk write failure"):
        runner.train(path, model="baseline", output_root=tmp_path / "failed")
    assert not list((tmp_path / "failed").iterdir())


def test_cli_train_and_errors(tmp_path, capsys):
    path = write_batch(tmp_path / "input")
    assert cli.main(["train", "--features", str(path), "--model", "baseline",
                     "--output-root", str(tmp_path / "out")]) == 0
    assert "metrics.json" in capsys.readouterr().out
    assert cli.main(["train", "--features", str(tmp_path / "missing.csv"), "--model", "baseline"]) == 1
    assert "Traceback" not in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["train", "--features", str(path), "--target", "bad"])


def test_missing_training_dependency_is_actionable(monkeypatch):
    from herb_price_pipeline.training import models
    import builtins
    original = builtins.__import__
    def missing(name, *args, **kwargs):
        if name.startswith("sklearn"):
            raise ModuleNotFoundError("No module named sklearn", name="sklearn")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(RuntimeError, match="training"):
        models.require_sklearn()


def test_tree_train_only_categories_nan_and_pickle(tmp_path):
    pytest.importorskip("sklearn", reason="training extra not installed")
    from herb_price_pipeline.training.dataset import load_dataset, feature_columns
    from herb_price_pipeline.training.models import fit_tree
    data = load_dataset(write_batch(tmp_path))
    train = data.frame.loc[data.frame.split.eq("train") & data.frame.target_price_1w.notna()]
    validation = data.frame.loc[data.frame.split.eq("validation")].copy()
    validation["series_id"] = "unseen-series"
    columns = feature_columns(data, "all")
    model = fit_tree(train, columns, "target_price_1w", 42)
    assert model.named_steps["regressor"].early_stopping is False
    assert "production_area_mu" not in model.named_steps["features"].transformers_[0][2]
    assert "production_area_mu_missing" in model.named_steps["features"].transformers_[0][2]
    encoder = model.named_steps["features"].named_transformers_["identity"]
    assert "unseen-series" not in encoder.categories_[0]
    assert np.isfinite(model.predict(validation)).all()
    restored = pickle.loads(pickle.dumps(model))
    np.testing.assert_allclose(model.predict(validation), restored.predict(validation))


def test_all_models_real_training_and_test_changes_do_not_change_validation(tmp_path):
    pytest.importorskip("sklearn", reason="training extra not installed")
    from herb_price_pipeline.training.runner import train
    one = train(write_batch(tmp_path / "one"), output_root=tmp_path / "out")
    two = train(write_batch(tmp_path / "two", test_offset=1000), output_root=tmp_path / "out")
    predictions = pd.read_csv(one.predictions_path)
    assert len(predictions.model.unique()) == 7
    pd.testing.assert_frame_equal(predictions, pd.read_csv(two.predictions_path))
    assert len(list(one.directory.glob("*.pkl"))) == 3


def test_include_2025_restores_internal_boundary_but_blocks_test_labels(tmp_path):
    from herb_price_pipeline.training.dataset import load_dataset, merge_2025_training
    from herb_price_pipeline.features.quality import assert_no_future_information
    data = load_dataset(write_batch(tmp_path))
    frame, restored = merge_2025_training(data.frame)
    assert set(frame.split) == {"train", "test"}
    boundary = frame.loc[frame.week_end.eq(pd.Timestamp("2024-12-29"))]
    assert boundary.target_price_1w.notna().all()
    assert restored["target_price_1w"] == 2
    assert frame.loc[frame.week_end.eq(pd.Timestamp("2025-12-28")), "target_price_1w"].isna().all()
    assert frame.loc[frame.split.eq("train"), "week_end"].max() == pd.Timestamp("2025-12-28")
    assert_no_future_information(frame)


def test_include_2025_train_run_has_only_test_evaluation(tmp_path):
    from herb_price_pipeline.training.runner import train
    path = write_batch(tmp_path / "input")
    result = train(path, model="baseline", include_2025=True, evaluate_test=True, output_root=tmp_path / "out")
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["include_2025"] is True
    assert manifest["evaluation_splits"] == ["test"]
    assert manifest["row_counts"]["validation"]["used"] == 0
    assert manifest["restored_training_targets"]["target_price_1w"] == 2
    assert set(pd.read_csv(result.predictions_path).split) == {"test"}
    assert manifest["input_split_counts"]["validation"] > 0
    with pytest.raises(ValueError, match="evaluate_test"):
        train(path, model="baseline", include_2025=True, output_root=tmp_path / "invalid")


def test_cli_include_2025(tmp_path):
    path = write_batch(tmp_path / "input")
    assert cli.main(["train", "--features", str(path), "--model", "baseline", "--include-2025",
                     "--evaluate-test", "--output-root", str(tmp_path / "out")]) == 0


def test_test_prices_cannot_change_model_fit_after_merging_2025(tmp_path):
    pytest.importorskip("sklearn", reason="training extra not installed")
    from herb_price_pipeline.training.runner import train
    options = dict(model="hist-gradient-boosting", feature_set="price", include_2025=True,
                   evaluate_test=True, output_root=tmp_path / "out")
    one = train(write_batch(tmp_path / "one"), **options)
    two = train(write_batch(tmp_path / "two", test_offset=1000), **options)
    assert (one.directory / "hgb_price.pkl").read_bytes() == (two.directory / "hgb_price.pkl").read_bytes()
