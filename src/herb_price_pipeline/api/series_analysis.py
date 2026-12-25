"""Read-only, local analysis for one public price series at its latest quote."""

from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import math
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from . import alerts
from .anomalies import get_anomalies
from .anomaly_report import build_report as anomaly_report
from .dependencies import get_db_session
from .mining import mining_snapshot
from .predictions import get_series_prediction
from .pricing import PriceRangeQuery
from .quality import catalog
from .research import research

router = APIRouter(prefix="/api/v1/profile")
_model_lock = Lock()


class Interpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^[0-9a-f]{64}$")


def _pct(price, base):
    if base is None or base <= 0:
        return None
    return round(float(100 * (price - base) / base), 2)


def _season(points, end):
    months = defaultdict(list)
    for day, price in points.items():
        if day.month == end.month and day.year < end.year:
            months[day.year].append(price)
    means = [
        sum(values) / len(values) for year, values in months.items()
        if len(values) == monthrange(year, end.month)[1]
    ]
    if not means:
        return None
    mean = sum(means) / len(means)
    return dict(mean=round(float(mean), 4), years=len(means), change=_pct(points[end], mean))


def comparable_markets(session, item, end):
    # A quote on another date, under a different source or using different units is not a peer.
    rows = session.execute(text("""
        SELECT s.id, m.name, p.source_price FROM price_series base
        JOIN price_series s ON s.herb_id=base.herb_id AND s.source_id=base.source_id
          AND s.origin_region_id=base.origin_region_id AND s.specification_id=base.specification_id
          AND s.source_unit IS base.source_unit AND s.unit_status=base.unit_status AND s.enabled=1
        JOIN market m ON m.id=s.market_id AND m.enabled=1
        JOIN price_observation p ON p.series_id=s.id AND p.quote_date=:day
        WHERE base.id=:sid AND (s.market_id<>base.market_id OR s.id=base.id)
        ORDER BY p.source_price, m.id, s.id
    """), {"sid": item["series_id"], "day": end.isoformat()})
    quotes = {}
    for sid, market, price in rows:
        quotes.setdefault(market, dict(series_id=sid, market=market, price=float(price)))
    return list(quotes.values()) if len(quotes) >= 2 else []


def _relations(session, item, end):
    if not item["is_primary"]:
        return [], "该品规不是关联研究的主序列，未套用其他市场的结果。"
    snapshot = mining_snapshot(session)
    if snapshot.status != "ready":
        return [], "关联研究批次暂不可用。"
    bundle = snapshot.analysis
    if bundle.data_as_of > end.isoformat():
        return [], "关联批次晚于本品规末次报价，已略去。"
    mapping = {v.series_id: v for v in bundle.coverage if v.included}
    code = item["code"]
    peers = []
    for pair in bundle.correlations:
        key = (pair.left_series_id, pair.right_series_id)
        if code not in key or pair.discovery_r is None:
            continue
        other = mapping.get(key[1] if key[0] == code else key[0])
        if code in mapping and other:
            peers.append(dict(herb=other.herb, herb_id=other.herb_id, market=other.market,
                              series_id=other.api_series_id, discovery=pair.discovery_r,
                              later=pair.later_r, n=pair.discovery_n, later_n=pair.later_n))
    peers.sort(key=lambda r: (-abs(r["discovery"]), r["series_id"]))
    if not peers:
        return [], "该品规没有可用的同期相关系数。"
    return peers[:3], (
        f"按发现期（{bundle.discovery_period.start} 至 {bundle.discovery_period.end}）月收益率相关系数"
        f"绝对值排序。后续期为 {bundle.later_period.start} 至 {bundle.later_period.end or '暂无'}。"
        "同期相关不能证明因果关系或预测能力。"
    )


def _forecasts(session, item, data_root):
    prediction = get_series_prediction(session, item["series_id"])
    forecast = getattr(prediction, "forecast", None)
    weekly = None
    if prediction.points and forecast:
        point = prediction.points[0]
        weekly = dict(target=point.target_date.isoformat(), price=float(point.predicted_price),
                      model=forecast.model_label, as_of=forecast.data_as_of.isoformat(),
                      stale=forecast.is_stale, weather=forecast.weather_complete,
                      mae=forecast.validation.mae, baseline_mae=forecast.validation.baseline_mae)
    monthly = []
    package = research(session, data_root)
    for row in package.get("monthly") or []:
        if not isinstance(row, dict) or row.get("code") != item["code"]:
            continue
        try:
            metrics = {m["model"]: m for m in row["metrics"]}
            models = []
            for key, label in (("arima", "ARIMA"), ("lstm_multivariate", "多品种 LSTM"),
                               ("last_value", "最近值")):
                price, mae = float(row["forecast"][key]), float(metrics[key]["mae"])
                if not (math.isfinite(price) and math.isfinite(mae)) or min(price, mae) < 0:
                    raise ValueError
                models.append(dict(label=label, price=price, mae=mae, n=metrics[key]["n"]))
            monthly.append(dict(target=row["target"], month=row["month"], models=models))
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    return weekly, monthly


