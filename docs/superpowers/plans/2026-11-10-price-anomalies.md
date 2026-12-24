# Price Anomalies Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox syntax for tracking.

**Goal:** 将可解释日行情异动检测接入现有平台，形成可运行的列表和图形查看入口。

**Architecture:** 纯检测函数负责按时间过滤与统计规则，FastAPI复用公开价格读取，Vue页面复用系列选择并展示SVG真实趋势与事件标记。

**Tech Stack:** Python标准库、FastAPI、SQLAlchemy、Vue3、TypeScript、Vitest、pytest。

- [x] 新建 `src/herb_price_pipeline/api/anomalies.py` 与 `tests/api/test_anomalies.py`，先测试突变、平价、缺日、未来扰动、参考不足、私有序列和日期范围，随后实现并注册路由。
- [x] 新建 `web/src/views/AnomaliesView.vue`、`web/tests/anomalies.spec.ts`，添加路由、导航、类型与查询，验证身份切换、错误/空态、事件选择与走势标记。
- [x] 用真实本地运行库请求接口并核对事件日期与源价格，完成前端测试、构建与浏览器验证。
- [x] 记录实际检查结果与范围，更新计划和验收说明。

2026-11-11验收：真实运行库30味/132序列、11,880报价点与98规则事件独立复算通过。API189项、前端154项、原有Playwright9项通过；新页面连接真实API与生产构建的浏览器检查通过，五个宽度无页面级横溢。修复URL同步和日期错误码，完善小屏图表可读性。详见 `docs/data/2026-11-11-price-anomalies.md`。本轮为第二步首个切片，聚类、关联与影响因素分析仍待后续开发。
