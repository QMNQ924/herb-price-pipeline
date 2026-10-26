# 中药材行情分析与预测平台

本项目包含两条相互独立但共享数据库的数据链路：

- 采集与入库：保存可追溯的中药材历史价格，并通过 Alembic 和导入命令维护 MySQL；
- Web MVP：面向普通用户提供六种药材的行情总览、历史趋势、市场对比、数据明细和 CSV 导出。

当前 Web MVP 不在服务器训练或调用预测模型。首页和独立页面已保留醒目的“价格预测”入口；没有已发布预测结果时，接口和页面明确显示“预测模型正在准备中”，不生成假数据。用户端价格统一显示为“元”，不标注或推断重量单位。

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

需要 Python 3.11 或更新版本。Windows PowerShell 示例：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
$env:PYTHONPATH = "src"
.venv\Scripts\python -m pytest
```

`pandas` 已列入项目的运行依赖，上述 `pip install -e ".[dev]"` 会一并安装，无需再单独安装。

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

现有配置覆盖党参、黄芪、当归、甘草、白术和茯苓。党参配置位于 `config/series.json`，其余五种药材位于 `config/herbs/`。采集命令示例：

```bash
herb-price collect --config config/series.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/huangqi.json --start-year 2020 --end-year 2026
```

每次运行使用独立 `run_id`，原始响应、标准化 CSV 和质量报告分别保存在 `data/raw/`、`data/processed/` 和 `data/reports/`。五药材的来源覆盖与正式运行记录见：

- [覆盖记录](docs/data/2026-10-15-five-herb-coverage.json)
- [运行记录](docs/data/2026-10-15-five-herb-runs.json)

导入前必须先执行数据库迁移；只导入已核验且配置、CSV、质量报告相互匹配的批次。不要把历史行数或本地运行记录当作目标服务器已经导入成功的证据。

## 安全边界

- `.env` 不提交到版本库，生产密码只通过环境变量注入；
- 不在公网或安全组开放 3306；
- 用户端不展示采集批次、记录数、原始文件、哈希或质量报告；
- CSV 只输出公开列，并对公式前缀进行安全转义；
- 模型继续在本地训练，服务器只读取经过校验并已发布的预测结果。
