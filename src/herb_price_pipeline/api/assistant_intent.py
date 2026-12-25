"""Resolve a bounded question against the public catalog. No generated SQL."""

import re
from dataclasses import dataclass
from threading import Lock
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from .alerts import configured_model

_model_lock = Lock()
_DIGITS = "零一二三四五六七八九"
_NUMBER = r"[0-9零一二两三四五六七八九十百]+"
_PERIOD = re.compile(rf"({_NUMBER})个?(天|日|周|星期|月|季度|年)")
_UNITS = {"天": 1, "日": 1, "周": 7, "星期": 7, "月": 30, "季度": 90, "年": 365}
_GUIDE = "可以问涨跌排名、药材走势、同日市场比价或近期异动。请写明药名或试试下方示例。"


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["up", "down", "trend", "market", "anomaly", "help"]


@dataclass
class Query:
    intent: str
    herbs: list[str]
    markets: list[str]
    days: int
    limit: int | None
    highest: bool
    mode: str
    notice: str


class Clarify(ValueError):
    pass


def _number(value):
    value = value.replace("两", "二")
    if value.isdecimal():
        return int(value)
    if value in _DIGITS and len(value) == 1:
        return _DIGITS.index(value)
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", value):
        tens, ones = value.split("十")
        return _DIGITS.index(tens or "一") * 10 + _DIGITS.index(ones or "零")
    raise Clarify("请用数字表示范围，例如近 30 天、前 5 名。")


def _classify(masked, fallback):
    model = configured_model()
    if not model:
        return fallback, "rules", "本地模型未启用，使用关键词识别。"
    if not re.fullmatch(r"[a-zA-Z0-9_./:-]+", model) or "cloud" in model.lower():
        return fallback, "rules", "本地模型配置不可用，使用关键词识别。"
    if not _model_lock.acquire(blocking=False):
        return fallback, "rules", "本地模型忙，使用关键词识别。"
    try:
        with httpx.Client(timeout=httpx.Timeout(25, connect=2), trust_env=False) as client:
            result = client.post("http://127.0.0.1:11434/api/generate", json={
                "model": model, "stream": False, "format": Classification.model_json_schema(),
                "options": {"temperature": 0, "num_predict": 32, "num_ctx": 2048, "num_gpu": 0},
                "prompt": (
                    "你是中药材行情问题分类器。只返回JSON，intent取以下一个英文值。"
                    "down：跌幅排行，up：涨幅排行，trend：指定药材的价格走势或多种药材的比较，"
                    "market：同一种药材在哪个市场更便宜、更贵或跨市场比价，"
                    "anomaly：异常波动，help：其他。药名用【药材】表示。问题：" + masked
                ),
            })
            result.raise_for_status()
            body = result.json()
        if not isinstance(body, dict) or body.get("done") is not True or body.get("done_reason") == "length":
            raise ValueError
        intent = Classification.model_validate_json(body["response"]).intent
        if fallback and intent != fallback:
            return fallback, "rules", "模型分类与关键词不一致，按明确关键词查询。"
        return intent, "local", model
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return fallback, "rules", "本地模型暂不可用或回复无效，使用关键词识别。"
    finally:
        _model_lock.release()


def _keywords(q, herbs, markets):
    if re.search("异动|异常|预警|剧烈|波动(比较|较|很|最)?大|大幅波动", q):
        return "anomaly"
    if not herbs and re.search("涨|升|走高|上扬", q) and re.search("跌|降|回落|走低|跳水", q):
        raise Clarify("请分别查询涨幅和跌幅，例如“近一个月哪些药材涨幅最大？”")
    if not herbs and re.search("跌|降|回落|走低|跳水", q):
        return "down"
    if not herbs and re.search("涨|升|走高|上扬", q):
        return "up"
    if len(markets) > 1 or re.search(
        "比价|价差|最便宜|最贵|最低价?|最高价?|哪里便宜|哪儿便宜|各地|各市场|[几四4]个?市场|哪个市场|市场对比", q
    ):
        return "market"
    if herbs and re.search("走势|趋势|行情|价格|报价|多少钱|涨|跌|对比|比较|变化|表现|走向|怎么样|如何", q):
        return "trend"
    return None


