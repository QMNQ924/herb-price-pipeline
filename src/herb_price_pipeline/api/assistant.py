"""Local read-only market questions. Every displayed number comes from public quotes."""

from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from ..database.models import PriceObservation as Quote
from .anomalies import REFERENCE_DAYS, detect_anomalies
from .assistant_intent import Clarify, parse
from .dependencies import get_db_session
from .pricing import ObservationPoint
from .quality import catalog
from .series_analysis import comparable_markets

router = APIRouter(prefix="/api/v1/assistant")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=200)


def _latest(session, items):
    return session.scalar(select(func.max(Quote.quote_date)).where(
        Quote.series_id.in_([r["series_id"] for r in items])
    ))


def _history(session, items, start, end):
    prices = defaultdict(dict)
    for sid, day, price in session.execute(
        select(Quote.series_id, Quote.quote_date, Quote.source_price)
        .where(Quote.series_id.in_([r["series_id"] for r in items]), Quote.quote_date.between(start, end))
        .order_by(Quote.quote_date)
    ):
        if price > 0:
            prices[sid][day] = price
    return prices


def _select(items, query):
    choices = [r for r in items if not query.markets or r["market"] in query.markets]
    if query.intent == "anomaly":
        return [r for r in choices if not query.herbs or r["herb"] in query.herbs]
    if query.intent in ("up", "down"):
        return [r for r in choices if r["is_primary"]]
    selected = []
    for name in query.herbs:
        options = [r for r in choices if r["herb"] == name]
        if query.intent == "market":
            options = [r for r in items if r["herb"] == name]
        primary = next((r for r in options if r["is_primary"]), None)
        if primary:
            selected.append(primary)
        elif query.markets and query.intent == "trend" and len(options) == 1:
            selected.append(options[0])
        else:
            raise Clarify(f"{name}缺少唯一匹配的品规。请在历史价格页选择具体市场、产地和规格。")
    return selected


def _markets(session, items, query, end):
    base = _select(items, query)[0]
    lookup = {r["series_id"]: r for r in items}
    rows = [
        dict(**lookup[r["series_id"]], price=r["price"])
        for r in comparable_markets(session, base, end)
        if r["series_id"] in lookup and r["price"] > 0
        and (not query.markets or r["market"] in query.markets)
    ]
    note = (f"按{base['herb']}主品规（{base['origin']} · {base['specification']}）匹配同日、同来源、"
            "相同单位记录的报价，未纳入缺报或品规不一致的市场。")
    if len(rows) < 2 or (query.markets and len(rows) != len(query.markets)):
        return "同日可比报价不足，无法判定市场高低。", note, []
    price = rows[-1 if query.highest else 0]["price"]
    winners = [r["market"] for r in rows if r["price"] == price]
    label = ("并列" if len(winners) > 1 else "") + ("最高" if query.highest else "最低")
    answer = (f"{base['herb']}在可比的 {len(rows)} 个市场中，{'、'.join(winners)}{label}，"
              f"报价 {price:g} 元。最高与最低相差 {rows[-1]['price'] - rows[0]['price']:.2f} 元。")
    return answer, note, rows


def _ranking(rows, query):
    rising = query.intent == "up"
    direction = "上涨" if rising else "下跌"
    eligible = [r for r in rows if r["change"] is not None]
    ranked = sorted([r for r in eligible if (r["change"] > 0 if rising else r["change"] < 0)],
                    key=lambda r: -abs(r["change"]))
    note = (f"每味药材只取主品规。{len(eligible)} 味可比，{len(rows) - len(eligible)} 味因缺少有效首末报价未参与。"
            "按未舍入的涨跌幅排序，末位并列一并列出。")
    if not eligible:
        return "缺少可比的首末报价，无法排名。", note, []
    if not ranked:
        return f"可比主品规中没有{direction}的药材。", note, []
    first = ranked[0]["change"]
    leaders = "、".join(r["herb"] for r in ranked if r["change"] == first)
    answer = (f"近 {query.days} 天有 {len(ranked)} 味药材{direction}，"
              f"{leaders}的{'涨' if rising else '跌'}幅最大，达 {abs(first):.2f}%。")
    if query.limit and len(ranked) > query.limit:
        threshold = abs(ranked[query.limit - 1]["change"])
        ranked = [r for r in ranked if abs(r["change"]) >= threshold]
    return answer, note, ranked


