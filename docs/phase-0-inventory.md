# 阶段 0 · 行情管线与 Web 版本盘点

核查于 2026-12-25 上午（UTC+8）。主线基准为 [2dcc048](https://github.com/QMNQ924/herb-price-pipeline/commit/2dcc04874155fdc89e62ea777078d180a7ec097b)，本次仅新增本文。文中的“本地”指实测运行库，“生产”仅写能由部署记录证明的事实。

**结论**　主线已有从周模型导出到 `/prediction` 的读取链路。本机 30 个主品规均能返回一个未过期的周预测点。生产发布沿用独立挂载的预测包，部署成功只能证明当时接口可访问。优先核对线上数据、补齐天气并打通可回滚的数据发布，再考虑合并扩展页面。

## 1. 三处版本与未合并工作

| 位置 / 分支 | 核验版本 | 相对 main 的状态与建议 |
| --- | --- | --- |
| 本机 main 工作树、origin/main、GitHub main | `2dcc04874155fdc89e62ea777078d180a7ec097b` | 三处一致。盘点前 GitHub 无开放 Issue 或 PR。 |
| 生产最后一次成功部署 | 同上，12 月 24 日 16:13 | [Deploy #51542864603](https://github.com/QMNQ924/herb-price-pipeline/actions/runs/51542864603) 构建、传输、加载和重启成功。当前运行容器是否仍为这版待确认。 |
| [codex/local-ai-integration](https://github.com/QMNQ924/herb-price-pipeline/compare/main...7b9576c) | `7b9576c`，已推送 | 领先 5 个提交，含合并提交，差异 81 个文件。含分析挖掘、工作台、本地简报、单序列解读与行情问答。按能力分批评审，不能据此认定功能已上线。 |
| [feature/three-herb-expansion](https://github.com/QMNQ924/herb-price-pipeline/compare/main...4ceded7) | `4ceded7`，已推送 | 分叉后主线独有 48 个提交，该分支独有 26 个。含 30 味扩品、川贝母采集证据和旧页面，优先提取配置与测试，避免覆盖新版首页。 |
| codex/issue-1-home、codex/training-baselines、master | `4dbab2d`、`97722ce`、`fff97b4` | 都是 main 的祖先，分别落后 5、6、7 个提交，无独有提交。建议归档旧引用。 |

上传截止点为 `7b9576c`。其后集成工作区出现异动评估相关并行编辑，未纳入快照、测试结论或本 PR。运行库、采集证据、训练权重、测试目录均留在本机。

[工作流](../.github/workflows/deploy.yml) 与 [生产覆盖配置](../deploy/compose.production.yaml) 对应的最近发布镜像为

- `herb-price-api:2dcc04874155fdc89e62ea777078d180a7ec097b`
- `herb-price-web:2dcc04874155fdc89e62ea777078d180a7ec097b`

生产仅重启 API 和 Nginx，复用健康的 MySQL。容器只读挂载服务器 `20261108-candidate/data/forecasts` 目录。目录名不能证明文件日期。工作流检查文件非空、健康页、摘要、首页及序列 1 的预测请求成功，未断言 `enabled`、目标日或目录覆盖。未直接读取生产容器和库。复核时比较两个容器的镜像引用、镜像 ID、发布 SHA，再比对预测包摘要及接口结果。仅留脱敏汇总。

## 2. 两条数据流

### 采集、特征与训练

| 入口 | 输入、处理与落盘 |
| --- | --- |
| `herb-price collect` | `config/series.json` 和 `config/herbs/` 提供主线初始六味配置。按批次保存 `data/raw/` 原始响应、`data/processed/<run_id>/prices.csv` 与 `data/reports/<run_id>/quality.json`。 |
| `herb-db import-run`、`configure-display` | 迁移后校验配置、CSV 和质量报告，写入序列与报价，配置公开主品规。主线仓库的初始配置不足以单独重建现有 30 味目录。 |
| [日更入口](../scripts/run_daily_update.py) | 从既有 SQLite 运行库取得可采序列，调用 `daily_market.py`，按库加锁，保存原始证据、增量导入、保留修订。状态在 `data/daily_market/`，全批成功后尝试刷新预测。集成分支还刷新挖掘和月度研究包。 |
| `herb-price external-weather collect`、`features build-weekly` | 天气在 `data/external/{raw,processed,reports}/`，按地区和可用日期与行情对齐。周特征批次 `data/features/<run_id>/` 含 `weekly_features.csv`、`manifest.json`、`quality.json`。训练与推理用途分开。 |
| `herb-price train`、`scripts/run_weekly_lstm.py` | 基线、树模型与周 LSTM 分别训练。周 LSTM 在 `data/models/<run_id>/` 保存权重、清单、指标和回测 `predictions.csv`。月度 baseline、comparison、LSTM 实验分别在 `data/monthly_*/`，未直接发布到周预测页。 |

### Web 的真实输入与占位

生产链路为 Nginx → FastAPI → MySQL 和只读预测包。本地 [serve_live_api.py](../scripts/serve_live_api.py) 注入只读 SQLite，默认读 `data/forecasts/current.json`。以下接口省略 `/api/v1`，以 [主线路由](../web/src/router.ts) 和各 View 请求为准。

| 页面 | 消费与边界 |
| --- | --- |
| `/` | `/dashboard` 聚合真实报价、趋势、排行、市场比较和预测。资讯来自静态 `market-news.ts`。趋势组件可手动切换带水印的模拟曲线，仅用于显示。 |
| `/prices` | 药材、筛选项、`/prices/summary`、`/prices/trend` 读取同一品规观测，月均由有效报价计算。 |
| `/comparison` | `/prices/market-comparison` 和趋势按同产地同规格及共同报价日比较。无共同日期显示空态。 |
| `/data` | `/prices` 分页真实明细，`/exports/prices.csv` 导出公开列。 |
| `/anomalies` | `/anomalies` 对相邻自然日报价做历史统计检测。命中需要复核，未提供人工确认的异常真值。 |
| `/prediction` | `/herbs` 选出 `primary_series_id`，再请求 `/predictions/{series_id}`。展示周预测、基线、验证误差及过期提示。无结果显示准备中，缺区间不画区间带。 |

仅集成分支 [7b9576c 的路由](https://github.com/QMNQ924/herb-price-pipeline/blob/7b9576c/web/src/router.ts) 另有以下入口，是否向生产开放待评审。

| 页面 | 消费与边界 |
| --- | --- |
| `/mining` | `/mining` 读取 `data/mining/current.json`，展示历史聚类及关联规则，不能解释因果。 |
| `/research` | `/research` 组合行情广度和 `data/insights/current.json` 月度结果，缺包时月度列表可为空。 |
| `/workspace` | `/workspace` 系列接口使用独立 `operations.sqlite3` 管理用户、反馈及发布。演示账户与正式数据隔离。 |
| `/assistant` | `/assistant` 查询公开行情，模型辅助分类，可回退到关键词。定量结果由服务端计算。工作台、研究和问答依赖本地启动器安装路由，不能假定生产 MySQL 入口具备这些接口。 |

## 3. 重复实现与文档处置建议

下表均是后续建议，本阶段不改文件、不删历史。

| 对象 | 处置 | 理由 |
| --- | --- | --- |
| `update_daily_market.py` 与 `run_daily_update.py` | 保留底层采集工具，合并日常操作说明 | 共用 `daily_market`，后者还处理锁、预测和回执，日常只调后者。 |
| 六味种子、扩品配置、运行库目录 | 合并核验过的身份及导入清单 | 用稳定序列编码和品规逐条对照，不能按数字 ID 或药名覆盖。川贝母研究数据单列。 |
| `export_weekly_forecast.py` 与 `refresh_daily_forecast.py` | 保留手动导出和自动发布两个入口 | 共用预测构建，前者生成新文件，后者维护冻结版本与发布历史。回测 CSV 不作线上包。 |
| 预测包与数据库 `published` 查询 | 保留包优先，确认旧用户后再评估删除数据库兼容路径 | 未配置包时才查数据库，配置损坏不能静默换源。 |
| 主线与集成版 API、路由、首页 | 按模块合并，删除合并后重复的菜单和旧页面副本 | 两版本共享路径，整分支覆盖可能引入无后端的页面及本地写操作。 |
| README、`docs/deployment-web-mvp.md`、`docs/api-web-mvp.md` | 合并更新 | 分开说明初始六味和本地 30 味、五页旧清单和主线六页、生产镜像和预测包字段。删除 README 旧 18:30 调度说明。 |
| `docs/testing-web-mvp.md`、11 月 6 日预测接入和 11 月 7 日日更记录 | 归档为有日期的验收快照 | 旧测试数、136 条导出、旧目标日和固定文件名均不代表当前状态。保留来源与复现实验。 |
| `docs/superpowers/`、带日期的重训脚本和研究记录 | 归档计划，保留可复现实验 | 设计、历史候选和当前生产能力分别标记，避免把计划当交付。 |

## 4. 预测断点与阶段 1 验收清单

[导出器](../src/herb_price_pipeline/training/forecast_export.py) 用 12 周窗口生成下一周一个点。[冻结推理](../src/herb_price_pipeline/training/daily_forecast.py) 保留 `issued/` 并原子切换 `current.json`。[预测 API](../src/herb_price_pipeline/api/predictions.py) 优先读取 `HERB_PREDICTION_BUNDLE`，按序列代码、来源、药材、市场、产地、规格和单位状态匹配公开序列。首页与[预测页](../web/src/views/PredictionView.vue) 共享该结果。

本机实测模型为 `lstm_price_weather`，版本 `20261104T080245193771Z`。12 月 23 日生成的预测包共 132 条，特征截至 12 月 20 日，目标 12 月 27 日。12 月 24 日重算结果为 `unchanged`。验证集 6,645 个样本，MAE 1.6855 元，最近值基线 1.6384 元，整体误差高于基线。该指标不能代表单味药材未来精度。

- [ ] **核对生产基线**。读取线上公开目录、最新报价分布、包摘要和模型版本，逐个检查主序列身份。输出本地与生产差异及排除原因，禁止直接复制 SQLite ID。
- [ ] **补齐天气**。本机复用训练天气批次 `20261104T073359172896Z`，30 个地区的 CSV 均止于 11 月 1 日。132 条预测的 `weather_complete` 全为 false。当前导出器将缺失位置标准化后置零并附缺失标记。接入按可用时点校验的新天气批次，用独立候选包对比覆盖率和基线，保留原签发记录。
- [ ] **建立可回滚的生产同步**。当前日更写本地库，部署工作流未导入新行情或上传新预测。验证采集完整、身份一致、包可解析和目标日期后，再分批同步 MySQL 与挂载目录。失败保留旧包，验证重复运行与回滚。
- [ ] **验收页面和告警**。逐条核对生产 `enabled`、`is_stale`、特征周、目标周、天气标记及首页一致性。覆盖缺包 503、无匹配 preparing、过期、缺区间和正常结果。区分采集失败与整周未变化。月度模型上线另行评审。

## 5. 新鲜度与恢复

本机只读查询 `data/live/market.sqlite3` 得到 30 味、4 个市场、132 条序列、323,624 条报价。按 `series_id` 分组取最大 `quote_date`，132 条均为 **2026-12-24**。日更回执 `data/daily_market/pipeline_latest.json` 记录批次 `20261224T100131140503Z`，18:01 启动、18:14 结束，132/132 完成，新增 132，修订 0，退出码 0。

- 本地桌面自动任务已启用，每日 18:00（UTC+8），也可手动运行。核查时尚未到 12 月 25 日调度点，最近应执行批次无逾期。上次批次的触发方式未由回执单独证明。
- 同一运行库的状态目录在 11 月 11 日后下一次导入为 12 月 23 日，中间 **41 天**没有该目录的日批次记录。历史重采能补回报价，不能补出当时的观察和签发记录。生产最新报价和停更时长均待确认。
- 恢复前检查机器和桌面任务在线、来源可用、工作库存在、磁盘与锁状态、原始证据、模型及运行依赖齐全。用 `.venv\Scripts\python.exe -B -X utf8 scripts/run_daily_update.py` 常规重试，复查退出码、完成数、最大报价日和预测回执。禁止强制覆盖历史。本次未触发采集或重新训练。

## 6. 可复验测试

两份独立检出均使用本机相同依赖。结果为 2026-12-25 实跑，未计入测试中途变化的其他工作目录。

| 固定版本 | pytest | Vitest | Playwright Chromium |
| --- | ---: | ---: | ---: |
| main · `2dcc048` | 1,068 通过，3 跳过，0 失败 | 148/148（16 文件） | 10/10 |
| 集成 · `7b9576c` | 1,203 通过，3 跳过，0 失败 | 181/181（21 文件） | 10/10 |

- 后端用 `python -B -X utf8 -m pytest -o addopts= -q -rsf --tb=short --disable-warnings --basetemp <新临时目录>`。将当前检出的 `src` 和现有 PyTorch 运行库加入 `PYTHONPATH`。Windows 临时目录须同盘、父目录存在且在 `.worktrees` 外。初跑曾因跨盘、缺 torch 和工作树数据库保护失败，纠正环境后全量复跑。两份快照各跳过 3 项未分发的多源采样证据测试，均有 63,165 条警告待分类。
- 前端在各自 `web/` 执行 `npm.cmd run test -- --run` 和 `npm.cmd run test:e2e`。Playwright 拦截 API，验证页面交互和空态。另用主线 FastAPI TestClient 连接只读本地真实库与当前包，30/30 个主序列均 HTTP 200、启用、单点且未过期，抽查首页返回 ready。未实测线上 MySQL 或生产浏览器。
- **待 Tanaka 确认**　建议阶段 1 先做生产数据与预测同步，保留当前周预测契约。确定生产应公开的品规范围、天气缺失时的发布规则和同步运行位置后，再评审扩展页面。合并需 Muse 评审与 Tanaka 确认，推入 main 会触发部署。
