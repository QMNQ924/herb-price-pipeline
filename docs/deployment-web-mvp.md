# Web MVP 部署手册

本文面向 Linux 目标服务器，说明中药材历史行情 Web MVP 的首次部署、日常升级和回滚。所有命令都在项目根目录执行。部署完成与否必须以目标服务器上的命令输出为准，不能用本地单元测试替代。

## 1. 部署边界与前提

目标拓扑为 MySQL 8.4、FastAPI 和 Nginx 三个常驻容器。`app` 是只用于迁移、导入和维护命令的工具容器，不常驻，也不暴露端口。

服务器至少需要：

- Docker Engine 与 Docker Compose v2；
- Git、Bash、`curl`、`gzip`；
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

先确认当前 MySQL 容器健康，再创建一致性压缩备份：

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

```bash
docker compose --env-file .env run --rm app herb-db import-run \
  --config <matching-config.json> \
  --csv <matching-prices.csv> \
  --report <matching-quality.json> \
  --project-root .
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

恢复会覆盖当前数据库内容，必须在维护窗口中执行，并保留故障现场备份：

```bash
docker compose --env-file .env stop api nginx
bash scripts/backup_mysql.sh
gzip -t backups/mysql/<accepted-backup>.sql.gz
CONFIRM_RESTORE=herb_market \
  bash scripts/restore_mysql.sh backups/mysql/<accepted-backup>.sql.gz
docker compose --env-file .env run --rm app herb-db verify
docker compose --env-file .env up -d api nginx
```

`CONFIRM_RESTORE` 必须与 `.env` 中的 `MYSQL_DATABASE` 完全一致。恢复前再次核对文件路径、SHA-256、备份时间和目标数据库；恢复后重新检查六种药材、页面和容器健康。服务器同一磁盘上的备份不能替代异地副本。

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
