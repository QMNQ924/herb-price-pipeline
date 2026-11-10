import hashlib
import json
import pickle

import numpy as np
import pandas as pd
import pytest

from test_training import write_batch


def collection_batch(folder):
    from test_multisource_features import quotes_frame
    from multisource_fixtures import write_collection
    quotes = quotes_frame().assign(herb="herb-a")
    quotes = pd.concat([quotes, quotes.assign(quote_date=quotes.quote_date.str.replace("2025", "2024"))])
    return write_collection(folder, quotes)


@pytest.mark.parametrize("status", ["blocked", "partial", "running"])
def test_experiment_rejects_incomplete_collection_before_output(tmp_path, status):
    from herb_price_pipeline.multisource.experiment import run_experiment
    features = write_batch(tmp_path / "base")
    collection = collection_batch(tmp_path / "collection")
    path = collection / "manifest.json"
    m = json.loads(path.read_text(encoding="utf-8")); m["status"] = status
    path.write_text(json.dumps(m), encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="complete"):
        run_experiment(features, collection, out)
    assert not out.exists()


def test_real_comparison_artifacts_identical_samples_and_reload(tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    from herb_price_pipeline.multisource import experiment
    from herb_price_pipeline.multisource.experiment import run_experiment
    from herb_price_pipeline.training.models import fit_tree, predict_tree
    fitted_dates = []
    def checked_fit(training, *args):
        assert set(training.split) == {"train"}
        assert training.week_end.dt.year.le(2024).all()
        fitted_dates.append(training.week_end.tolist())
        return fit_tree(training, *args)
    monkeypatch.setattr(experiment, "fit_tree", checked_fit)
    features = write_batch(tmp_path / "base")
    collection = collection_batch(tmp_path / "collection")
    result = run_experiment(features, collection, tmp_path / "out", "retrospective_next_day")
    assert len(fitted_dates) == 2
    assert fitted_dates[0] == fitted_dates[1]
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    predictions = pd.read_csv(result.predictions_path)
    assert set(predictions.model) == {"naive", "hgb_original", "hgb_multisource"}
    assert set(predictions.split) == {"validation"}
    grouped = predictions.groupby("model")
    keys = ["series_id", "week_end", "actual"]
    for _, part in grouped:
        pd.testing.assert_frame_equal(part[keys].reset_index(drop=True),
                                      grouped.get_group("naive")[keys].reset_index(drop=True))
    assert manifest["test_evaluated"] is False
    assert manifest["row_counts"]["test"]["used"] == 0
    assert manifest["fit_date_range"]["end"] <= "2024-12-31"
    assert manifest["input"]["sha256"] == hashlib.sha256(features.read_bytes()).hexdigest()
    assert manifest["collection"]["manifest_sha256"] == hashlib.sha256((collection / "manifest.json").read_bytes()).hexdigest()
    assert len(manifest["source_tree_sha256"]) == 64
    for name, digest in manifest["artifacts"].items():
        assert hashlib.sha256((result.directory / name).read_bytes()).hexdigest() == digest
    assert "ms_kmzyw_return_1w" in manifest["models"]["hgb_multisource"]["dropped_all_missing_train"]
    metrics = json.loads(result.metrics_path.read_text(encoding="utf-8"))
    for name in predictions.model.unique():
        assert set(metrics[name]) == {"validation", "source_covered", "changed"}
        assert metrics[name]["source_covered"]["overall"]["n"] > 0
    enriched = pd.read_csv(result.directory / "enriched_features.csv")
    validation = enriched.loc[enriched.split.eq("validation") & enriched.target_price_1w.notna()]
    with (result.directory / "hgb_multisource.pkl").open("rb") as stream:
        model = pickle.load(stream)
    np.testing.assert_allclose(predict_tree(model, validation), grouped.get_group("hgb_multisource").predicted)


def test_test_data_cannot_change_fitted_models_or_validation(tmp_path):
    pytest.importorskip("sklearn")
    from herb_price_pipeline.multisource.experiment import run_experiment
    collection = collection_batch(tmp_path / "collection")
    one = run_experiment(write_batch(tmp_path / "one"), collection, tmp_path / "out")
    two = run_experiment(write_batch(tmp_path / "two", test_offset=123456), collection, tmp_path / "out")
    assert one.predictions_path.read_bytes() == two.predictions_path.read_bytes()
    for name in ("hgb_original", "hgb_multisource"):
        assert (one.directory / f"{name}.pkl").read_bytes() == (two.directory / f"{name}.pkl").read_bytes()
    manifest = json.loads(one.manifest_path.read_text(encoding="utf-8"))
    assert manifest["feature_audit"]["excluded_unknown_availability"] > 0


def test_invalid_inputs_create_no_outputs_and_collision_preserves_run(tmp_path, monkeypatch):
    from herb_price_pipeline.multisource import experiment
    features = write_batch(tmp_path / "base")
    collection = collection_batch(tmp_path / "collection")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="availability_mode"):
        experiment.run_experiment(features, collection, out, "invalid")
    assert not out.exists()
    with pytest.raises(ValueError, match="output_root"):
        experiment.run_experiment(features, collection, collection)
    monkeypatch.setattr(experiment, "new_run_id", lambda: "20261029T010000000000Z")
    first = experiment.run_experiment(features, collection, out)
    before = first.manifest_path.read_bytes()
    with pytest.raises(FileExistsError):
        experiment.run_experiment(features, collection, out)
    assert first.manifest_path.read_bytes() == before
    assert len(list(out.iterdir())) == 1


def test_cli_invalid_input_is_concise(tmp_path, capsys):
    from herb_price_pipeline.multisource.experiment import main
    assert main(["--features", str(tmp_path / "missing.csv"), "--collection", str(tmp_path),
                 "--output-root", str(tmp_path / "out")]) == 1
    assert "Traceback" not in capsys.readouterr().err


def test_input_tampering_and_failed_write_leave_no_run(tmp_path, monkeypatch):
    from herb_price_pipeline.multisource import experiment
    features = write_batch(tmp_path / "base")
    collection = collection_batch(tmp_path / "collection")
    before = (collection / "raw.json").read_bytes()
    (collection / "raw.json").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash"):
        experiment.run_experiment(features, collection, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    (collection / "raw.json").write_bytes(before)
    def fail(*args, **kwargs):
        raise OSError("disk write failure")
    monkeypatch.setattr(experiment, "write_json", fail)
    with pytest.raises(OSError, match="disk write failure"):
        experiment.run_experiment(features, collection, tmp_path / "out")
    assert not list((tmp_path / "out").iterdir())