def build_report(session, data_root, series_id):
    item = next((r for r in catalog(session) if r["series_id"] == series_id), None)
    if not item:
        raise HTTPException(404, "未找到公开品规")
    points = {
        date.fromisoformat(day): Decimal(str(price))
        for day, price in session.execute(text("""
            SELECT quote_date, source_price FROM price_observation
            WHERE series_id=:sid ORDER BY quote_date
        """), {"sid": series_id})
    }
    if not points:
        raise HTTPException(404, "该品规暂无报价")
    end = max(points)
    latest = points[end]
    changes = []
    for offset in (7, 30, 90):
        base_day = end - timedelta(days=offset)
        base = points.get(base_day)
        changes.append(dict(days=offset, date=base_day.isoformat(),
                            base=float(base) if base is not None else None, change=_pct(latest, base)))
    window = [p for day, p in points.items() if day > end - timedelta(days=90)]
    rank = sum(p < latest for p in window) + window.count(latest) / 2
    anomalies = get_anomalies(session, PriceRangeQuery(series_id=series_id))
    event = max(anomalies.items, key=lambda item: item.date, default=None)
    markets = comparable_markets(session, item, end)
    peers, note = _relations(session, item, end)
    weekly, monthly = _forecasts(session, item, data_root)
    db_day = session.scalar(text("SELECT max(quote_date) FROM price_observation"))
    report = dict(
        identity=item, as_of=end.isoformat(), db_day=db_day, latest=float(latest), changes=changes,
        days=len(window), low=float(min(window)), high=float(max(window)),
        percentile=round(100 * rank / len(window), 2), season=_season(points, end),
        markets=markets, peers=peers, peer_note=note, weekly=weekly, monthly=monthly,
        events=dict(count=len(anomalies.items), evaluated=anomalies.evaluated_days,
                    last=event.model_dump(mode="json") if event else None),
        model_enabled=bool(alerts.configured_model()),
    )
    encoded = json.dumps(report, sort_keys=True, allow_nan=False).encode()
    report["version"] = sha256(encoded).hexdigest()
    return report


def _context(report):
    # Do not pass free-form user text, history rows or exact values to the language model.
    trends = []
    for label, row in zip(("七天", "三十天", "九十天"), report["changes"]):
        change = row["change"]
        status = "缺少对照报价" if change is None else (
            "上涨" if change > 0 else "下跌" if change < 0 else "持平"
        )
        trends.append(f"与{label}前相比{status}")
    return "，".join(trends)


@router.get("/{series_id}/analysis")
def report(series_id: int, request: Request, response: Response, session=Depends(get_db_session)):
    response.headers["Cache-Control"] = "no-store"
    return build_report(session, request.app.state.data_root, series_id)


@router.post("/{series_id}/analysis")
def interpret(series_id: int, body: Interpretation, request: Request, response: Response,
              session=Depends(get_db_session)):
    response.headers["Cache-Control"] = "no-store"
    if request.headers.get("X-Herb-Client") != "web":
        raise HTTPException(403, "请从历史价格页发起分析")
    data = build_report(session, request.app.state.data_root, series_id)
    if data["version"] != body.version:
        raise HTTPException(409, "行情或研究批次已更新，请重新分析")
    return _interpret_changes(session, data, body.version)


@router.post("/{series_id}/anomalies/{day}")
def interpret_event(series_id: int, day: date, body: Interpretation, request: Request,
                    response: Response, session=Depends(get_db_session)):
    response.headers["Cache-Control"] = "no-store"
    if request.headers.get("X-Herb-Client") != "web":
        raise HTTPException(403, "请从异动检测页发起解读")
    report = anomaly_report(session, PriceRangeQuery(series_id=series_id, start_date=day, end_date=day))
    if not report.items or report.items[0].risk.version != body.version:
        raise HTTPException(409, "异动依据已变化，请刷新后重试")
    risk = report.items[0].risk
    result = _interpret_changes(session, dict(as_of=str(day), changes=risk.model_dump()["changes"]),
                                body.version)
    result["text"] = result["text"].replace("最新报价", "异动日报价")
    return result


def _interpret_changes(session, data, version):
    if all(c["change"] is None for c in data["changes"]):
        return dict(mode="template", version=version, text="",
                    notice="三个对照日均无有效报价，无法解读涨跌方向。")
    session.close()
    if not _model_lock.acquire(blocking=False):
        raise HTTPException(429, "正在解读其他品规，请稍后重试")
    try:
        result = alerts.generate(data["as_of"], "", _context(data), single_series=True)
        return dict(mode=result["mode"], version=version, text=result["text"],
                    notice=result["notice"])
    finally:
        _model_lock.release()
