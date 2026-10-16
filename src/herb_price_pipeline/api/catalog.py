from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from herb_price_pipeline.api.dependencies import get_db_session
from herb_price_pipeline.api.errors import ApiError
from herb_price_pipeline.database.models import (
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    Market,
    PriceSeries,
    Region,
)


router = APIRouter(prefix="/api/v1")


def list_public_herbs(session: Session) -> list[dict[str, object]]:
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
    return [
        {
            "id": row.id,
            "code": row.code,
            "name": row.name,
            "primary_series_id": row.primary_series_id,
        }
        for row in rows
    ]


def get_herb_filters(session: Session, herb_id: int) -> dict[str, object]:
    public_herb_id = session.scalar(
        select(Herb.id)
        .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == Herb.id)
        .where(
            Herb.id == herb_id,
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
        .join(Market, Market.id == PriceSeries.market_id)
        .join(Region, Region.id == PriceSeries.origin_region_id)
        .join(
            HerbSpecification,
            HerbSpecification.id == PriceSeries.specification_id,
        )
        .where(
            PriceSeries.herb_id == herb_id,
            PriceSeries.enabled.is_(True),
        )
        .order_by(
            Market.id,
            Region.id,
            HerbSpecification.id,
            PriceSeries.id,
        )
    ).all()

    markets: dict[int, dict[str, object]] = {}
    origins: dict[int, dict[str, object]] = {}
    specifications: dict[int, dict[str, object]] = {}
    combinations: list[dict[str, object]] = []
    for row in rows:
        markets.setdefault(
            row.market_id,
            {
                "id": row.market_id,
                "code": row.market_code,
                "name": row.market_name,
            },
        )
        origins.setdefault(
            row.origin_id,
            {
                "id": row.origin_id,
                "code": row.origin_code,
                "name": row.origin_name,
            },
        )
        specifications.setdefault(
            row.specification_id,
            {
                "id": row.specification_id,
                "name": row.specification_name,
            },
        )
        combinations.append(
            {
                "series_id": row.series_id,
                "market_id": row.market_id,
                "market_code": row.market_code,
                "market_name": row.market_name,
                "origin_id": row.origin_id,
                "origin_code": row.origin_code,
                "origin_name": row.origin_name,
                "specification_id": row.specification_id,
                "specification_name": row.specification_name,
            }
        )

    return {
        "markets": list(markets.values()),
        "origins": list(origins.values()),
        "specifications": list(specifications.values()),
        "combinations": combinations,
    }


@router.get("/herbs")
def herbs(session: Session = Depends(get_db_session)) -> list[dict[str, object]]:
    return list_public_herbs(session)


@router.get("/herbs/{herb_id}/filters")
def herb_filters(
    herb_id: int,
    session: Session = Depends(get_db_session),
) -> dict[str, object]:
    return get_herb_filters(session, herb_id)
