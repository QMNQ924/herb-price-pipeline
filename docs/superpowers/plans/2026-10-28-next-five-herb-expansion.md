# Next Five-Herb Expansion Implementation Plan

> **For agentic workers:** Use subagent-driven-development with specification and quality review after each task.

**Goal:** 新增五味真实价格数据并完成十七味本地公开链路。

**Architecture:** 延续 `02e7dc0` 十二味基线，复用公开客户端、strict 运行包装、解析器、导入器与动态页面，所有新数据按独立 run_id 保存。

**Tech Stack:** Python、httpx、pytest、SQLAlchemy、SQLite、FastAPI、Vue、Vitest、Playwright。

## Task 1: 五药配置、来源发现与单系列探测

Files: 新建 `config/herbs/{banlangen,lianqiao,huangqin,jiegeng,cangzhu}.json`、`docs/data/2026-10-28-next-five-herb-coverage.json`；修改 `tests/test_herb_configs.py`。

- [ ] TDD 扩展精确十六份 herbs 配置及新五药分组合同，保留旧三组校验和全局 series_id 唯一性，运行缺文件红灯。
- [ ] 复用上一批保留的官方索引、公开 legacy JS 协议；按当前正规 getPriceDetailById/getSpecByAreaId 获取候选参数，必要公开请求头 Referer 保持正常页面协议。
- [ ] 每个候选串行执行 `python .superpowers/collect_strict.py collect --config <temporary-config> --data-root data/probes/next-five/<code> --start-year 2026 --end-year 2026`，每份报告必须为一请求、一成功、零失败、零跳过且记录非空。
- [ ] 创建实际配置与 coverage，包含四市决定、完整身份、独立 run_id、raw/quality 哈希、来源发现证据及带时区 checked_at。检查所有哈希与时间，无凭据或占位符。
- [ ] 运行 `python -m pytest tests/test_herb_configs.py tests/test_config.py`，仅提交七个指定文件，消息 `feat: verify five additional herb configs`。

## Task 2: 五个独立历史正式批次

Files: 新建 `docs/data/2026-10-28-next-five-herb-runs.json`、`tests/test_next_five_herb_runs.py`。

- [ ] 先写缺台账红灯：精确五药、正确配置路径、period 2020—2026、正系列及记录数、合法独立非 probe run_id、带时区审核时间、CSV/quality SHA-256。
- [ ] 依序运行 `python .superpowers/collect_strict.py collect --config config/herbs/<code>.json --start-year 2020 --end-year 2026`，批次间至少三秒，保留每条请求日志和退出状态。
- [ ] 每批 requested 等于 successful、失败跳过为零；核对报告与 CSV 行数、系列/日期唯一性、原始身份、raw 哈希、CSV 日期价格与响应重解析结果。
- [ ] 汇总实际首末日、缺日、变价次数、最长连续同价区间；用真实报告创建台账，不插值或修改旧数据。
- [ ] 运行 `python -m pytest tests/test_next_five_herb_runs.py tests/test_herb_configs.py`，检查范围与敏感值，仅提交两文件，消息 `docs: accept five additional herb runs`。

## Task 3: 十七味目录、完整本地验证及文档

Files: 修改 `config/display.json`、`tests/test_display_config.py`、`web/tests/dashboard.spec.ts`、`web/e2e/market.spec.ts`、`README.md`、`docs/testing-web-mvp.md`；新建 `docs/data/2026-10-28-next-five-herb-local-verification.json`。

- [ ] 展示合同先因十二不等于十七而失败，再追加五药顺序 13—17，代表系列由 load_series 和既有市场优先级推导；原十二项逐字段保留。
- [ ] 两套前端 fixture 追加 id 13—17，新五药卡片顺序和新药切换检查，保留已有麦冬、黄芪及导出流程。生产 Vue 无需改动。
- [ ] 聚焦后端、首页、E2E 通过后提交目录；运行全量后端、Vitest、三项类型检查、Vite 构建、全部与生产两次依赖审计，保留日志及实际源码 SHA。
- [ ] 新建独立 SQLite，正式导入旧六味、前两批三味及本批五味；按各输入根目录校验原始文件。核对真实总量，重复导入本批两轮为零新增零修订、公开代码稳定。
- [ ] 正式 TestClient 查询十七味目录以及新五药 filters、2026 trend、dashboard、元显示和 preparing 空预测。
- [ ] 新 SQLite/API/Vite 接真实 Chrome，无 mock，五路由乘五药乘两个视口共五十组；按真实规格比较市场；每药桌面、手机实际下载一次 CSV，核对 BOM、七公开列、药名、元和实际行数。保存截图和原始报告，准确记录 favicon 告警及退出码，停止自有服务。
- [ ] 写本轮验证 JSON、README 最新十七味说明与测试文档；保留此前十二/九/六味历史证据和本地非部署边界。核对链接、事实、源码不变、凭据和 diff check，提交独立目录、验证及说明变更。

## 环境与最终交付

设置 `PYTHONPATH=src`，使用主仓库 `.venv/Scripts/python.exe`；跨盘测试使用 C 盘全新 `LOCALAPPDATA/Temp` 子目录。npm wrapper 故障时用本地 Node CLI 和安装目录内 npm CLI，不修改依赖或系统环境。出现沙箱拒绝按工具审批机制处理。

最终独立审查整体范围与证据，确认 git status 干净、测试后业务源码不变；保留当前分支与所有制品，不自动合并或部署。
