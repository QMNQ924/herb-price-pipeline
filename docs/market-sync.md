# 每日行情与周预测同步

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
