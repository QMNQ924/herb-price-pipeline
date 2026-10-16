"""Homepage herb display configuration."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from herb_price_pipeline.database.models import Herb, HerbDisplayConfig, PriceSeries


@dataclass(frozen=True)
class DisplayEntry:
    herb_code: str
    primary_series_code: str
    display_order: int


def apply_display_config(
    session_factory: sessionmaker[Session], entries: list[DisplayEntry]
) -> dict[str, int]:
    """Insert or update homepage display settings for the configured herbs."""
    with session_factory.begin() as session:
        for entry in entries:
            herb = session.scalar(select(Herb).where(Herb.code == entry.herb_code))
            if herb is None:
                raise ValueError(f"herb does not exist: {entry.herb_code}")

            series = session.scalar(
                select(PriceSeries).where(
                    PriceSeries.series_code == entry.primary_series_code
                )
            )
            if series is None:
                raise ValueError(
                    f"series does not exist: {entry.primary_series_code}"
                )
            if series.herb_id != herb.id:
                raise ValueError(
                    f"series {entry.primary_series_code} does not belong to herb "
                    f"{entry.herb_code}"
                )

            config = session.get(HerbDisplayConfig, herb.id)
            if config is None:
                config = HerbDisplayConfig(herb_id=herb.id)
                session.add(config)
            config.primary_series_id = series.id
            config.display_order = entry.display_order
            config.public_visible = True

    return {"configured": len(entries)}
