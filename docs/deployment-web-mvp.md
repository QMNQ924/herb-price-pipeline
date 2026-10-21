# Web MVP 部署手册

本文面向 Linux 目标服务器，说明中药材历史行情 Web MVP 的首次部署、日常升级和回滚。所有命令都在项目根目录执行。部署完成与否必须以目标服务器上的命令输出为准，不能用本地单元测试替代。

## 1. 部署边界与前提

目标拓扑为 MySQL 8.4、FastAPI 和 Nginx 三个常驻容器。`app` 是只用于迁移、导入和维护命令的工具容器，不常驻，也不暴露端口。

服务器至少需要：

- Docker Engine 与 Docker Compose v2；
- Git、Bash、`curl`、`gzip`、GNU `find`、`sha256sum`；
- 验收命令使用 `jq` 和 `xxd`：Debian/Ubuntu 可安装 `jq`，`xxd` 通常由 `xxd` 或 `vim-common` 软件包提供；
- 只有需要用 ACL 修正只读数据文件权限时才安装 `acl` 软件包并使用 `setfacl`；
- 仅向外开放 80/443；
- 3306 不进入公网安全组，Compose 只把它绑定到 `127.0.0.1`；
- 足够容纳数据库、镜像、日志和备份的持久磁盘；
- 一个仅部署人员可读写的 `.env`。

不要在聊天、工单或版本库中粘贴 `.env`、数据库密码、私钥。以下文档只使用占位符。

## 2. 固定部署顺序

升级现有环境时严格按下面顺序操作：

1. 创建数据库备份并验证备份；
2. 拉取并检出已批准的代码版本；
3. 准备并校验 `.env`；
4. 构建镜像；
5. 启动 MySQL 或确认它健康；
6. 执行 `alembic upgrade head`；
7. 执行 `herb-db configure-display --config config/display.json`；
8. 启动 API 与 Nginx；
9. 验证健康接口、六种公开药材和五个页面路由。

数据库迁移必须先于任何新批次导入。已有六药材数据库不需要重新导入；全新空库如需装载历史数据，也必须在第 6 步迁移完成后导入，且在第 7 步首页展示配置之前完成。

## 3. 备份并验证

### 3.1 升级已有数据库

先确认当前 MySQL 容器健康，再创建一致性压缩备份。`scripts/backup_mysql.sh` 不只是生成备份：执行末尾还会运行 `find backups/mysql -name '*.sql.gz' -mtime +6 -delete`，删除达到该年龄阈值的旧压缩备份（通常约第 7 天起）。受合规或恢复流程保护的历史备份必须事先复制到 `backups/mysql` 之外的受控位置，不能依赖该目录长期保留。

确认 `backups/mysql` 中没有唯一一份待保留旧备份后再运行：

```bash
docker compose --env-file .env ps mysql
bash scripts/backup_mysql.sh
latest_backup="$(find backups/mysql -maxdepth 1 -type f -name '*.sql.gz' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)"
test -n "$latest_backup"
test -s "$latest_backup"
gzip -t "$latest_backup"
sha256sum "$latest_backup"
```

保存备份路径、字节数、SHA-256、创建时间和 `gzip -t` 的退出码。`gzip -t` 只证明压缩流完整，不等于已完成恢复演练。生产升级前应确认最近一次在临时数据库中的恢复演练仍有效。

### 3.2 首次部署且没有旧数据库

记录“无现有数据库，备份步骤不适用”，同时确认服务器上没有需要保留的旧 `mysql_data` 卷。不要删除来源不明的卷；先停下并核对归属。

## 4. 拉取并检出批准版本

用审核通过的分支、标签或提交替换 `<approved-ref>`：

```bash
git fetch --all --prune
git status --short
git checkout <approved-ref>
git rev-parse HEAD
```

若 `git status --short` 显示未知修改，不要覆盖或清理；先确认这些文件是否属于服务器配置或尚未交付的运维变更。记录部署前、部署后的提交 SHA。

## 5. 准备 `.env`

首次部署：

```bash
cp .env.example .env
chmod 600 .env
```

