# Price Mining Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development. Execute continuously within the already authorized next step.

**Goal:** 完成固定品规月度聚类与同期关联规则的真实运行、审计及平台展示。

**Architecture:** 离线核心与冻结runner分离，API仅加载已验证分析包，Vue只读展示。分析不改变既有预测或异动检测。

**Tech Stack:** pandas、NumPy、scikit-learn、mlxtend、FastAPI、Vue3、pytest、Vitest、Playwright。

## Task 1 核心挖掘

- [ ] 新建src/herb_price_pipeline/analysis/price_mining.py、tests/test_price_mining.py，先红后绿验证缺月、未来扰动、FP-Growth计数、KMeans确定性与空态。
- [ ] 实现analyze_monthly(monthly,selected)，遵守spec中的完整结构与固定阈值，输出可审计returns/features/itemsets/rules/correlations表、模型参数和JSON原生bundle。
- [ ] 命令：设置PYTHONPATH含项目root、.venv/Lib/site-packages、D:/毕设/_check/monthly-models-deps、src，运行 `.venv/Scripts/python.exe -B -X utf8 -m pytest tests/test_price_mining.py -p no:cacheprovider`，预期全部通过。

## Task 2 冻结运行与复现

- [ ] 新建scripts/run_price_mining.py、tests/test_price_mining_runner.py，验证覆盖拒绝、损坏输入/源码拒绝、失败清单保留。
- [ ] 只读备份data/live/market.sqlite3并冻结主序列映射，复用aggregate_monthly，调用核心后保存17位CSV、包、scaler/中心、锁定依赖及完整源码。
- [ ] 运行 `scripts/run_price_mining.py --database data/live/market.sqlite3 --as-of 2026-11-12 --output data/mining/20261112-final`，再从冻结code和source.sqlite3以--verify-manifest复跑到20261112-reproduction。
- [ ] 独立检查SQL月均/完整月、日历收益、全部规则计数和中心最近距离，并保存verification.json。通过后复制正式analysis.json到data/mining/current.json。

## Task 3 API与前端

- [ ] 新建api/mining.py、tests/api/test_mining.py，注册路由并在serve_live_api.py设置本地默认包。先测试未设置、损坏/非有限数值、非公开/身份不一致，然后实现结构校验与只读返回。
- [ ] 新建web/src/views/MiningView.vue、web/tests/mining.spec.ts，新增类型、路由、导航及夹具；显示状态、覆盖、聚类与同期规则、后续对照，测试筛选和重试。
- [ ] 执行API测试、Vitest、类型检查和构建；真实API与构建预览检查桌面/手机、导航及无横向溢出，保存截图。

## Task 4 交付

- [ ] 规范及质量审查、处理发现的问题，更新docs/data/2026-11-12-price-mining.md与本计划。
- [ ] 记录实际样本、分组、规则数、后续稳定性及可用入口，清楚列出未完成人工准确率和影响因素分析。本轮不部署公网、不提交已有混合工作区变更。
