# 每日行情与周预测同步

## 康美中药网与药通网

北京时间 18 点的本地任务在天地网和观察流程结束后启动两站采集。Windows 计划任务 `HerbPrice-SourceQuotes-Daily` 每日 19:30 独立执行下面的命令，使用本机用户的 S4U 后台登录。任务检查同日、同服务器、两站完成数和快照摘要。已有成功发布回执时跳过两站采集，继续更新跨站对照。电脑需开机或能被计划任务唤醒，网络和已核验的 SSH 登录需可用。错过时补跑，失败后每隔 20 分钟重试，最多两次。可用 `Get-ScheduledTaskInfo -TaskName HerbPrice-SourceQuotes-Daily` 核对最近结果和下次执行时间。

康美有 644 条日价和 118 条月价，药通有 150 条日价。程序按 2026 年 10 月扩量清单、川贝母清单、原始公开请求和主库身份逐条核对。两站各自串行限速，完整抓取通常需要 40 分钟以上。同一来源的新增日价、月价须与上次末期连续，最新报价至少覆盖昨日所属日或月。来源按站单独提交，收到访问限制或数据校验异常后停止该批次。

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 scripts/update_source_quotes.py --scheduled --host $target
```

同日重跑会核对已保存的响应并复用。检查 `data/daily_sources/latest.json` 的日期、错误、完成数、来源报价日期和远端摘要。访问受限时停止该站采集。新批次不完整时保留此站上次完整数据，另一站独立处理。仅发布失败时可运行 `scripts/sync_source_quotes.py --host $target --apply`，去掉 `--apply` 可预演。该命令从已入库数据重建公开文件，不执行采集。

两站日价进入本地主库的 `price_observation`，不进入天地网日更或预测目录。康美原报月价单独入库，当前月标为暂报，不推断市场。统一查询视图为 `market_quotes_all`。公网只读文件位于 `/opt/herb-price-pipeline/source-quotes/public.sqlite3`，仅有公开目录和价格，不携带原始请求、账户和业务库。历史价格和数据明细可通过 `?source=kmzyw` 或 `?source=yt1998` 打开。天地网仍使用原 MySQL 和周预测流程。

18 点以前的计划补跑和指定 `--backfill` 的补采使用 `data/daily_sources/backfill/` 下的独立回执与入库编号。当日晚间仍会重新采集。服务器逐站校验版本和历史覆盖，拒绝删除已发布记录、回退来源批次或把已结算月改回暂报。发布后从 Nginx 分别抽查康美日价、康美原报月价和药通日价，回执见 `data/daily_sources/server_apply.json` 的 `remote.api`。

## 跨站报价对照

网页路径为 `/source-reports/comparison.html`。本地文件 `data/daily_sources/comparison.html` 可直接打开，`comparison.json` 记录生成时间、样本数及线上摘要。仅重新生成时运行 `scripts/source_comparison.py`，提供 `--host $target` 同步该页，提供 `--fetch-origin` 更新惠农样本。计划任务自动执行两项。服务器保存到 `/opt/herb-price-pipeline/source-reports/`，发布时核对 Nginx 返回的页面摘要。旧镜像使用容器内静态副本，采用新版 Compose 后从主机只读挂载。

- 市场日价取最近 90 个自然日，按同日、同药材、同市场、同产地、同规格对照。仅统一亳州、安国、玉林的“市场”和“药市”后缀。保留各站原报单位，走势图按共同起始日计算各站自身的相对变化。
- 惠农网展示 8 个品种公开产地页的首屏列表，保留地区、实际日期和元/斤。请求至少间隔 15 秒，异常时保留上次完整样本并记录 `origin/日期/failed.json`。每日回执与原始页保存在 `data/daily_sources/origin/`，首次试采原始页在 `origin-probe/`。
- 定西周报为 2026 年 12 月 7—25 日三个监测周的固定样本。原文地址和 17 个原药材规格的监测值见 `config/external/dingxi_weekly_sample.json`。

## 天地网与周预测

在采集电脑的项目根目录运行。现有的 Codex 每日任务在北京时间 18 点启动采集，再调用同步脚本。电脑、Codex 和网络需要可用，SSH 目标必须已核验主机指纹并支持非交互登录。脚本沿用生产机的 Compose 配置、数据库及只读预测挂载，不启动常驻采集进程。

## 操作

将 `$target` 设为已配置的 SSH 目标。日更入口当日已完成时复用已有结果。

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 scripts/run_daily_update.py
& .\.venv\Scripts\python.exe -B -X utf8 scripts/sync_market.py --host $target --with-forecast
& .\.venv\Scripts\python.exe -B -X utf8 scripts/sync_market.py --host $target --apply --with-forecast
```

第二条命令预演，第三条正式发布。只同步行情时省略 `--with-forecast`。如果生产库缺少候选预测所需的周末行情，先单独预演并发布行情，再核验周预测。预演读取当前生产库，无法看到尚未写入的周末价格。

- 只接受北京时间当天已完整入库的采集批次。补采各次成功的品规合并校验。来源报价日期可以早于采集日。
- 传输清单包含本批品规配置、行情 CSV、质量报告、对应原始报价证据和接收脚本。预测可选，只附已核对本批回执的发布文件。模型权重、训练集、账户和人工复核记录留在本机。
- 生产机校验来源、品规身份、单位、证据哈希、报价覆盖与修订时间。行情在同一事务中写入，修订保留旧价。已成功的批次重跑只核对行情。
- 周预测在行情事务提交后单独核验。检查冻结模型版本、全量品规、周末收盘价和发布周次。同周不得替换已发布结果。通过后归档旧版和新版，再原子切换。保留天气缺失标记。

## 复核与异常处理

核对进程退出码及 `data/daily_market/` 下的 `pipeline_latest.json`、`server_preview.json` 或 `server_apply.json`。检查批次、完成时间、各日期品规数及预测截止日和目标日，避免把上次回执当成本次结果。抽查公网 `/api/v1/prices/summary?series_id=1` 和 `/api/v1/predictions/1`。首次写入的批次回执保存在 `server_<末次批次号>.json`。

预测核验失败时行情可能已提交。连接中断时先复核线上状态，可在当天重试同一批次。校验失败应先查明实际差异，禁止强制覆盖、伪造日期或补造数据。生产机在 `/opt/herb-price-pipeline/market-sync/` 下按批次和摘要保留正式同步包，已发布预测保存在 `issued/`。同步包可能在数据库写入前就已归档，成功状态以数据库、发布文件及回执为准。
