from __future__ import annotations

import numpy as np
import pandas as pd


TREE_PARAMETERS = dict(learning_rate=0.05, max_iter=100, max_leaf_nodes=15,
                       min_samples_leaf=20, early_stopping=False, loss="squared_error")
BASELINE_COLUMNS = {"naive": "price_close", **{f"ma_{n}w": f"price_rolling_mean_{n}w" for n in (4, 8, 13)}}


def baseline_predictions(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    predictions = {name: frame[column].to_numpy(dtype=float) for name, column in BASELINE_COLUMNS.items()}
    if not all(np.isfinite(values).all() for values in predictions.values()):
        raise ValueError("baseline inputs must be finite; missing targets/features are not interpolated")
    return predictions


def require_sklearn():
    try:
        import sklearn
    except ImportError as exc:
        raise RuntimeError('Tree training requires the training extra: python -m pip install -e ".[training]"') from exc
    return sklearn


def fit_tree(train: pd.DataFrame, columns: list[str], target: str, seed: int):
    require_sklearn()
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OrdinalEncoder
    from threadpoolctl import threadpool_limits

    # A field never observed during training cannot supply a learned split.
    # Removing it also avoids all-NaN binning failures in some sklearn versions.
    columns = [column for column in columns if train[column].notna().any()]
    # Unknown series are missing categories, never an ordinal continuation.
    features = ColumnTransformer([
        ("numeric", "passthrough", columns),
        ("identity", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=np.nan), ["series_id"]),
    ], remainder="drop")
    regressor = HistGradientBoostingRegressor(
        **TREE_PARAMETERS, random_state=seed,
        categorical_features=[False] * len(columns) + [True],
    )
    model = Pipeline([("features", features), ("regressor", regressor)])
    with threadpool_limits(limits=1):
        model.fit(train, train[target])
    return model


def predict_tree(model, frame: pd.DataFrame) -> np.ndarray:
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1):
        return model.predict(frame)
