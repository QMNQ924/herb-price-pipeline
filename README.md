# 中药材行情分析与预测平台

本项目包含两条相互独立但共享数据库的数据链路：

- 采集与入库：保存可追溯的中药材历史价格，并通过 Alembic 和导入命令维护 MySQL；
- Web MVP：面向普通用户提供六种药材的行情总览、历史趋势、市场对比、数据明细和 CSV 导出。

当前 Web MVP 不在服务器训练或调用预测模型。首页和独立页面已保留醒目的“价格预测”入口；没有已发布预测结果时，接口和页面明确显示“预测模型正在准备中”，不生成假数据。用户端价格统一显示为“元”，不标注或推断重量单位。

## 2027 年 1 月 1 日进度

- [论文精修版 06 与上线核验](docs/data/2027-01-01-proposal-audit.md)记录三站 769,530 条日价的来源、各站最新报价日和公网版验证结果。[上一版进度清单](docs/data/2026-12-31-proposal-audit.md)列出实验及待到期预测的验收安排。
- [周变价识别和月均价回放](docs/data/2026-12-31-forecast-review.md)同时列出基线、分期结果和未改善的窗口。正式周预测沿用已有发布包，候选模型只在本地评分。
- [性能复测](docs/data/2026-12-30-performance.md)与[后续复测](docs/data/2026-12-30-accuracy.md)分别报告接口、特征和完整预测流程的耗时。工作台、AI、完整研究界面和对应的混合压测脚本见[本机开发版快照](https://github.com/QMNQ924/herb-price-pipeline/tree/5ae69fb4b464d5323a70f6e73d460d98742b632b)。

主分支默认提供公网行情接口。已有本机行情库时，可用 `python scripts/serve_live_api.py --local-research` 在回环地址额外启用 `/api/v1/research/lab` 和 `/api/v1/mining`。后者读取已核验的关联分析包，离线计算可安装 `.[mining]`。公网部署不启用这两个接口。

历史回放需要各报告指定的输入快照。重建月度发布结果还需要 `data/live/market.sqlite3` 和 `data/monthly_lstm/20261110-verified` 等本地文件。原始行情、模型权重、个人论文与问卷不纳入公开仓库。

## 文档入口

| 文档 | 用途 |
| --- | --- |
| [Web MVP 部署手册](docs/deployment-web-mvp.md) | 首次部署、升级、备份、回滚和 2 核 2GB 资源建议 |
| [Web MVP 接口说明](docs/api-web-mvp.md) | 全部公开接口、查询参数、示例和统计口径 |
| [Web MVP 测试与验收](docs/testing-web-mvp.md) | 本机验证证据、目标服务器命令和人工验收清单 |
| [MVP 设计](docs/superpowers/specs/2026-10-16-historical-price-mvp-design.md) | 产品边界、页面结构和验收标准 |

## 架构

```text
浏览器
  │
  ▼
Nginx：Vue 3 静态文件、单页路由、/api 反向代理、压缩与限流
  │
  ▼
FastAPI：目录、行情、统计、比较、导出与预测读取契约
  │
  ▼
MySQL 8.4：六种药材历史价格、首页展示配置与后续预测结果
```

Docker Compose 中只有 Nginx 对外提供 HTTP；API 不映射宿主机端口，MySQL 仅绑定 `127.0.0.1:3306`。生产 Python 依赖由 `requirements.lock` 精确约束，PyMySQL 启用 MySQL 8.4 认证所需的 RSA 支持。采集程序和本地模型训练不进入用户请求链路。

## 页面与公开接口

用户页面：

- `/`：行情总览；
- `/prices`：历史价格；
- `/comparison`：市场对比；
- `/data`：数据明细与导出；
- `/prediction`：价格预测状态或已发布结果。

公开接口统一使用 `/api/v1` 前缀。直接运行 FastAPI 开发服务时可使用 `/docs` 交互式接口页；生产 Nginx 不公开该路径，字段、统计规则和调用示例以[接口说明](docs/api-web-mvp.md)为准。

## 本地开发

### 后端

完整回归需安装训练和挖掘扩展。以下命令适用于 Windows PowerShell 和 Python 3.11 或更新版本。

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,training,monthly-training,monthly-lstm,mining]"
$env:PYTHONPATH = "src"
.venv\Scripts\python -m pytest
```

仅开发 Web API 可安装 `.[dev]`。三项多来源网页回放测试使用不随仓库发布的本地样本，缺少样本时会跳过。

若要让本地 API 读取 MySQL，先按[部署手册](docs/deployment-web-mvp.md)完成迁移和首页展示配置，再设置 `MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_DATABASE`、`MYSQL_USER`、`MYSQL_PASSWORD`，然后运行：

```powershell
.venv\Scripts\python -m uvicorn herb_price_pipeline.api.app:app --reload
```

## 外生变量与周频训练数据

外生变量管线把正式价格批次、NASA POWER 日度天气、人工校核的生产统计与政策记录，以及严格筛选的供需信号对齐为周频数据。先采集已解析产区从 2020-01-01 到价格数据截止日的天气；以下 PowerShell 命令使用 2026-10-15 作为当前正式价格数据截止日：

```powershell
.venv\Scripts\herb-price external-weather collect `
  --areas-config config/external/production_areas.json `
  --data-root data/external `
  --start-date 2020-01-01 `
  --end-date 2026-10-15
