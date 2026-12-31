"""Retrospective notifications tied to exact quote revisions and statistical rules."""

import hashlib
import json
import os
import re
from datetime import timedelta
from decimal import Decimal

import httpx
from fastapi import HTTPException

from .anomalies import detect_anomalies
from .anomaly_report import LOOKBACK, assess, follow_up
from .quality import catalog
from .research import recent, research


def events(session, mapping):
    return _scan(session, mapping)[1]


def _scan(session, mapping):
    end, series = recent(session, 90 + LOOKBACK, [item["series_id"] for item in mapping])
    if not end:
        return None, []
    rows = []
    for item in mapping:
        points = series[item["series_id"]]
        matches, *_ = detect_anomalies(points, end - timedelta(days=89), end)
        prices = {p.quote_date: p.price for p in points}
        for event in matches:
            data = event.model_dump(mode="json")
            key = hashlib.sha256(json.dumps([item["code"], data], sort_keys=True).encode()).hexdigest()
            # Preserve the original event key across interpretation and follow-up changes.
            rows.append(dict(**item, **data, key=key,
                             risk=assess(event, prices, item["series_id"]),
                             follow_up=follow_up(event, prices, end)))
    return end, sorted(rows, key=lambda r: r["date"], reverse=True)


def public_snapshot(session):
    mapping = catalog(session)
    return mapping, _scan(session, mapping)


def inbox(db, user, public_events):
    watching = {
        r["code"]: r["threshold"] for r in db.execute("SELECT * FROM watch WHERE owner=?", (user["id"],))
    }
    reviews = {r["event"]: r for r in db.execute("SELECT * FROM reviews")}
    feedback = {}
    for row in db.execute("SELECT * FROM feedback"):
        if user["role"] == "analyst" or user["id"] == row["owner"]:
            feedback.setdefault(row["event"], []).append(row["note"])
    end, events_for_all = public_events
    rows = [dict(event) for event in events_for_all]
    for row in rows:
        key = row["key"]
        review = reviews.get(key)
        threshold = watching.get(row["code"])
        change = abs(
            (Decimal(row["price"]) - Decimal(row["previous_price"]))
            * 100
            / Decimal(row["previous_price"])
        )
        row.update(
            status=review["status"] if review else "pending",
            note=review["note"] if review else "",
            feedback=feedback.get(key, []),
            watched=threshold is not None and change >= Decimal(str(threshold)),
        )
    return {"watch": watching, "alerts": rows, "alert_end": end}


def validate(session, key):
    if not any(r["key"] == key for r in events(session, catalog(session))):
        raise HTTPException(409, "异动已过期或报价有修订，请刷新")


def facts(session, data_root):
    result = research(session, data_root)
    summary = result["summary"]
    alerts = events(session, catalog(session))
    day = str(summary["day"] or "暂无报价")
    message = (
        f"{day}，主品规中 {summary['up']} 味上涨，{summary['down']} 味下跌，"
        f"{summary['flat']} 味持平，{summary['missing']} 味无法计算日涨跌。"
        f"全部公开品规近 90 天共检测到 {len(alerts)} 次异动。"
    )
    if alerts:
        first = alerts[0]
        message += f" 最近一条为 {first['date']} {first['herb']}（{first['market']}），日涨跌 {first['change_percent']}%。"
    if result["monthly"]:
        message += f" 月度预测基于 {result['month']} 及以前的完整月份，覆盖 {len(result['monthly']) // 2} 个品规。"
    # Keep exact values in the verified text and give the model only qualitative facts.
    directions = [label for key, label in (("up", "上涨"), ("down", "下跌"), ("flat", "持平"))
                  if summary[key]]
    if not directions:
        trend = "主品规均缺少可比报价"
    elif len(directions) == 1:
        trend = "可比较的主品规全部" + directions[0]
    else:
        trend = "主品规中存在" + "、".join(directions) + "的报价"
    if summary["missing"] and directions:
        trend += "，部分主品规缺少可比报价"
    history = "有统计异动" if alerts else "未检出统计异动"
    context = f"今日：{trend}。近九十天：全部公开品规的监测范围内{history}。"
    return day, message, context


