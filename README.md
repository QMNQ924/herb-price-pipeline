# 中药材历史价格采集

本项目从中药材天地网（zyctd）的公开价格接口采集指定日度价格序列，保存原始响应、标准化 CSV 和质量报告，便于复核来源与数据缺口。现有 `config/series.json` 保留 8 条党参序列；新增的 `config/herbs/huangqi.json`、`danggui.json`、`gancao.json`、`baizhu.json`、`fuling.json`（均位于 `config/herbs/`）共配置 30 条系列，覆盖黄芪、当归、甘草、白术和茯苓。来源身份与市场覆盖证据见 [五药材覆盖记录](docs/data/2026-10-15-five-herb-coverage.json)，正式采集批次及数量见 [五药材运行 ledger](docs/data/2026-10-15-five-herb-runs.json)。

党参配置如下：

| `series_id` | 市场 | 产地 | 规格 |
| --- | --- | --- | --- |
| `zyctd-dangshen-anguo-gansu-zhongtiao` | 安国药市 | 甘肃 | 中条 |
| `zyctd-dangshen-anguo-gansu-xiaotiao` | 安国药市 | 甘肃 | 小条 |
| `zyctd-dangshen-bozhou-gansu-zhongtiao` | 亳州药市 | 甘肃 | 中条 |
| `zyctd-dangshen-bozhou-gansu-xiaotiao` | 亳州药市 | 甘肃 | 小条 |
| `zyctd-dangshen-hehuachi-gansu-zhongtiao` | 荷花池药市 | 甘肃 | 中条 |
| `zyctd-dangshen-hehuachi-gansu-xiaotiao` | 荷花池药市 | 甘肃 | 小条 |
| `zyctd-dangshen-yulin-gansu-zhongtiao` | 玉林药市 | 甘肃 | 中条 |
| `zyctd-dangshen-yulin-gansu-xiaotiao` | 玉林药市 | 甘肃 | 小条 |

五种新药材在四个市场的已启用系列数如下：

| 药材 | 配置文件 | 安国药市 | 亳州药市 | 荷花池药市 | 玉林药市 | 合计 |
| --- | --- | --- | --- | --- | --- | --- |
| 黄芪 | `config/herbs/huangqi.json` | 1 | 2 | 1 | 0（来源缺产地，停用） | 4 |
| 当归 | `config/herbs/danggui.json` | 1 | 3 | 2 | 1 | 7 |
| 甘草 | `config/herbs/gancao.json` | 1 | 4 | 1 | 1 | 7 |
| 白术 | `config/herbs/baizhu.json` | 2 | 2 | 1 | 2 | 7 |
| 茯苓 | `config/herbs/fuling.json` | 2 | 1 | 1 | 1 | 5 |

黄芪玉林来源虽返回价格，但未标产地，无法核实完整系列身份，因此未加入配置。

## 安装与运行（Windows PowerShell）

需要 Python 3.11 或更新版本。在项目根目录执行：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest -v
```

`pandas` 已列入项目的运行依赖，上述 `pip install -e ".[dev]"` 会一并安装，无需再单独安装。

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
- 正式周特征批次：`20261026T161755516435Z`。共 12,257 行、38 条价格序列；训练集 8,825 行、验证集 1,836 行、测试集 1,596 行。`target_price_1w` 在三段切分中分别有 8,791、1,798、1,558 个可用值，`target_price_4w` 分别有 8,689、1,684、1,444 个可用值；最大周累计降水为 324.8 mm。
- 3 个未解析映射对应的 3,329 行全部保留天气缺失标记，天气字段为空；5 个 `known_from` 审计列不存在晚于所在行 `week_end` 的值。天气 `(area_id, weather_date)` 无重复，11 个规范化输入、45 个原始证据和 1 个输出文件共 57 个 SHA-256 均与 manifest 一致。
- 完整自动化测试共收集 556 项，全部通过、0 失败。测试命令为计划指定的 `.venv\Scripts\python -m pytest -v`，使用 editable 安装后的当前源码。
- 本机的 Anaconda 3.13 在中文路径内直接创建虚拟环境会出现 `_ctypes`/`_ssl` DLL 重定位失败；当前项目 `.venv` 使用指向英文路径环境的 Windows 目录联接规避该限制。已按计划用 `.venv\Scripts\python -m pip install -e ".[dev]"` 完成 editable 安装，并用 `.venv\Scripts\python -m pytest -v`、`.venv\Scripts\herb-price` 完成全量测试、真实天气采集和周特征构建。

以下命令使用已激活虚拟环境中的 `python`；如果没有激活，把命令开头的 `python` 换成 `.venv\Scripts\python`。采集配置中的全部序列（2020 至 2026 年，包含起止年份）：

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --start-year 2020 --end-year 2026
```

五种新药材分别执行以下命令，每个命令仅采集对应药材。一次只复制执行一条；确认本批 exit code 为 `0`、质量报告无失败后，再执行下一条。

黄芪：

```powershell
python -m herb_price_pipeline.cli collect --config config/herbs/huangqi.json --start-year 2020 --end-year 2026
```

当归：

