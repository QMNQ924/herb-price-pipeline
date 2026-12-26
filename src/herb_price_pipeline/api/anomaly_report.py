"""Event-day evidence and retrospective follow-up use separate time horizons."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from herb_price_pipeline.database.models import PriceObservation
from .anomalies import AnomalyItem, AnomalyResponse, _days_before, anomaly_window, detect_anomalies
from .catalog import get_herb_filters, list_public_herbs
from .dependencies import get_db_session
from .pricing import ObservationPoint, PriceRangeQuery, _format_price, percent_change

router = APIRouter(prefix="/api/v1/anomalies")
LOOKBACK = 90


class Comparison(BaseModel):
    days: int
    change: float | None


class Risk(BaseModel):
    level: Literal["high", "medium", "low"]
    summary: str
    action: str
    changes: list[Comparison]


class FollowUp(BaseModel):
    date: date | None
    state: Literal["retained", "faded", "pending", "missing"]
    price: str | None = None


class ReportEvent(AnomalyItem):
    risk: Risk
    follow_up: FollowUp


class Report(AnomalyResponse):
    items: list[ReportEvent]


def assess(event: AnomalyItem, prices: dict[date, Decimal]) -> Risk:
    """Classify only existing hits. Never read a quote after the event."""
    price, previous = Decimal(event.price), Decimal(event.previous_price)
    size = abs(price - previous) * 100
    both = len(event.rules) == 2
    if size >= previous * 15 or (both and size >= previous * 12):
        level, action = "high", "优先复核原始报价、计价单位与规格，再对照同日其他市场的同规格报价。"
    elif size >= previous * 8:
        level, action = "medium", "核对相邻两日报价，跟踪后续报价是否回到原区间。"
    else:
        level, action = "low", "保留观察记录，留意同品规是否再次触发。"
    direction = "上涨" if price > previous else "下跌"
    rules = "、".join("3σ" if r == "3sigma" else "IQR" for r in event.rules)
    summary = f"较前日{direction} {event.change_percent.lstrip('-')}%，超出 {rules} 参考区间。"
    prior = [p for day, p in prices.items() if 0 < (event.date - day).days <= 30 and p > 0]
    if prior:
        low, high = min(prior), max(prior)
        if low == high:
            summary += f"此前 30 天中有 {len(prior)} 天有报价，均为 {low.normalize():f} 元。"
        else:
            relation = "高于" if price > high else "低于" if price < low else "仍处于"
            summary += (f"当日报价{relation}此前 30 天的报价范围"
                        f"（{low.normalize():f} 至 {high.normalize():f} 元，共 {len(prior)} 天有报价）。")
    if event.sigma_lower == event.sigma_upper == event.iqr_lower == event.iqr_upper == 0:
        summary += "此前有效日涨跌幅均为零，两条规则使用同一批样本。"
    elif event.iqr_lower == event.iqr_upper == 0:
        summary += "参考样本的四分位距为零，任何非零涨跌幅都会超出 IQR 区间，仍需结合幅度判断。"
    changes = []
    for days in (7, 30, LOOKBACK):
        base = prices.get(event.date - timedelta(days=days)) if event.date.toordinal() > days else None
        change = percent_change(price, base) if base and base > 0 else None
        changes.append(dict(days=days, change=float(change) if change is not None else None))
    return Risk(level=level, summary=summary, action=action, changes=changes)


def follow_up(event: AnomalyItem, prices: dict[date, Decimal], cutoff: date) -> FollowUp:
    target = event.date + timedelta(days=7) if (date.max - event.date).days >= 7 else None
    if not target or target > cutoff:
        return FollowUp(date=target, state="pending")
    after = prices.get(target)
    if after is None or after <= 0:
        return FollowUp(date=target, state="missing")
    base = Decimal(event.previous_price)
    move = Decimal(event.price) - base
    retained = (after - base) * 2 >= move if move > 0 else (after - base) * 2 <= move
    return FollowUp(date=target, price=_format_price(after), state="retained" if retained else "faded")


@router.get("/report", response_model=Report)
def report(query: Annotated[PriceRangeQuery, Query()], response: Response,
           session: Session = Depends(get_db_session)) -> Report:
    response.headers["Cache-Control"] = "no-store"
    data, observations = anomaly_window(session, query, LOOKBACK)
    prices = {p.quote_date: p.price for p in observations}
    cutoff = min(data.end_date, data.data_as_of or data.end_date)
    items = [
        ReportEvent(**event.model_dump(), risk=assess(event, prices),
                    follow_up=follow_up(event, prices, cutoff))
        for event in data.items
    ]
    return Report(**data.model_dump(exclude={"items"}), items=items)


class PublicEvent(ReportEvent):
    herb_id: int
    series_id: int
    herb: str
    market: str
    origin: str
    specification: str


class Overview(BaseModel):
    series_count: int
    start_date: date | None
    end_date: date | None
    evaluated_days: int
    items: list[PublicEvent]


@router.get("/overview")
def overview(response: Response, session: Session = Depends(get_db_session)) -> Overview:
    """Use the same visible combinations as the picker, including a distinct primary."""
    response.headers["Cache-Control"] = "no-store"
    catalog = {}
    for herb in list_public_herbs(session):
        filters = get_herb_filters(session, herb.id)
        for entry in [*filters.combinations, filters.primary_combination]:
            if entry:
                catalog[entry.series_id] = dict(
                    herb_id=herb.id, series_id=entry.series_id, herb=herb.name,
                    market=entry.market_name, origin=entry.origin_name,
                    specification=entry.specification_name,
                )
    p = PriceObservation
    public = p.series_id.in_(list(catalog))
    end = session.scalar(select(func.max(p.quote_date)).where(public))
    result = Overview(series_count=len(catalog), start_date=None, end_date=end,
                      evaluated_days=0, items=[])
    if end is None:
        return result
    start = _days_before(end, 89)
    result.start_date = start
    history = defaultdict(list)
    for sid, day, price in session.execute(
        select(p.series_id, p.quote_date, p.source_price)
        .where(public, p.quote_date.between(_days_before(start, LOOKBACK), end))
    ):
        history[sid].append(ObservationPoint(day, price))
    for sid, points in history.items():
        hits, evaluated, *_ = detect_anomalies(points, start, end)
        result.evaluated_days += evaluated
        prices = {point.quote_date: point.price for point in points}
        for event in hits:
            result.items.append(PublicEvent(
                **catalog[sid], **event.model_dump(),
                risk=assess(event, prices), follow_up=follow_up(event, prices, end),
            ))
    result.items.sort(key=lambda item: (item.date, -item.series_id), reverse=True)
    return result