将两个示例密码分别替换为不同的长随机密码，并核对以下键：

```dotenv
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_DATABASE=herb_market
MYSQL_USER=herb_app
MYSQL_PASSWORD=<long-random-password>
MYSQL_ROOT_PASSWORD=<different-long-random-password>
HTTP_PORT=80
UVICORN_WORKERS=2
TZ=Asia/Shanghai
```

Compose 容器内部会把 Python 服务的数据库主机改为 `mysql`；`.env` 中的 `MYSQL_HOST` 主要供宿主机工具使用。校验配置时不要打印展开后的密码：

```bash
docker compose --env-file .env config --quiet
```

## 6. 构建镜像

2GB 内存服务器建议串行构建，减少构建阶段的并发峰值：

```bash
COMPOSE_PARALLEL_LIMIT=1 docker compose --env-file .env build app api nginx
```

记录构建退出码和镜像摘要。不要仅因为镜像已有缓存就跳过当前版本的构建验证。

## 7. 启动或确认 MySQL

```bash
docker compose --env-file .env up -d mysql
docker compose --env-file .env ps mysql
```

等待 `mysql` 显示 `healthy`。若持续为 `starting` 或 `unhealthy`：

```bash
docker compose --env-file .env logs --tail=200 mysql
```

修复原因后重新验证；不要在数据库未健康时执行迁移。

## 8. 迁移数据库

```bash
docker compose --env-file .env run --rm app python -m alembic upgrade head
docker compose --env-file .env run --rm app herb-db verify
```

`herb-db verify` 应返回 `status: "ok"` 和当前迁移版本。它只验证连接与 Alembic 版本，不证明六种药材数据齐全。

### 全新空库的可选数据导入

仅当数据库确实为空且已准备经过核验的配置、CSV、质量报告时，在迁移后执行 `herb-db import-run`。每个药材批次保持独立，文件必须来自同一运行记录；第二次导入同一批次应为幂等。五药材的配置与运行标识以 `docs/data/2026-10-15-five-herb-runs.json` 为准；执行前仍要逐项检查相应 `data/processed/<run_id>/prices.csv` 与 `data/reports/<run_id>/quality.json` 是否存在并匹配。

`app` 镜像以非 root 用户运行。`config/` 已构建进镜像，容器路径为 `/app/config/`；宿主机 `./data` 以只读方式挂载为 `/app/data`。先查看容器用户，并用本次批次的真实路径验证可读性：

```bash
docker compose --env-file .env run --rm app id
docker compose --env-file .env run --rm app sh -c '
  run_id="replace-with-run-id"
  test -r /app/config/herbs/huangqi.json &&
  test -r "/app/data/processed/${run_id}/prices.csv" &&
  test -r "/app/data/reports/${run_id}/quality.json"
'
```

党参配置对应 `/app/config/series.json`。若构建后的配置有变更，必须重新构建 `app` 镜像；修改宿主机 `config/` 不会即时替换镜像内文件。

CSV 中每行还引用 `raw_path` 和 `raw_sha256`。导入器会逐个读取原始证据并重新计算 SHA-256；只检查 CSV 与质量报告并不足以证明输入完整。CSV 可读后，用同一个非 root 容器校验全部唯一原始文件的路径边界、存在性、可读性和哈希：

```bash
run_id='replace-with-run-id'
docker compose --env-file .env run --rm app \
  python - "/app/data/processed/${run_id}/prices.csv" <<'PY'
import csv
import hashlib
import sys
from pathlib import Path

project_root = Path("/app").resolve()
csv_path = Path(sys.argv[1])
expected = {}
with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
    for row in csv.DictReader(handle):
        raw_path = row["raw_path"]
        raw_sha256 = row["raw_sha256"].lower()
        previous = expected.setdefault(raw_path, raw_sha256)
        if previous != raw_sha256:
            raise SystemExit(f"conflicting hash: {raw_path}")

for raw_path, raw_sha256 in expected.items():
    candidate = (project_root / raw_path).resolve()
    try:
        candidate.relative_to(project_root)
    except ValueError as exc:
        raise SystemExit(f"path escapes project root: {raw_path}") from exc
    if not candidate.is_file():
        raise SystemExit(f"missing or unreadable raw file: {raw_path}")
    with candidate.open("rb") as handle:
        actual = hashlib.file_digest(handle, "sha256").hexdigest()
    if actual != raw_sha256:
        raise SystemExit(f"raw hash mismatch: {raw_path}")

print(f"raw_artifacts_verified={len(expected)}")
PY
```

