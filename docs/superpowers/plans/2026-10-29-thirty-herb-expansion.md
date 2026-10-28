# 三十种药材采集实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Preserve all existing ignored evidence.

**Goal:** 将已验证并接入页面的药材从十七种扩展到至少三十种。

**Architecture:** 复用现有公开 ZYCTD 客户端、strict 包装、单系列 probe 和正式导入器。按身份发现与配置、正式采集、公开接入与真实验证三个顺序任务执行；每个任务先规格复核再质量复核。

**Tech Stack:** Python/httpx/pytest、SQLite/SQLAlchemy/FastAPI、Vue/Vitest/Playwright。

### Task 1: 身份、探测与配置

- [x] 重新获取官方目录，将十三种候选名精确匹配到目录 tcmId；为每味读取详情和四市场规格，串行并保存时间与原文哈希。
- [x] 修改 `tests/test_herb_configs.py` 加入十三味和 `docs/data/2026-10-29-thirty-herb-coverage.json`，运行测试见证缺配置/覆盖清单的失败。
- [x] 复用 `.superpowers/next-five/run_probe.py` 的结构，在 `.superpowers/thirty-herb/` 建立一次性 helpers；每个启用系列单独 2026 probe，验证身份、请求、正值、日期唯一、raw/quality SHA-256 和串行间隔。
- [x] 用 apply_patch 写入 `config/herbs/{baizhi,niuxi,shanyao,shanzhuyu,zexie,mudanpi,xuanshen,tianma,sharen,suanzaoren,gouqizi,honghua,duzhong}.json` 及覆盖清单。运行 `python -m pytest tests/test_herb_configs.py tests/test_config.py -q`，审计旧配置不变、全局 series_id 唯一；提交已验证配置。

### Task 2: 正式采集与台账

- [x] 按十三味配置逐味执行 `.superpowers/collect_strict.py collect --config config/herbs/<code>.json --start-year 2020 --end-year 2026`，相邻至少三秒；保留完整日志，任一限制立即停全批。
- [x] 审计每个 run 的请求/响应身份、原始哈希、CSV 重解析、正值唯一日期及质量统计；计算缺日、实际范围、变价和同价平台，保存 `.superpowers/thirty-herb/formal-audit.json`。
- [x] 用 apply_patch 添加 `tests/test_thirty_herb_runs.py`，验证十三个唯一正式 run 与 probe 分离、配置匹配、有效时间、哈希与正记录数；先见证台账缺失失败，再添加 `docs/data/2026-10-29-thirty-herb-runs.json`，运行该测试和配置测试，提交。

### Task 3: 公开目录与本地集成

- [x] 按现有模式先扩充 `tests/test_display_config.py`、`web/tests/dashboard.spec.ts` 和 `web/e2e/market.spec.ts` 的真实三十味预期并运行失败，再以 apply_patch 追加 `config/display.json` 第 18—30 项。主系列按安国、亳州、荷花池、玉林和 series_id 排序选取，原十七项逐字段不变。
- [x] 运行完整 pytest（独立 C 盘 basetemp）、Vitest、三份类型检查、Vite 构建和四个 E2E；用明确工作 npm CLI 审计依赖，保存日志与退出码。
- [x] 改编 `.superpowers/next-five/verify_seventeen_herb_local.py` 到本轮独立 helper，用新 SQLite 正式导入全部历史批次；重复本轮导入两次，核对零新增/修订和公开代码稳定。保存实际总数、每药 API 结果及运行时路径。
- [x] 改编真实 Chrome 脚本，逐一验证新增药材五路由与两个宽度、CSV 字节和同规格比较。记录业务断言、资源告警、退出码，停止自有临时服务，保留数据库和截图。
- [x] 添加 `docs/data/2026-10-29-thirty-herb-local-verification.json`，更新 README 与 `docs/testing-web-mvp.md` 的本轮操作和边界。完成规格复核再质量复核；git diff --check 与状态核验，提交并交付实际结果。


## 执行与复核结果

2026-10-29 完成本轮十三味采集及本地三十味接入。Task1、Task2、Task3 均经过先独立规格、后独立质量复核，最后全范围质量复核为 Ready。正式新增 51 个系列、122,932 条报价；全新 SQLite 实际合计 30 药、132 系列、315,637 条报价、0 修订，新批两轮重导均为零新增零修订。主代理另以只读连接核对数量和 SQLite quick_check=ok。

已测试功能源码为 `0db4a4350888af951f8b33b5724816dddf608004`，其后仅文档和验收记录变更；原十七项展示配置逐字段相同。完整自动化为 Python 360、Vitest 114、E2E 4、三项类型检查、构建及两次依赖审计通过。真实浏览器完成新增十三味的 130 组业务检查与 26 份 CSV 校验；严格脚本因唯一 favicon 404 保持 failed/退出码 1，原始失败和首轮时序失败均保留。

牛膝两市短历史、不同变价次数、山茱萸缺日、牡丹皮缺市场、进口规格与同口径比较空态均据实记录，详见本轮覆盖、正式台账与验收 JSON。API/Vite 自有服务已停止，以 netstat 无监听和五秒 socket 两端 10061 为证；不可用的 Get-NetTCPConnection 检查与首次超时不作关闭证据。原始响应、SQLite、日志、截图及当前 feature 工作树保留，未合并、推送或部署。