```powershell
python -m herb_price_pipeline.cli collect --config config/herbs/danggui.json --start-year 2020 --end-year 2026
```

甘草：

```powershell
python -m herb_price_pipeline.cli collect --config config/herbs/gancao.json --start-year 2020 --end-year 2026
```

白术：

```powershell
python -m herb_price_pipeline.cli collect --config config/herbs/baizhu.json --start-year 2020 --end-year 2026
```

茯苓：

```powershell
python -m herb_price_pipeline.cli collect --config config/herbs/fuling.json --start-year 2020 --end-year 2026
```

一个药材一个 run，按顺序低频执行；每次重试产生新的 `run_id`，失败和重试产物按药材及批次隔离。请检查当前命令的质量报告再继续下一药材，避免把多个命令并行发送。

只采集一条序列时，`--config` 必须指向包含该 `series_id` 的配置；例如原党参配置仍可使用：

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --series-id zyctd-dangshen-hehuachi-gansu-xiaotiao --start-year 2020 --end-year 2026
```

黄芪单条示例：

```powershell
python -m herb_price_pipeline.cli collect --config config/herbs/huangqi.json --series-id zyctd-huangqi-anguo-gansu-jiazhongtongge --start-year 2020 --end-year 2026
```

命令输出依次给出本次 `run_id`、各序列状态、CSV 路径和报告路径。返回码 `0` 表示所选序列全部成功；返回码 `1` 表示至少一条序列失败，具体状态见报告。参数或配置错误也会使命令以非零码退出，并显示错误信息。

## 输出与数据含义

默认输出根目录为 `data/`，可用 `--data-root` 更改。以下用 ledger 中黄芪正式批次的真实路径说明目录结构；后续采集使用各自新生成的 `run_id`：

```text
data/
├─ raw/2026-10-15/20261015T072242518032Z/zyctd-huangqi-anguo-gansu-jiazhongtongge.json
├─ processed/20261015T072242518032Z/prices.csv  # 本次成功解析的价格记录
├─ reports/20261015T072242518032Z/quality.json # 成功、失败和质量指标
└─ .runs/20261015T072242518032Z/               # 运行 ID 预留标记，防止重名覆盖
```

`--data-root` 可以使用相对路径或绝对路径；相对路径从当前工作目录解析。解析后的目录必须与项目根目录位于同一 Windows 驱动器。CSV 的 `raw_path` 使用相对于项目根目录的路径；跨驱动器时无法生成可移植的相对引用，因此程序会在预留运行 ID、创建输出目录或发起网络请求前拒绝该配置。

每次运行生成独立 `run_id`，已有运行的产物会保留。成功解析的序列会保存原始响应；失败的序列仅在取得响应字节时才会保存原始响应。CSV 中的 `raw_path` 和 `raw_sha256` 指向并校验对应的原始响应，`fetched_at` 记录采集时间。报告包含记录数、首末日期、缺失天数、最长缺口、重复或冲突记录数以及价格变化次数。

当前来源没有经过确认的价格单位，因此配置中的 `unit` 为 `null`，CSV 的 `unit` 留空、`unit_status` 为 `unknown`。不要擅自将价格标为“元/公斤”或其他单位。连续日期即使价格相同也保留为多条记录；缺失日期只在质量报告中列出，不进行插值或补齐。缺失天数统计的是首条与末条已解析记录之间未出现的日期，序列即使有缺口也可能采集成功。2026-10-14 的试采中，荷花池药市甘肃中条序列在 2024-01-17 与 2025-08-25 两条记录之间有 585 个缺失日；这是当次来源响应的结果，后续采集可能变化。

2026-10-15 五药材正式批次中，26 个长历史系列在首末记录之间仅缺 2023-01-04；另外四个短历史系列的来源记录只从下列日期开始：

| 药材 | 市场与规格 | 首条记录日期 |
| --- | --- | --- |
| 当归 | 亳州药市、甘肃、全归片 | 2025-05-01 |
| 当归 | 荷花池药市、甘肃、散把 | 2025-09-02 |
| 甘草 | 亳州药市、较广、58丁 | 2025-05-01 |
| 甘草 | 亳州药市、较广、35丁 | 2025-09-18 |

ledger 中的 `period` 为请求年份范围（2020–2026），不代表每条系列从 2020 年起都有记录；这些短历史系列不能据此视为拥有完整的 2020 年以来历史。

采集使用公开接口，不需要 Cookie、Token 或登录状态。批量采集在相邻序列之间至少间隔 3 秒；请保持低频访问。遇到 `AccessBlocked` 或限流 `RateLimitExceeded`（RateLimit）时，中止当前批次，当前序列标为 `failed`，后续未执行序列标为 `skipped`；请暂停后续药材采集并检查报告，不要连续重跑。在长期采集或再分发数据前，应自行核实网站条款与授权范围。

试采产物可用 `--data-root data/probes` 单独保存；`data/probes/` 已加入 `.gitignore`，避免将试采响应误提交。正式批次仍使用默认 `data/`，其配置、覆盖证据和运行 ledger 保留在版本控制中。

## 增加序列

先从公开页面或响应核实目标序列的品种、市场、产地、规格，以及 `tcmId`、`productId`、`areaId`、`mId`、`mbsId` 的准确对应关系，再在对应药材配置的 `series` 数组添加一项：党参使用 `config/series.json`，五种新药材使用上表对应的 `config/herbs/` 文件。`series_id` 应唯一且使用适合文件名的小写字母、数字及分隔符。`herb`、`market`、`origin`、`specification` 必须与来源响应中的身份信息一致，否则该序列会在校验时失败。仅在确认来源单位后填写 `unit`；未知时保持 `null`。保存配置后可先用对应的 `--config` 和 `--series-id` 对新增序列进行单条试采，并检查原始响应、CSV 和质量报告。

## MySQL 数据库与 Docker 部署

数据库采用 MySQL 8.4 LTS，面向 30–50 种药材共用一套规范化表结构。价格事实表按“价格序列 + 日期”唯一，重复导入不会增加记录；来源修订会写入 `price_revision`。当前单位未知的数据只保存来源价格，`normalized_price` 和 `normalized_unit` 保持空值。

首次部署先复制环境模板，并将两个示例密码替换为不同的长随机密码：

```bash
cp .env.example .env
chmod 600 .env
docker compose --env-file .env config --quiet
docker compose up -d mysql
docker compose ps
```

MySQL 宿主机端口仅绑定 `127.0.0.1:3306`，不要在阿里云安全组开放 3306。安全组只需按实际需要允许受限来源的 SSH，以及后续网站使用的 80/443。服务器应配置约 2 GiB Swap 作为峰值保护；Swap 不能替代日常内存容量。

服务器宿主机不需要安装新版 Python；迁移和导入工具在 Python 3.13 容器中运行：

```bash
docker compose build app
docker compose run --rm app python -m alembic upgrade head
```

导入已验证的党参批次并检查数据库：

```bash
docker compose run --rm app herb-db import-run \
  --config config/series.json \
  --csv data/processed/20261014T104104891034Z/prices.csv \
  --report data/reports/20261014T104104891034Z/quality.json \
  --project-root .
