"""Retrospective notifications tied to exact quote revisions and statistical rules."""

import hashlib
import json
import os
from datetime import timedelta
from decimal import Decimal

import httpx
from fastapi import HTTPException

from .anomalies import detect_anomalies
from .quality import catalog
from .research import recent, research


def events(session, mapping):
    end, series = recent(session, 151)
    if not end:
        return []
    rows = []
    for item in mapping:
        points = series[item["series_id"]]
        matches, *_ = detect_anomalies(points, end - timedelta(days=89), end)
        for event in matches:
            data = event.model_dump(mode="json")
            key = hashlib.sha256(json.dumps([item["code"], data], sort_keys=True).encode()).hexdigest()
            rows.append(dict(**item, **data, key=key))
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def inbox(db, user, session, mapping):
    watching = {
        r["code"]: r["threshold"] for r in db.execute("SELECT * FROM watch WHERE owner=?", (user["id"],))
    }
    reviews = {r["event"]: r for r in db.execute("SELECT * FROM reviews")}
    feedback = {}
    for row in db.execute("SELECT * FROM feedback"):
        if user["role"] == "analyst" or user["id"] == row["owner"]:
            feedback.setdefault(row["event"], []).append(row["note"])
    rows = events(session, mapping)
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
    return {"watch": watching, "alerts": rows}


def validate(session, key):
    if not any(r["key"] == key for r in events(session, catalog(session))):
        raise HTTPException(409, "异动已过期或报价有修订，请刷新")


def generate(session, root):
    result = research(session, root.parent)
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
    model = os.environ.get("HERB_LOCAL_MODEL")
    if model:
        try:
            with httpx.Client(timeout=45, trust_env=False) as client:
                r = client.post(
                    "http://127.0.0.1:11434/api/generate",
                    json={
                        "model": model,
                        "stream": False,
                        "options": {"temperature": 0},
                        "prompt": "基于以下行情事实用简体中文写一段简短提示，不添加数字、原因或交易建议。"
                        + message,
                    },
                )
                r.raise_for_status()
                extra = r.json()["response"].strip()
                if extra:
                    return dict(
                        day=day, mode="local", text=message + " 模型解读（待核实）" + extra[:600]
                    )
        except (httpx.HTTPError, KeyError, ValueError, AttributeError, TypeError):
            pass
    return dict(day=day, mode="template", text=message)
