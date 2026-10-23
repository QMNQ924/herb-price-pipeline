from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import ApiError
from herb_price_pipeline.database.models import (
    DataSource,
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    Market,
    PriceSeries,
    Region,
)


router = APIRouter(prefix="/api/v1")


class HerbCatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    code: str
    name: str
    primary_series_id: int


class DimensionOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    code: str
    name: str


class SpecificationOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str


class SeriesCombination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series_id: int
    market_id: int
    market_code: str
    market_name: str
    origin_id: int
    origin_code: str
    origin_name: str
    specification_id: int
    specification_name: str


class HerbFilterPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    markets: list[DimensionOption]
    origins: list[DimensionOption]
    specifications: list[SpecificationOption]
    combinations: list[SeriesCombination]


def _catalog_entries(rows) -> list[HerbCatalogEntry]:
    return [
        HerbCatalogEntry(
            id=row.id,
            code=row.code,
            name=row.name,
            primary_series_id=row.primary_series_id,
        )
        for row in rows
    ]


def list_configured_herbs(session: Session) -> list[HerbCatalogEntry]:
    """Return the authoritative public configuration, including broken entries."""
    rows = session.execute(
        select(
            Herb.id,
            Herb.code,
            Herb.name,
            HerbDisplayConfig.primary_series_id,
        )
        .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == Herb.id)
        .where(HerbDisplayConfig.public_visible.is_(True))
        .order_by(HerbDisplayConfig.display_order, Herb.id)
    )
    return _catalog_entries(rows)


def list_public_herbs(session: Session) -> list[HerbCatalogEntry]:
    """Return only public entries whose configured dependencies are active."""
    rows = session.execute(
        select(
            Herb.id,
            Herb.code,
            Herb.name,
            HerbDisplayConfig.primary_series_id,
        )
        .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == Herb.id)
        .join(
            PriceSeries,
            PriceSeries.id == HerbDisplayConfig.primary_series_id,
        )
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .where(
            HerbDisplayConfig.public_visible.is_(True),
            Herb.enabled.is_(True),
            PriceSeries.enabled.is_(True),
            DataSource.enabled.is_(True),
        )
        .order_by(HerbDisplayConfig.display_order, Herb.id)
    )
    return _catalog_entries(rows)


def get_herb_filters(session: Session, herb_id: int) -> HerbFilterPayload:
    """Return one deterministic series for each public dimension combination.

    Data sources are intentionally not part of the public filtering contract. Only
    enabled sources participate, and the lowest ``PriceSeries.id`` wins when two
    enabled sources provide the same market, origin, and specification.
    """
    public_herb_id = session.scalar(
        select(Herb.id)
        .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == Herb.id)
        .where(
            Herb.id == herb_id,
            Herb.enabled.is_(True),
            HerbDisplayConfig.public_visible.is_(True),
        )
    )
    if public_herb_id is None:
        raise ApiError(
            status_code=404,
            code="HERB_NOT_FOUND",
            message="未找到指定药材",
        )

    rows = session.execute(
        select(
            PriceSeries.id.label("series_id"),
            Market.id.label("market_id"),
            Market.code.label("market_code"),
            Market.name.label("market_name"),
            Region.id.label("origin_id"),
            Region.code.label("origin_code"),
            Region.name.label("origin_name"),
            HerbSpecification.id.label("specification_id"),
            HerbSpecification.name.label("specification_name"),
        )
        .join(DataSource, DataSource.id == PriceSeries.source_id)
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(
            HerbSpecification,
            HerbSpecification.id == PriceSeries.specification_id,
        )
        .where(
            PriceSeries.herb_id == herb_id,
            PriceSeries.enabled.is_(True),
            DataSource.enabled.is_(True),
        )
        .order_by(
            Market.id,
            Region.id,
            HerbSpecification.id,
            PriceSeries.id,
        )
    ).all()

    markets: dict[int, DimensionOption] = {}
    origins: dict[int, DimensionOption] = {}
    specifications: dict[int, SpecificationOption] = {}
    combinations: list[SeriesCombination] = []
    selected_dimensions: set[tuple[int, int, int]] = set()
    for row in rows:
        dimensions = (
            row.market_id,
            row.origin_id,
            row.specification_id,
        )
        if dimensions in selected_dimensions:
            continue
        selected_dimensions.add(dimensions)
        markets.setdefault(
            row.market_id,
            DimensionOption(
                id=row.market_id,
                code=row.market_code,
                name=row.market_name,
            ),
        )
        origins.setdefault(
            row.origin_id,
            DimensionOption(
                id=row.origin_id,
                code=row.origin_code,
                name=row.origin_name,
            ),
        )
        specifications.setdefault(
            row.specification_id,
            SpecificationOption(
                id=row.specification_id,
                name=row.specification_name,
            ),
        )
        combinations.append(
            SeriesCombination(
                series_id=row.series_id,
                market_id=row.market_id,
                market_code=row.market_code,
                market_name=row.market_name,
                origin_id=row.origin_id,
                origin_code=row.origin_code,
                origin_name=row.origin_name,
                specification_id=row.specification_id,
                specification_name=row.specification_name,
            )
        )

    return HerbFilterPayload(
        markets=list(markets.values()),
        origins=list(origins.values()),
        specifications=list(specifications.values()),
        combinations=combinations,
    )


@router.get("/herbs", response_model=list[HerbCatalogEntry])
def herbs(session: Session = Depends(get_db_session)) -> list[HerbCatalogEntry]:
    return list_public_herbs(session)


@router.get("/herbs/{herb_id}/filters", response_model=HerbFilterPayload)
def herb_filters(
    herb_id: int,
    session: Session = Depends(get_db_session),
) -> HerbFilterPayload:
    return get_herb_filters(session, herb_id)
