# Next Three-Herb Expansion Implementation Plan

> **For agentic workers:** Use subagent-driven-development task-by-task with specification and quality review after each task.

**Goal:** 真实采集白芍、黄连、金银花，并完成十二味公开目录、本地数据库和页面验收。

**Architecture:** 延续 `585c1e8` 九药基线，复用采集器、严格运行保护、导入器及动态网页。原六药制品在主仓库，上一批三药及本轮制品在当前工作树，按各自根目录验证原始路径。

**Tech Stack:** Python、httpx、pytest、SQLAlchemy、SQLite、FastAPI、Vue、Vitest、Playwright。

## Task 1: 公开身份、探测与配置

Files: 新建 `config/herbs/{baishao,huanglian,jinyinhua}.json`、`docs/data/2026-10-28-next-three-herb-coverage.json`；修改 `tests/test_herb_configs.py`。

- [ ] 先扩展合同并运行缺文件红灯。配置目录精确十一份；保留旧两组验证，新增本组三药覆盖与全局系列唯一性。
- [ ] 从官方公开链接发现请求参数，核验 MName/MArea/MSpec/MBID/MID。仅使用已找到的公开参数，不随机枚举。
- [ ] 用 `.superpowers/collect_strict.py collect --config <temporary-config> --data-root data/probes/next-three/<code> --start-year 2026 --end-year 2026` 串行探测每个候选系列。
- [ ] 每个 probe 一份独立单系列报告、原始响应、哈希及时间；coverage 的 checked_at 不早于全部 probe，所有正式配置身份来自成功响应。
- [ ] 运行 `python -m pytest tests/test_herb_configs.py tests/test_config.py`，扫描凭据/未决值及 `git diff --check`；仅提交配置、coverage 和测试，消息 `feat: verify next three herb price configs`。

## Task 2: 正式历史批次与台账

Files: 新建 `docs/data/2026-10-28-next-three-herb-runs.json`、`tests/test_next_three_herb_runs.py`；运行产物保留 `data/`。

- [ ] 先写真实台账合同并运行缺文件红灯：period 为 2020—2026，三药精确集合，独立且合法 run ID，配置路径、正系列/记录数、质量/CSV 哈希。
- [ ] 依序运行 `python .superpowers/collect_strict.py collect --config config/herbs/<code>.json --start-year 2020 --end-year 2026`，批次间至少三秒，保留请求日志。
- [ ] 逐批核对全部成功、无跳过、CSV 唯一键、身份、raw SHA-256、报告与 CSV 行数，并汇总真实日期、缺日、变价与平台。
- [ ] 用实际报告生成台账；运行 `python -m pytest tests/test_next_three_herb_runs.py tests/test_herb_configs.py`。仅提交台账和合同，消息 `docs: accept next three herb collection runs`。

## Task 3: 十二药目录与完整本地验收

Files: 修改 `config/display.json`、`tests/test_display_config.py`、`web/tests/dashboard.spec.ts`、`web/e2e/market.spec.ts`、`README.md`、`docs/testing-web-mvp.md`；新建 `docs/data/2026-10-28-next-three-herb-local-verification.json`。

- [ ] 合同先红灯：保留原九项，新增代码 baishao/huanglian/jinyinhua，顺序 10—12，代表系列由正式配置推导；首页 fixture 十二药、卡片顺序与新药切换。
- [ ] 追加 display 配置和测试 fixture，不改生产页面功能。运行聚焦后端、Vitest、E2E，再跑完整后端、前端类型与构建及两次依赖审计。
- [ ] 以正式导入器创建全新 SQLite；导入原六药、上一批三药、本轮三药。重复导入本轮三药，断言零新增零修订，应用十二药展示配置并验证稳定目录。
- [ ] 正式 TestClient 检查新药 filters、trend、dashboard 与 preparing 预测；真实 Chrome 连此 SQLite，检查五路由三药的桌面/375px、比较身份、真实 CSV 下载与中文/元。截图与原始日志留本地忽略目录。
- [ ] 若原有 favicon 404 仍存在，如实记录与业务断言分离；不把严格脚本非零退出写成全绿。停止自有服务，保留数据库和采集证据。
- [ ] 更新当前十二药说明，保留此前九药历史验收；记录实际命令与源码版本、数据数量和限制。检查链接、哈希与范围，提交消息 `feat: publish twelve herb local workflow`。

## 环境与最终交付

所有 Python 命令设置 `PYTHONPATH=src`，使用主仓库 `.venv/Scripts/python.exe`；跨盘测试使用 C 盘全新系统临时目录。全局 npm wrapper 故障时直接调用本地 Node 入口和安装目录内 npm CLI，不修改系统环境。发生沙箱拒绝按工具审批机制执行。

最终独立审查源码、证据及范围；`git status` 干净、diff check 通过，确认测试后源码未漂移。保留 feature 分支与全部数据，不自动合并或清理。