def configured_model():
    return os.getenv("HERB_LOCAL_MODEL", "").strip()


def _matches_comparisons(context, reply):
    """Allow grouped dates, but require every horizon and direction exactly once."""
    periods = ("七天前", "三十天前", "九十天前")
    directions = ("持平", "上涨", "下跌", "缺少对照报价")
    tokens = re.compile("|".join(periods + directions))
    remaining = tokens.sub("", reply)
    if re.sub(r"最新报价|与|相比|同样|均|也|都|和|及|[，。、]", "", remaining):
        return False
    matches = {}
    pending = []
    for token in tokens.findall(reply):
        if token in periods:
            if token in matches or token in pending:
                return False
            pending.append(token)
        elif pending:
            for period in pending:
                matches[period] = token
            pending.clear()
        else:
            return False
    return not pending and len(matches) == 3 and all(
        f"与{period}相比{direction}" in context for period, direction in matches.items()
    )


def generate(day, message, context, *, single_series=False):
    """Only the computed public summary may leave this process, over loopback."""
    model = configured_model()
    result = dict(day=day, mode="template", text=message, notice="未启用本地模型，仅整理行情统计。")
    if not model:
        return result
    if not re.fullmatch(r"[a-zA-Z0-9_./:-]+", model) or "cloud" in model.lower():
        result["notice"] = "请配置本机已下载的离线模型。"
        return result
    if single_series:
        instruction = (
            "请将下列三个独立的时点比较合并成一句简洁的中文。以“最新报价”开头，保留所有时间和涨跌方向，"
            "用中文数字。只比较时点，不描述期间过程，不做推断，不要建议。材料："
        )
    else:
        instruction = (
            "请为行情简报写一段简短的中文解读，严格遵循材料。"
            "分别说明主品规当日表现和全部品规历史监测的口径，强调两者不能直接比较。"
            "不添加数字、药名、原因、预测或建议，不写标题。材料："
        )
    try:
        with httpx.Client(timeout=httpx.Timeout(120, connect=5), trust_env=False) as client:
            response = client.post(
                "http://127.0.0.1:11434/api/generate",
                json={
                    "model": model,
                    "stream": False,
                    "options": {"temperature": 0, "num_predict": 160, "num_ctx": 2048},
                    "prompt": instruction + context,
                },
            )
            response.raise_for_status()
            payload = response.json()
        extra = payload["response"].strip()
        if (
            payload.get("done") is not True or payload.get("done_reason") == "length"
            or not 6 <= len(extra) <= 200 or not re.search(r"[一-龥]", extra)
            or re.search(r"\d|[%％<>]|买入|卖出|抄底|建仓|加仓|减仓|投资建议|买进|获利|预计|导致|由于", extra)
        ):
            raise ValueError("invalid commentary")
        if "全部持平" in context and any(term in extra for term in ("上涨", "下跌", "走高", "走低")):
            raise ValueError("unexpected direction")
        if single_series:
            if not _matches_comparisons(context, extra):
                raise ValueError("inconsistent comparisons")
            return dict(day=day, mode="local", text=extra, notice=f"本地模型 {model} · 请结合下方数据核对")
        return dict(day=day, mode="local", text=message + "\n模型解读：" + extra,
                    notice=f"由本地模型 {model} 辅助生成，请核对后发布。")
    except httpx.TimeoutException:
        result["notice"] = "本地模型响应超时，已保留统计摘要。"
    except httpx.HTTPError:
        result["notice"] = "本地模型不可用，请检查服务和模型名称。已保留统计摘要。"
    except (KeyError, ValueError, AttributeError, TypeError):
        result["notice"] = "模型回复不完整或未通过内容检查，已保留统计摘要。"
    return result