```

命令先输出天气 `run_id`，再输出各产区状态、`daily_weather.csv` 和质量报告路径。把该 `run_id` 填入下一段的 `$weatherRunId`，再使用六个已验证的正式价格批次构建训练表：

```powershell
$weatherRunId = "<weather_run_id>"
.venv\Scripts\herb-price features build-weekly `
  --weather-run $weatherRunId `
  --price-runs 20261014T104104891034Z,20261015T072242518032Z,20261015T072412829149Z,20261015T072446923258Z,20261015T072522098903Z,20261015T072605547209Z `
  --data-root data `
  --output-root data/features `
  --areas-config config/external/production_areas.json `
  --production-stats config/external/production_statistics.csv `
  --policy-events config/external/policy_events.csv `
  --supply-signals config/external/supply_signals.csv
```

`--weather-run` 和 `--price-runs` 都是必填项。`--price-runs` 是不含空项、重复项或首尾空白的逗号分隔批次列表。构建成功后依次打印训练 CSV、manifest 和质量报告路径。生成目录如下；天气和特征产物均已在 `.gitignore` 中排除，人工校核配置和来源登记仍由 Git 跟踪：

```text
data/
├─ external/
│  ├─ raw/weather/<采集日期>/<weather_run_id>/<production_area_id>.json
│  ├─ processed/weather/<weather_run_id>/daily_weather.csv
│  ├─ reports/<weather_run_id>/quality.json
│  └─ .runs/<weather_run_id>/
└─ features/<feature_run_id>/
   ├─ weekly_features.csv
   ├─ manifest.json
   └─ quality.json
