"""Homepage herb display configuration."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from herb_price_pipeline.database.dimension_codes import generated_dimension_code
from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    PriceSeries,
)


@dataclass(frozen=True)
class DisplayEntry:
    herb_code: str
    primary_series_code: str
    display_order: int


def apply_display_config(
    session_factory: sessionmaker[Session], entries: list[DisplayEntry]
) -> dict[str, int]:
    """Replace the authoritative set of public homepage display settings."""
    seen_herb_codes: set[str] = set()
    seen_series_codes: set[str] = set()
    seen_display_orders: set[int] = set()
    for entry in entries:
        if entry.herb_code in seen_herb_codes:
            raise ValueError(f"duplicate herb_code: {entry.herb_code}")
        if entry.primary_series_code in seen_series_codes:
            raise ValueError(
                f"duplicate primary_series_code: {entry.primary_series_code}"
            )
        if entry.display_order in seen_display_orders:
            raise ValueError(f"duplicate display_order: {entry.display_order}")
        seen_herb_codes.add(entry.herb_code)
        seen_series_codes.add(entry.primary_series_code)
        seen_display_orders.add(entry.display_order)

    with session_factory.begin() as session:
        resolved_entries: list[tuple[DisplayEntry, Herb, PriceSeries]] = []
        for entry in entries:
            series = session.scalar(
                select(PriceSeries).where(
                    PriceSeries.series_code == entry.primary_series_code
                )
            )
            if series is None:
                raise ValueError(
                    f"series does not exist: {entry.primary_series_code}"
                )

            herb = session.scalar(select(Herb).where(Herb.code == entry.herb_code))
            if herb is None:
                series_herb = session.get(Herb, series.herb_id)
                if (
                    series_herb is None
                    or series_herb.code
                    != generated_dimension_code("herb", series_herb.name)
                ):
                    raise ValueError(f"herb does not exist: {entry.herb_code}")
                source = session.get(DataSource, series.source_id)
                expected_series_prefix = (
                    f"{source.code}-{entry.herb_code}-" if source is not None else None
                )
                if expected_series_prefix is None or not series.series_code.startswith(
                    expected_series_prefix
                ):
                    raise ValueError(
                        f"public herb code {entry.herb_code} does not match series "
                        f"{entry.primary_series_code}"
                    )
                series_herb.code = entry.herb_code
                herb = series_herb
            if series.herb_id != herb.id:
                raise ValueError(
                    f"series {entry.primary_series_code} does not belong to herb "
                    f"{entry.herb_code}"
                )
            resolved_entries.append((entry, herb, series))

        configured_herb_ids = [herb.id for _, herb, _ in resolved_entries]
        hide_statement = update(HerbDisplayConfig).values(public_visible=False)
        if configured_herb_ids:
            hide_statement = hide_statement.where(
                HerbDisplayConfig.herb_id.not_in(configured_herb_ids)
            )
        session.execute(hide_statement)

        for entry, herb, series in resolved_entries:
            config = session.get(HerbDisplayConfig, herb.id)
            if config is None:
                config = HerbDisplayConfig(herb_id=herb.id)
                session.add(config)
            config.primary_series_id = series.id
            config.display_order = entry.display_order
            config.public_visible = True

    return {"configured": len(entries)}