def parse(question, catalog):
    q = re.sub(r"\s+", "", question)
    if re.search("预测|明天|明日|未来|下周|下个?月|建议|买入|卖出|原因|为什么|功效|用法|治疗", q):
        raise Clarify("这里查询已发生的行情。预测请查看价格预测页。" + _GUIDE)
    if re.search(r"上个?月|本月|今年|本周|上周|去年|今[天日]|昨天|昨日|半年|半个?月|\d{4}[-/.年]|月初|月底", q):
        raise Clarify("目前支持按最新报价日向前查询，请改用近 7 天、近 30 天或近 3 个月。")
    if re.search(r"平均|均价|同比|环比|中位数|波动率|成交量|相关性|多少钱一斤", q):
        raise Clarify("暂不支持这项统计。" + _GUIDE)
    if re.search(r"(?<![近去前\d])\d{1,2}月", q):
        raise Clarify("请用相对时间查询，例如近 3 个月。")
    periods = _PERIOD.findall(q)
    if len(periods) > 1:
        raise Clarify("请一次查询一个时间范围。")
    days = _number(periods[0][0]) * _UNITS[periods[0][1]] if periods else 30
    if not 1 <= days <= 365:
        raise Clarify("查询范围为 1 至 365 天。")
    top = re.search(rf"(?:前|top)({_NUMBER})", _PERIOD.sub("", q), re.I)
    limit = _number(top[1]) if top else None
    if limit == 0:
        raise Clarify("请指定正数名次。")

    names = {r["herb"] for r in catalog}
    herbs = sorted((h for h in names if h in q), key=q.index)
    markets = sorted({r["market"] for r in catalog if r["market"].removesuffix("药市") in q})
    masked = q
    for herb in herbs:
        masked = masked.replace(herb, "【药材】")
    for market in markets:
        masked = masked.replace(market.removesuffix("药市"), "【市场】")
    details = {r[k] for r in catalog for k in ("origin", "specification") if len(r[k]) >= 2}
    if any(term in masked for term in details):
        raise Clarify("问答按默认品规分析。指定产地或规格时，请在历史价格页筛选。")
    if herbs and re.search("【药材】(?:和|与|跟|、|及|对比)[一-龥]{2}|[一-龥]{2}(?:和|与|跟|、)【药材】", masked):
        raise Clarify("有药名未能匹配，请核对药名是否在公开目录中。")
    fallback = _keywords(q, herbs, markets)
    intent, mode, notice = _classify(masked, fallback)
    if not intent or intent == "help":
        raise Clarify(_GUIDE)
    if intent in ("up", "down"):
        if herbs or markets or not re.search("什么|哪[几种味个些]|药材|排名|排行|榜|前|top|谁", q, re.I):
            raise Clarify("涨跌排名按全部药材的主品规计算。请问“最近一个月哪些药材跌幅最大？”")
    if intent == "market":
        if len(herbs) != 1 or len(markets) == 1 or periods:
            raise Clarify("市场比价使用最新同日报价，请指定一种药材和至少两个市场，或直接问“麦冬哪里最便宜？”")
    if intent == "trend" and (not herbs or len(herbs) > 4 or len(markets) > 1):
        raise Clarify("请从公开目录中选择 1 至 4 味药材进行走势比较。")
    if intent == "anomaly" and not herbs:
        scope = _PERIOD.sub("", masked).replace("【市场】", "")
        scope = re.sub("请问|查看|看看|查一下|帮我查|近[期来]|最近|近|过去|市场|药市", "", scope)
        if not re.search("哪[几味种些]|药材|全部|品种", scope) and not re.match(
            "^(有没有|是否有|有)?(异动|异常|预警|波动)", scope
        ):
            raise Clarify("请核对药名，或问“哪些药材近期有异动？”")
    return Query(intent, herbs, markets, days, limit, bool(re.search("最高|最贵|更贵", q)), mode, notice)