只有命令退出码为 0 且输出已核对的原始文件数量，才算同一运行记录的证据链完整。不要只根据文件名或目录数量判断。

若任一 `test -r` 失败，先用 `id -u`、`id -g` 和宿主机 `namei -l` 定位是哪一级目录缺少遍历权限。优先用 ACL 只给容器数值 UID 增加目标文件的读取权限和必要父目录的遍历权限：

```bash
run_id='replace-with-run-id'
app_uid="$(docker compose --env-file .env run --rm app id -u)"
sudo setfacl -m "u:${app_uid}:--x" \
  data data/processed "data/processed/${run_id}" \
  data/reports "data/reports/${run_id}"
sudo setfacl -m "u:${app_uid}:r--" \
  "data/processed/${run_id}/prices.csv" \
  "data/reports/${run_id}/quality.json" \
  'data/raw/<YYYY-MM-DD>/<run-id>/<series-id>.json'
```

先从 CSV 的唯一 `raw_path` 清单中取得实际原始文件路径；上面的 `<YYYY-MM-DD>/<run-id>/<series-id>.json` 只是格式占位，不能原样执行。对每个实际原始文件授予 `r--`，并用 `namei -l` 找出其必要父目录，只对这些父目录授予 `--x`。若主机不支持 ACL，可由管理员把这些具体文件和必要父目录分配给容器 `id -g` 返回的数值组，只分别增加 `g+r` 与 `g+x`；不要递归修改无关批次。不要使用 `chmod -R 777`、`chmod -R o+rX` 或把整个数据目录设为全局可读。授权后重新执行三项 `test -r` 和完整原始证据校验，并把具体路径、UID/GID 和授权范围写入部署记录。

确认可读后，导入命令使用容器内路径：

```bash
docker compose --env-file .env run --rm app herb-db import-run \
  --config '/app/config/herbs/<herb-config>.json' \
  --csv '/app/data/processed/<run-id>/prices.csv' \
  --report '/app/data/reports/<run-id>/quality.json' \
  --project-root /app
```

严禁在迁移前导入，也不要根据文档里的历史预期数量直接认定服务器数据完整。

## 9. 配置六种首页药材

首页配置引用已存在的价格序列，因此必须在迁移和必要的数据导入之后执行：

```bash
docker compose --env-file .env run --rm app \
  herb-db configure-display --config config/display.json
```

命令应返回 `{"configured": 6}`；若引用的价格序列不存在，先检查导入与配置配对，不要改成任意系列绕过错误。

## 10. 启动 API 与 Nginx

```bash
docker compose --env-file .env up -d api nginx
docker compose --env-file .env ps
```

预期常驻服务 `mysql`、`api`、`nginx` 均为 `healthy`。`app` 不应常驻。API 没有宿主机端口，所有公开请求经 Nginx 进入。

## 11. 部署后验收

把 `<host>` 替换为实际域名或服务器地址：

```bash
curl -fsS http://<host>/healthz
curl -fsS http://<host>/api/v1/health
curl -fsS http://<host>/api/v1/herbs
```

`/api/v1/herbs` 必须恰好返回党参、黄芪、当归、甘草、白术、茯苓六种公开药材。标识符以数据库实际值为准。建议保存响应并用 `jq` 做机器校验：

```bash
curl -fsS http://<host>/api/v1/herbs -o /tmp/herbs.json
jq -e '
  length == 6 and
  ([.[].name] | sort) == (["党参","黄芪","当归","甘草","白术","茯苓"] | sort)
' /tmp/herbs.json
```

验证五个单页路由可以刷新：