docker compose run --rm app herb-db verify
```

这是导入五药材前的党参基线：8 条价格序列（8 series）、19,239 条当前价格（19,239 observations）、8 个原始证据文件、8 条质量记录和 0 条初始修订记录。再次执行同一导入命令时，新增记录数和修订记录数都应为 0。

在项目根目录依次导入 ledger 中五个已验证的正式批次，配置、CSV 和报告须保持以下配对：

```bash
# 黄芪
docker compose run --rm app herb-db import-run \
  --config config/herbs/huangqi.json \
  --csv data/processed/20261015T072242518032Z/prices.csv \
  --report data/reports/20261015T072242518032Z/quality.json \
  --project-root .
# 当归
docker compose run --rm app herb-db import-run \
  --config config/herbs/danggui.json \
  --csv data/processed/20261015T072412829149Z/prices.csv \
  --report data/reports/20261015T072412829149Z/quality.json \
  --project-root .
# 甘草
docker compose run --rm app herb-db import-run \
  --config config/herbs/gancao.json \
  --csv data/processed/20261015T072446923258Z/prices.csv \
  --report data/reports/20261015T072446923258Z/quality.json \
  --project-root .
# 白术
docker compose run --rm app herb-db import-run \
  --config config/herbs/baizhu.json \
  --csv data/processed/20261015T072522098903Z/prices.csv \
  --report data/reports/20261015T072522098903Z/quality.json \
  --project-root .
# 茯苓
docker compose run --rm app herb-db import-run \
  --config config/herbs/fuling.json \
  --csv data/processed/20261015T072605547209Z/prices.csv \
  --report data/reports/20261015T072605547209Z/quality.json \
  --project-root .
docker compose run --rm app herb-db verify
```

每个批次都应重复导入一次，第二次结果应为 `inserted_observations=0`、`revised_observations=0`。在上述党参基线上加入五药材的 30 条系列、66,322 条记录后，预计总量为 6 herbs、38 series、85,561 observations，且无意外 revisions；最终以随后在服务器执行的 SQL 核验结果为准，不能仅凭本地 ledger 判定服务器导入完成。

手工创建一致性压缩备份：

```bash
bash scripts/backup_mysql.sh
gzip -t backups/mysql/*.sql.gz
```

可在 `crontab -e` 中安排每日备份，例如每天 03:20 执行：

```cron
20 3 * * * cd /opt/herb-price-pipeline && /usr/bin/bash scripts/backup_mysql.sh >> /var/log/herb-mysql-backup.log 2>&1
```

恢复操作会覆盖当前数据库内容，脚本要求显式提供数据库名确认：

```bash
CONFIRM_RESTORE=herb_market bash scripts/restore_mysql.sh backups/mysql/<backup>.sql.gz
```

服务器同一块云盘上的备份不能替代异地备份。至少每周把 `backups/mysql/`、`data/raw/`、质量报告和关键模型文件复制到 OSS 或另一台独立设备，并定期在临时数据库执行恢复演练。
