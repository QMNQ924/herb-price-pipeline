# 中药材历史价格采集

本项目从中药材天地网（zyctd）的公开价格接口采集指定日度价格序列，保存原始响应、标准化 CSV 和质量报告，便于复核来源与数据缺口。当前 `config/series.json` 配置了八条党参序列：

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

## 安装与运行（Windows PowerShell）

需要 Python 3.11 或更新版本。在项目根目录执行：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest -v
```

以下命令使用已激活虚拟环境中的 `python`；如果没有激活，把命令开头的 `python` 换成 `.venv\Scripts\python`。采集配置中的全部序列（2020 至 2026 年，包含起止年份）：

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --start-year 2020 --end-year 2026
```

只采集一条序列：

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --series-id zyctd-dangshen-hehuachi-gansu-xiaotiao --start-year 2020 --end-year 2026
```

命令输出依次给出本次 `run_id`、各序列状态、CSV 路径和报告路径。返回码 `0` 表示所选序列全部成功；返回码 `1` 表示至少一条序列失败，具体状态见报告。参数或配置错误也会使命令以非零码退出，并显示错误信息。

## 输出与数据含义

默认输出根目录为 `data/`，可用 `--data-root` 更改：

```text
data/
├─ raw/YYYY-MM-DD/<run_id>/<series_id>.json   # 成功序列及部分失败序列的原始响应
├─ processed/<run_id>/prices.csv              # 本次成功解析的价格记录
├─ reports/<run_id>/quality.json              # 成功、失败和质量指标
└─ .runs/<run_id>/                            # 运行 ID 预留标记，防止重名覆盖
```

`--data-root` 可以使用相对路径或绝对路径；相对路径从当前工作目录解析。解析后的目录必须与项目根目录位于同一 Windows 驱动器。CSV 的 `raw_path` 使用相对于项目根目录的路径；跨驱动器时无法生成可移植的相对引用，因此程序会在预留运行 ID、创建输出目录或发起网络请求前拒绝该配置。

每次运行生成独立 `run_id`，已有运行的产物会保留。成功解析的序列会保存原始响应；失败的序列仅在取得响应字节时才会保存原始响应。CSV 中的 `raw_path` 和 `raw_sha256` 指向并校验对应的原始响应，`fetched_at` 记录采集时间。报告包含记录数、首末日期、缺失天数、最长缺口、重复或冲突记录数以及价格变化次数。

当前来源没有经过确认的价格单位，因此配置中的 `unit` 为 `null`，CSV 的 `unit` 留空、`unit_status` 为 `unknown`。不要擅自将价格标为“元/公斤”或其他单位。连续日期即使价格相同也保留为多条记录；缺失日期只在质量报告中列出，不进行插值或补齐。缺失天数统计的是首条与末条已解析记录之间未出现的日期，序列即使有缺口也可能采集成功。2026-10-14 的试采中，荷花池药市甘肃中条序列在 2024-01-17 与 2025-08-25 两条记录之间有 585 个缺失日；这是当次来源响应的结果，后续采集可能变化。

采集使用公开接口，不需要 Cookie、Token 或登录状态。批量采集在相邻序列之间至少间隔 3 秒；请保持低频访问。在长期采集或再分发数据前，应自行核实网站条款与授权范围。

## 增加序列

先从公开页面或响应核实目标序列的品种、市场、产地、规格，以及 `tcmId`、`productId`、`areaId`、`mId`、`mbsId` 的准确对应关系，再在 `config/series.json` 的 `series` 数组添加一项。`series_id` 应唯一且使用适合文件名的小写字母、数字及分隔符。`herb`、`market`、`origin`、`specification` 必须与来源响应中的身份信息一致，否则该序列会在校验时失败。仅在确认来源单位后填写 `unit`；未知时保持 `null`。保存配置后可先用 `--series-id` 对新增序列进行单条试采，并检查原始响应、CSV 和质量报告。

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

验收数据量应为 8 条价格序列、19,239 条当前价格、8 个原始证据文件、8 条质量记录和 0 条初始修订记录。再次执行同一导入命令时，新增记录数和修订记录数都应为 0。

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