```bash
for path in / /prices /comparison /data /prediction; do
  curl -fsS "http://<host>${path}" -o /dev/null || exit 1
done
```

随后按[测试与验收文档](testing-web-mvp.md)执行响应头、CSV、移动端和人工业务验收。只有目标服务器上的真实数据库、容器和页面全部通过，才能宣称部署完成。

## 12. 2 核 2GB 资源建议

这些参数是保守起点，不是当前环境的实测结论：

- `UVICORN_WORKERS=2` 为默认值；
- MySQL 配置使用 `innodb_buffer_pool_size=384M`、`max_connections=50`；
- 建议配置约 2GiB Swap 作为短时峰值保护，但不能用 Swap 掩盖长期内存不足；
- Compose 已对容器日志启用 `10m × 3` 轮转；
- 在首次部署、导入、重建镜像和答辩演示期间观察资源。

观察命令：

```bash
free -h
docker stats --no-stream
docker compose --env-file .env ps
docker compose --env-file .env logs --tail=100 api mysql nginx
```

若出现持续内存紧张、明显 Swap 抖动或 API 被 OOM 终止，把 `.env` 中 `UVICORN_WORKERS` 改为 `1`，只重建 API 容器并重新验收：

```bash
docker compose --env-file .env up -d --force-recreate api
docker compose --env-file .env ps api
curl -fsS http://<host>/api/v1/health
```

最终 worker 数必须根据目标服务器实测记录决定，不能由本地测试推断。

## 13. 回滚

### 13.1 仅应用代码异常

如果新迁移向后兼容且数据库数据正确，优先回滚代码和镜像，不恢复数据库：

```bash
git checkout <previous-approved-ref>
COMPOSE_PARALLEL_LIMIT=1 docker compose --env-file .env build app api nginx
docker compose --env-file .env up -d api nginx
docker compose --env-file .env ps
curl -fsS http://<host>/api/v1/health
```

不要随意执行 `alembic downgrade`；先确认旧应用与当前数据库迁移兼容。无法确认时保持停机窗口，评估前向修复或经审核的恢复方案。

### 13.2 数据或迁移损坏

恢复期间禁止运行 `scripts/backup_mysql.sh`，并暂停调用它的 cron、systemd timer 或外部调度任务。该脚本会在生成备份后删除 `backups/mysql` 中达到 `-mtime +6` 阈值的旧 `.sql.gz`；如果候选备份仍只存在于该目录，先执行脚本可能直接删掉要恢复的文件。

#### 13.2.1 先保护候选备份

在停止写入前先解析候选文件、验证压缩流并记录哈希，然后复制到不受该清理规则影响的 `backups/restore-staging/`。也可以使用具有只读保留策略的外部存储。

```bash
(
  set -euo pipefail
  candidate='backups/mysql/<accepted-backup>.sql.gz'
  test -f "$candidate"
  test -s "$candidate"
  gzip -t "$candidate"
  candidate_sha="$(sha256sum "$candidate" | awk '{print $1}')"

  install -d -m 700 backups/restore-staging
  protected="backups/restore-staging/accepted-${candidate_sha}-$(basename "$candidate")"
  protected_tmp="$(mktemp backups/restore-staging/.accepted.XXXXXX)"
  trap 'rm -f -- "$protected_tmp"' EXIT
  install -m 600 -- "$candidate" "$protected_tmp"
  gzip -t "$protected_tmp"
  test "$(sha256sum "$protected_tmp" | awk '{print $1}')" = "$candidate_sha"

  # 同目录硬链接是原子发布；若目标已存在，ln 会失败且不会覆盖。
  ln -- "$protected_tmp" "$protected"
  rm -f -- "$protected_tmp"
  trap - EXIT
  printf 'protected backup: %s\nsha256: %s\n' "$protected" "$candidate_sha"
)
```

保护副本完成并复核哈希前，不要修改当前数据库、运行保留清理或删除原候选文件。`backups/restore-staging` 必须纳入访问控制和磁盘监控；更稳妥的是再保留一份异地主机或对象存储的不可变副本。