def _changes(selected, history, query, start, end):
    rows = []
    for item in selected:
        prices = history[item["series_id"]]
        base, latest = prices.get(start), prices.get(end)
        change = (latest - base) * 100 / base if base and latest else None
        row = dict(**item, base=base, price=latest, change=change)
        if query.intent == "trend":
            row["points"] = [prices.get(start + timedelta(days=i)) for i in range(query.days + 1)]
        rows.append(row)

    if query.intent != "trend":
        answer, note, rows = _ranking(rows, query)
    else:
        parts = []
        for row in rows:
            change = row["change"]
            if change is None:
                summary = "缺少首末对照，无法计算涨跌幅"
            elif change == 0:
                summary = "首末报价持平"
            else:
                summary = ("上涨" if change > 0 else "下跌") + f" {abs(change):.2f}%"
            parts.append(row["herb"] + summary)
        answer = f"近 {query.days} 天，" + "，".join(parts) + "。"
        if len(rows) == 1 and rows[0]["price"] is not None:
            latest = format(rows[0]["price"].normalize(), "f")
            answer = f"{rows[0]['market']}的{rows[0]['herb']}最新报价为 {latest} 元。" + answer
        if len(rows) == 2 and all(r["change"] is not None for r in rows):
            delta = rows[0]["change"] - rows[1]["change"]
            answer += f"两者涨跌幅相差 {abs(delta):.2f} 个百分点。"
        note = ("按指定市场的匹配品规" if query.markets else "按每味药材的主品规")
        note += "比较首末报价。折线按自然日显示，缺报留空。"
    for row in rows:
        if row["change"] is not None:
            row["change"] = round(float(row["change"]), 2)
    return answer, note, rows


def _anomalies(selected, history, start, end):
    rows = []
    evaluated = 0
    for item in selected:
        points = [ObservationPoint(day, price) for day, price in history[item["series_id"]].items()]
        matches, count, *_ = detect_anomalies(points, start, end)
        evaluated += count
        for event in matches:
            rows.append(dict(**item, date=event.date, price=float(event.price),
                             base=float(event.previous_price), change=float(event.change_percent),
                             rules=event.rules))
    rows.sort(key=lambda r: (r["date"], abs(r["change"])), reverse=True)
    note = (f"扫描 {len(selected)} 条公开序列，共评估 {evaluated} 个有效日涨跌幅。日涨跌幅绝对值至少 5%，"
            "且超出前 60 天的 3σ 或 IQR 界限，至少需要 30 个参考值。统计命中仍需人工核实。")
    if not evaluated:
        return "连续报价或历史参考样本不足，无法判断异动。", note, []
    if not rows:
        return "可评估的报价中未检出统计异动。", note, []
    names = list(dict.fromkeys(r["herb"] for r in rows))
    label = "、".join(names[:5]) + ("等" if len(names) > 5 else "")
    answer = f"{label}共 {len(names)} 味药材出现 {len(rows)} 次统计异动。最近一次在 {rows[0]['date']}。"
    return answer, note, rows


@router.get("")
def overview(response: Response, session=Depends(get_db_session)):
    response.headers["Cache-Control"] = "no-store"
    items = catalog(session)
    return dict(as_of=_latest(session, items), herbs=sorted({r["herb"] for r in items}),
                markets=len({r["market"] for r in items}), series=len(items))


@router.post("")
def ask(body: Question, request: Request, response: Response, session=Depends(get_db_session)):
    response.headers["Cache-Control"] = "no-store"
    if request.headers.get("X-Herb-Client") != "web":
        raise HTTPException(403, "请从行情问答页发起查询")
    items = catalog(session)
    session.close()  # Release the connection during local inference.
    try:
        query = parse(body.question, items)
        items = catalog(session)
        end = _latest(session, items)
        if not end:
            raise Clarify("暂无公开报价，无法分析。")
        start = end
        if query.intent == "market":
            answer, note, rows = _markets(session, items, query, end)
        else:
            selected = _select(items, query)
            if not selected:
                raise Clarify("没有匹配的公开品规。")
            if query.intent == "anomaly":
                start = end - timedelta(days=query.days - 1)
                history = _history(session, selected, start - timedelta(days=REFERENCE_DAYS + 1), end)
                answer, note, rows = _anomalies(selected, history, start, end)
            else:
                start = end - timedelta(days=query.days)
                history = _history(session, selected, start, end)
                answer, note, rows = _changes(selected, history, query, start, end)
        return dict(intent=query.intent, mode=query.mode, notice=query.notice, as_of=end, start=start,
                    answer=answer, note=note, rows=rows)
    except Clarify as error:
        return dict(intent="help", answer=str(error), rows=[])