```

训练表采用 `W-SUN`：每周以星期日结束，周价格取该周最后一个有效日度价格。时间切分固定为：训练集截至 2024-12-29；验证集为 2025-01-05 至 2025-12-28；测试集为 2026-01-04 至 2026-12-27。若 1 周或 4 周预测目标跨越切分边界，该目标会留空，防止训练行读取下一切分的数据。

生产统计、政策和供需记录只有在 `known_from <= week_end` 时才可见，避免把事后发布的信息泄漏到历史预测时点。无法可靠定位的产区保留 `unresolved` 状态，天气列和相应缺失标记如实反映未知；当前甘草“较广”以及白术安徽、河北产地不会被伪造坐标或天气。县级坐标只是可复现的代表点，不等同于田块，也不代表自动获得了产量权重。县级统计只进入独立上下文列，不覆盖省级产地统计。

供需数据是有来源、有日期和明确数量口径的稀疏事件，并非连续周度全覆盖；缺少记录表示未知，不应解释成零供给或零需求。`manifest.json` 用于复核输入、哈希、特征列和切分，`quality.json` 用于检查映射、缺失率、目标可用性、来源覆盖和泄漏断言。生成这份数据集只证明训练输入能够被审计和复现，不证明多变量 LSTM 一定准确；后续仍需与最近值、移动平均等简单基线进行滚动时间验证，并做外生变量消融实验。

### 外生变量实跑验证（2026-10-27）

- NASA POWER 正式天气批次：`20261026T161732330921Z`。7 个已解析产区全部成功，覆盖 2020-01-01 至 2026-10-15，共 17,360 条逐日记录；缺失日期、重复日期、越界值和温度次序错误均为 0。另有 3 个映射保持 `unresolved`，分别是甘草“较广”、白术安徽和白术河北。`PRECTOTCORR` 按响应声明的 `mm/day` 原值解析，最大日降水为 106.55 mm；与同点月接口及早期 24 倍异常响应的核对过程见 [外部特征来源登记](docs/data/external-source-register.md#nasa-power-单位换算与跨时间尺度校核)。
- 正式周特征批次：`20261026T162849776462Z`。该批次在合并后的 `master` 上生成，共 12,257 行、38 条价格序列；训练集 8,825 行、验证集 1,836 行、测试集 1,596 行。`target_price_1w` 在三段切分中分别有 8,791、1,798、1,558 个可用值，`target_price_4w` 分别有 8,689、1,684、1,444 个可用值；最大周累计降水为 324.8 mm，manifest 源码树哈希与当前合并态源码一致。
- 3 个未解析映射对应的 3,329 行全部保留天气缺失标记，天气字段为空；5 个 `known_from` 审计列不存在晚于所在行 `week_end` 的值。天气 `(area_id, weather_date)` 无重复，11 个规范化输入、45 个原始证据和 1 个输出文件共 57 个 SHA-256 均与 manifest 一致。
- 合并后的完整自动化测试共收集 714 项，全部通过、0 失败。测试命令为计划指定的 `.venv\Scripts\python -m pytest -v`，使用 editable 安装后的当前源码。
- 本机的 Anaconda 3.13 在中文路径内直接创建虚拟环境会出现 `_ctypes`/`_ssl` DLL 重定位失败；当前项目 `.venv` 使用指向英文路径环境的 Windows 目录联接规避该限制。已按计划用 `.venv\Scripts\python -m pip install -e ".[dev]"` 完成 editable 安装，并用 `.venv\Scripts\python -m pytest -v`、`.venv\Scripts\herb-price` 完成全量测试、真实天气采集和周特征构建。

### 本地模型训练

训练入口为 `herb-price train`，输入正式特征批次中的 `weekly_features.csv`，并自动读取同目录 `manifest.json` 校验哈希和时间切分。默认目标是下一周价格，默认只评估 2025 年验证集；2026 年测试集不参与拟合或默认指标计算。

简单基线无需新增依赖，可以在 PowerShell 中运行：

```powershell
cd D:\毕设\herb-price-pipeline
.venv\Scripts\herb-price train --features data/features/20261026T162849776462Z/weekly_features.csv --model baseline
```

`baseline` 包含最近值和 4/8/13 周移动平均。均值沿用特征层的日历窗口、包含当周、`min_periods=1`；不插值价格缺口。

树模型使用 scikit-learn 的 HistGradientBoostingRegressor。标准安装方式是 `.venv\Scripts\python -m pip install -e ".[training]"`。本机项目虚拟环境尚未安装该依赖，但 **D:\anaconda 已有 scikit-learn 1.9.1**，本次实际训练使用以下不需安装的命令：

```powershell
cd D:\毕设\herb-price-pipeline
$env:PYTHONPATH = (Resolve-Path .\src).Path
$env:LOKY_MAX_CPU_COUNT = '1'
$env:OMP_NUM_THREADS = '1'
& D:\anaconda\python.exe -m herb_price_pipeline.cli train --features data/features/20261026T162849776462Z/weekly_features.csv --target target_price_1w --model all
```

- `--model all`：四种基线，加上仅价格、价格＋天气、全部特征三个树模型，共七组对照。
- `--model hist-gradient-boosting --feature-set price|price_weather|all`：指定一组树模型，并保留最近值对照。
- `--target target_price_4w`：改为四周后价格；标签缺失和跨切分边界的行不参与训练/评估。
- `--evaluate-test`：明确启用最终测试评估。先冻结模型和参数，再运行一次；不要根据测试指标继续调参。默认不启用。
- `--include-2025 --evaluate-test`：将2025年并入训练，仅评估2026年测试集。读取并验证原特征批次后，在内存合并 train/validation 并重建精确周标签；恢复2024/2025边界标签，继续屏蔽2025/2026边界标签。原特征文件不改写，manifest 记录有效训练切分及恢复标签数。
- `--output-root data/models --seed 42`：可指定产物根目录和种子；每次生成独立批次，不覆盖历史结果。

树模型只在 train 行拟合编码器和权重，关闭内部随机早停切分；数值缺失保留 NaN。训练期整列为空的数值特征被排除，并在 manifest 的 `dropped_all_missing_train` 中列出；相应缺失标记仍可用。所有组使用相同目标样本。类别只使用 `series_id`，未知类别按缺失处理。

评估为固定训练模型、逐周使用已观测输入的历史回测，并非逐周重新训练或固定起点递归预测。天气为回溯历史输入，真实上线前还需检验各数据源的实际发布延迟。

输出位于 `data/models/<run_id>/`：

- `report.md`：中文结果摘要。
- `metrics.json`：总体、品种、市场、序列、预测起点季度的 MAE、RMSE、sMAPE(%)、价格变动样本 MAE 和相对最近值的 MAE 提升率。
- `predictions.csv`：每条预测的序列、预测起点、目标日期、真实价格和预测价格。
- `manifest.json`：输入/产物哈希、训练行数、所用特征、排除列、模型参数、环境版本及源码标识。
- `hgb_*.pkl`：树模型及类别编码器。只加载自己生成或其他可信来源的 pickle 文件；跨 scikit-learn 版本重载不保证兼容。

目前是离线训练产物，不自动写入预测数据库或开启网页预测。HGB 没有原生 `feature_importances_`；首版提供三组消融，不生成虚构的重要性文件。

### 前端

需要 Node.js 22 和 npm。进入 `web/` 后执行：

```bash
npm ci
npm run test -- --run
npm run build
npm run test:e2e
npm run dev
```

开发服务器把 `/api/v1` 请求代理到本地 FastAPI。生产构建由 `web/Dockerfile` 完成，并由 Nginx 提供静态文件。

## 自动化验证

```bash
python -m pytest
cd web
npm run test -- --run
npm run build
npm run test:e2e
npm audit --audit-level=high
cd ..
python -m pytest tests/test_compose_config.py
```

上述命令验证代码和配置约束，不等于真实服务器、Docker 守护进程或生产数据库已经通过验收。当前证据和仍需在目标服务器执行的命令见[测试与验收文档](docs/testing-web-mvp.md)。

## 数据采集与入库

初始六药材配置覆盖党参、黄芪、当归、甘草、白术和茯苓。党参配置位于 `config/series.json`，其余五种药材位于 `config/herbs/`。采集命令示例：

```bash
herb-price collect --config config/series.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/huangqi.json --start-year 2020 --end-year 2026
```

每次运行使用独立 `run_id`，原始响应、标准化 CSV 和质量报告分别保存在 `data/raw/`、`data/processed/` 和 `data/reports/`。五药材的来源覆盖与正式运行记录见：

- [覆盖记录](docs/data/2026-10-15-five-herb-coverage.json)
- [运行记录](docs/data/2026-10-15-five-herb-runs.json)

导入前必须先执行数据库迁移；只导入已核验且配置、CSV、质量报告相互匹配的批次。不要把历史行数或本地运行记录当作目标服务器已经导入成功的证据。

## 本地网站每日同步

当前本地运行库覆盖 30 味药材、132 条价格序列。在项目根目录执行：

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 scripts/run_daily_update.py
```

入口会按运行库中已验证的身份采集、保留证据、幂等入库，并刷新现有冻结模型的周预测。同日完整任务自动跳过，失败保留上一次预测。网站使用 `data/live/market.sqlite3`，API 可通过 `scripts/serve_live_api.py` 启动。

每日 18:30 的本地应用任务已接入此入口；定时执行需要电脑开机且桌面应用运行。首页排名、主打概览、资讯和明确标注的模拟演示已接入。运行证据、测试和边界见[每日同步与页面验收说明](docs/data/2026-11-07-daily-market-and-demo.md)。

## 安全边界

- `.env` 不提交到版本库，生产密码只通过环境变量注入；
- 不在公网或安全组开放 3306；
- 用户端不展示采集批次、记录数、原始文件、哈希或质量报告；
- CSV 只输出公开列，并对公式前缀进行安全转义；
- 模型继续在本地训练，服务器只读取经过校验并已发布的预测结果。
