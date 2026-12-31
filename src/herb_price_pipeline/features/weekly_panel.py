"""Calendar alignment shared by quote and weather features."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class WeeklyPanel:
    dates: pd.DatetimeIndex
    entities: pd.Index
    rows: np.ndarray
    columns: np.ndarray

    @classmethod
    def for_frame(cls, frame: pd.DataFrame, key: str) -> WeeklyPanel | None:
        if frame.empty:
            return None
        dates = pd.date_range(frame.week_end.min(), frame.week_end.max(), freq="W-SUN")
        columns, entities = pd.factorize(frame[key], sort=False)
        # Bound intermediate arrays on irregular or very long histories. Such
        # panels are processed one entity at a time by the caller.
        if len(dates) * len(entities) > min(1_000_000, 6 * len(frame)):
            return None
        rows = dates.get_indexer(frame.week_end)
        if (rows < 0).any() or (columns < 0).any():
            raise ValueError("expected Sunday observations with known identities")
        return cls(dates, entities, rows, columns)

    def values(self, observed: pd.Series) -> pd.DataFrame:
        data = np.full((len(self.dates), len(self.entities)), np.nan)
        data[self.rows, self.columns] = observed.to_numpy(dtype=float)
        return pd.DataFrame(data, index=self.dates, columns=self.entities)

    def observed(self, values: pd.DataFrame) -> np.ndarray:
        return values.to_numpy()[self.rows, self.columns]