#### 13.2.2 停止写入并保存事故现场

进入维护窗口后停止 API 与 Nginx，并再次确认自动备份任务已暂停。事故现场备份使用独立命令直接写入 `restore-staging`，不能调用带保留清理的脚本：

```bash
docker compose --env-file .env stop api nginx
install -d -m 700 backups/restore-staging
umask 077
set -euo pipefail
incident="backups/restore-staging/incident-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
incident_tmp="${incident}.tmp"
test ! -e "$incident"
test ! -e "$incident_tmp"
trap 'rm -f -- "$incident_tmp"' EXIT
docker compose --env-file .env exec -T mysql sh -c \
  'exec mysqldump --single-transaction --routines --events --no-tablespaces --default-character-set=utf8mb4 -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' \
  | gzip -9 > "$incident_tmp"
test -s "$incident_tmp"
gzip -t "$incident_tmp"
mv -- "$incident_tmp" "$incident"
trap - EXIT
sha256sum "$incident"
```

若损坏导致事故现场导出失败，记录错误并保留现有数据卷，不要因此回头运行 `backup_mysql.sh`，也不要删除或重建原卷。

#### 13.2.3 精确恢复必须使用干净目标

`scripts/restore_mysql.sh` 只是把逻辑 SQL 导入 `.env` 指向的现有数据库。它不会保证删除备份中不存在的残留表、视图、用户或其他对象，因此不能称为“覆盖恢复”或“精确回滚”，也不能直接用来证明生产库已回到备份时刻。

精确恢复应由 DBA 或经过审核的恢复手册完成：

1. 保留原 MySQL 数据卷不动；
2. 使用同版本 MySQL 在隔离环境创建干净临时数据库或全新数据卷；
3. 从受保护副本导入，核对 Alembic 版本、六种公开药材、代表序列及关键业务查询；
4. 完成数据对象清单和业务抽查后，再通过受控配置切换把应用指向已验收实例；
5. 切换后保留原卷和受保护备份，直到回退窗口结束。

本项目没有提供经过实测的生产库删除、重建和数据卷切换命令。如果现场没有已批准的干净目标与切换流程，必须停止操作并由 DBA 审核，不能用危险的 `DROP DATABASE`、`docker compose down -v` 或删除卷命令临时拼出恢复步骤。

只有当 DBA 已确认当前 Compose 连接明确指向一个干净、可丢弃的恢复目标，并接受逻辑导入语义时，才为 `restore_mysql.sh` 创建临时工作副本。脚本要求输入位于 `backups/mysql` 内，因此受保护原件仍留在 `restore-staging`：

```bash
protected='backups/restore-staging/accepted-<sha256>-<accepted-backup>.sql.gz'
test -f "$protected"
gzip -t "$protected"
protected_sha="$(sha256sum "$protected" | awk '{print $1}')"
working_copy="backups/mysql/restore-working-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
install -m 600 -- "$protected" "$working_copy"
test "$(sha256sum "$working_copy" | awk '{print $1}')" = "$protected_sha"
CONFIRM_RESTORE='<value-from-.env>' \
  bash scripts/restore_mysql.sh "$working_copy"
```

把 `<value-from-.env>` 替换为 `.env` 中实际 `MYSQL_DATABASE`；不要照抄示例库名或猜测目标。导入后先在隔离目标执行 `herb-db verify`、六药材接口核验和业务抽查；未通过前不得启动生产流量。恢复流程结束后再按运维策略恢复自动备份任务，并确认它不会清理 `restore-staging` 或外部只读副本。

## 14. 部署证据记录模板

```text
部署时间：
执行人：
目标主机：
部署前提交 SHA：
部署后提交 SHA：
备份文件 / 字节数 / SHA-256：
gzip -t：
docker compose config：
镜像摘要：
Alembic 当前版本：
configure-display 输出：
mysql/api/nginx 健康状态：
/api/v1/health：
/api/v1/herbs 六种核验：
五个页面路由：
资源快照（free/docker stats）：
人工验收记录：
回滚版本与负责人：
```
