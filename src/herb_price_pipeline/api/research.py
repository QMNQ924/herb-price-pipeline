"""Live breadth and read-only access to versioned monthly results."""

import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from fastapi import Depends, Request
from sqlalchemy import text

from .dependencies import get_db_session
from .quality import catalog
from .pricing import ObservationPoint


def recent(session, days):
    end = session.scalar(text("SELECT max(quote_date) FROM price_observation"))
    history = defaultdict(list)
    if not end:
        return None, history
    end = date.fromisoformat(end)
    rows = session.execute(
        text("""SELECT series_id,quote_date,source_price FROM price_observation
        WHERE quote_date BETWEEN :start AND :end ORDER BY quote_date"""),
        {"start": str(end - timedelta(days=days - 1)), "end": str(end)},
    )
    for sid, day, price in rows:
        history[sid].append(ObservationPoint(date.fromisoformat(day), Decimal(str(price))))
    return end, history


def breadth(session, mapping):
    end, history = recent(session, 31)
    summary = dict(day=end, up=0, down=0, flat=0, missing=0, items=[])
    ratios = []
    for info in mapping:
        if not info["is_primary"]:
            continue
        prices = {p.quote_date: float(p.price) for p in history[info["series_id"]]}
        if not end or end not in prices or end - timedelta(days=1) not in prices:
            summary["missing"] += 1
            continue
        price = prices[end]
        change = (price / prices[end - timedelta(days=1)] - 1) * 100
        summary["up" if change > 0 else "down" if change < 0 else "flat"] += 1
        if end - timedelta(days=30) in prices:
            ratios.append(price / prices[end - timedelta(days=30)])
        summary["items"].append(dict(**info, price=price, change=change))
    summary["index"] = 100 * sum(ratios) / len(ratios) if ratios else None
    summary["n"] = len(ratios)
    return summary


def research(session, data):
    mapping = catalog(session)
    result = {"summary": breadth(session, mapping), "monthly": []}
    try:
        package = json.loads((data / "insights/current.json").read_text(encoding="utf8"))
        if package["mapping"] == mapping:
            result.update(package)
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return result


def public_research(request: Request, session=Depends(get_db_session)):
    return research(session, request.app.state.data_root)


def profile(series_id: int, request: Request, session=Depends(get_db_session)):
    from fastapi import HTTPException
    from herb_price_pipeline.database.models import PriceSeries
    from .anomalies import get_anomalies
    from .comparison import MarketComparisonQuery, get_market_comparison
    from .predictions import get_series_prediction
    from .pricing import PriceRangeQuery

    item = next((r for r in catalog(session) if r["series_id"] == series_id), None)
    if not item:
        raise HTTPException(404, "未找到公开品规")
    row = session.get(PriceSeries, series_id)
    comparison = get_market_comparison(
        session,
        MarketComparisonQuery(
            herb_id=row.herb_id, origin_id=row.origin_region_id, specification_id=row.specification_id
        ),
    )
    seasonality = session.execute(
        text("""
        SELECT substr(month,6,2) AS month, avg(price) AS mean_price,count(*) AS years FROM (
            SELECT substr(quote_date,1,7) AS month,avg(source_price) AS price
            FROM price_observation WHERE series_id=:sid
            AND quote_date < (SELECT date(max(quote_date),'start of month') FROM price_observation)
            GROUP BY substr(quote_date,1,7)
            HAVING count(distinct quote_date)=cast(strftime('%d',date(substr(quote_date,1,7)||'-01','+1 month','-1 day')) as integer)
        ) GROUP BY substr(month,6,2) ORDER BY month"""),
        {"sid": series_id},
    ).mappings()
    package = research(session, request.app.state.data_root)
    monthly = [
        dict(target=r["target"], forecast=r["forecast"])
        for r in package["monthly"]
        if r["code"] == item["code"]
    ]
    anomalies = get_anomalies(session, PriceRangeQuery(series_id=series_id))
    return dict(
        identity=item,
        comparison=comparison,
        seasonality=[dict(s) for s in seasonality],
        monthly=monthly,
        weekly=get_series_prediction(session, series_id),
        events=anomalies.items,
    )
