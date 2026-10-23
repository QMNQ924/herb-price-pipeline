# Web MVP 测试与验收

## 1. 证据边界

本文把证据分为两类：

- “本机已证明”只表示当前工作树上的自动化命令在本机退出码为 0；
- “目标服务器待证明”必须在装有 Docker、连接真实 MySQL 的目标服务器重新执行，不能由静态检查或模拟数据推断。

2026-10-21 的最终本机验证覆盖代码提交 `55dadf7`。该提交已经包含公开目录一致性、停用药材访问边界、真实导入药材代码与公开目录的兼容处理、重复导入时的目录身份保持、用户端两位价格格式、生产依赖锁及其 Docker 缓存层优化、当前 `master` 合并结果和此前全部 MVP 功能；本节之后的文档提交只更新验证记录，不改变运行代码。部署时仍须把实际 `git rev-parse HEAD` 记录到第 7 节模板中。

## 2. 本机已证明

### Python 全量测试

为避免 Windows 跨盘临时目录干扰，每次运行都在本机 `LOCALAPPDATA` 下生成一个新的 `--basetemp`。当前机器该目录位于 C 盘，GUID 后缀使命令可以重复执行而不复用旧目录：

```powershell
$baseTemp = Join-Path $env:LOCALAPPDATA (
  'Temp\herb-price-mvp-{0}' -f [guid]::NewGuid().ToString('N')
)
New-Item -ItemType Directory -Path $baseTemp | Out-Null
$env:PYTHONPATH = 'src'
python -m pytest --basetemp $baseTemp
```

最终一轮使用全新虚拟环境 `C:\Users\Administrator\AppData\Local\Temp\codex-herb-lock-venv-20261021`，先以 `requirements.lock` 约束安装 `.[dev]`，再执行 `pip check` 和全量测试。`pip check` 报告 `No broken requirements found`；测试退出码为 0，共 351 项通过，仅出现一条上游 Starlette/httpx 弃用警告。测试临时文件位于 `LOCALAPPDATA` 下的独立目录，并通过 `PYTHONPATH=src` 明确加载当前工作树源码，不受 Windows 中文路径、已安装旧副本或跨盘临时目录影响。

另外使用 pip 的 Linux 平台参数实际下载并校验了 Python 3.13 对应的 `uvloop==0.23.0` 与 `cryptography==46.0.7` manylinux 轮子。该证据证明锁定版本存在兼容制品，但仍不等于 Docker 镜像已经实际构建。

### 前端组件测试

```powershell
cd web
npm run test -- --run
```

结果：退出码 0，13 个测试文件、114 项测试通过。

### 类型检查与生产构建

```powershell
npm run build
```

结果：退出码 0，TypeScript/Vue 类型检查通过，Vite 成功转换 732 个模块并生成 `dist/`。

### 浏览器流程

```powershell
npm run test:e2e
```

结果：退出码 0，4 项 Playwright 流程通过，覆盖：

1. 切换药材、查看月均价格、进入同条件明细、翻页，并验证分页请求保留日期筛选；同一流程还验证 CSV 真实下载、文件名、UTF-8 BOM、七列公开表头和当前筛选参数；
2. 仅一个同产地同规格市场时不请求伪多市场趋势；
3. 无共同日期时展示真实空态，预测未启用时不显示虚假结果；
4. 375 像素宽度下依次访问行情总览、历史价格、市场对比、数据明细和价格预测五个公开页面，全部没有页面级横向溢出。

### 依赖审计

```powershell
npm audit --audit-level=high
npm audit --omit=dev --audit-level=high
```

结果：两条命令均退出码 0，分别报告 `found 0 vulnerabilities`。

### 六种药材真实批次本地联调

为验证测试夹具之外的真实链路，本机只读使用现有六种药材已核验采集批次，通过正式 `import_collection_run` 导入临时 SQLite 数据库，再执行正式 `config/display.json`、启动实际 FastAPI 与 Vue 开发服务。六个批次合计导入 85,561 条历史价格、38 个价格序列；临时数据库与服务在验收后删除，不修改正式 MySQL。

真实联调发现并修复了此前分层测试未覆盖的目录身份问题：入库器生成的哈希型内部药材代码与首页配置使用的公开代码不一致。现在配置过程只会把能够通过名称哈希校验、且主序列编码与目标公开药材编码一致的自动生成代码转换为公开代码；普通缺失代码、跨药材代表序列和公开代码互换均会在同一事务中拒绝并回滚。公开代码生效后再次导入同一价格序列会按原有序列维度名称复用药材，不会生成重复药材；若药材、市场、产地或规格身份实际变化，导入仍会拒绝。

修复后验证结果：

- `/api/v1/herbs` 按配置顺序返回党参、黄芪、当归、甘草、白术、茯苓六项，公开代码分别为 `dangshen`、`huangqi`、`danggui`、`gancao`、`baizhu`、`fuling`；
- 六种药材的代表序列均返回真实最新日期、价格、筛选组合与近月趋势，其中近月趋势各有 30 或 31 个点；
- 价格单位统一为“元”，用户端统一显示两位小数，接口与 CSV 仍保留四位精度；
- 预测状态返回“预测模型正在准备中”，没有生成预测数值；
- CSV 返回 `text/csv`、下载文件名、UTF-8 BOM 和“日期、药材、市场、产地、规格、价格、价格单位”七列中文表头；
- 实际浏览器逐页检查 `/`、`/prices`、`/comparison`、`/prediction`、`/data`，导航与用户可见内容均为中文，首页预测主卡醒目，首页只有趋势卡内一组时间筛选。

该联调证明当前代码能读取现有真实采集制品并贯通导入、API 和浏览器页面，但数据库使用的是临时 SQLite，仍不能替代目标服务器上的 MySQL 8.4、Docker Compose 和资源验收。

### 部署配置单元测试

```powershell
cd ..
$env:PYTHONPATH = 'src'
python -m pytest tests/test_compose_config.py -q
```

结果：退出码 0，13 项测试通过。测试静态验证：

- MySQL 版本固定、3306 仅回环绑定、持久卷和健康检查存在；
- 密码只能来自环境变量；
- API 不映射宿主机端口，Nginx 是唯一公开 HTTP 入口；
- API 等待 MySQL 健康，Nginx 等待 API 健康；
- Nginx 保留 `/api` 路径、支持单页回退、压缩、静态缓存、API 不缓存和限流；
- `UVICORN_WORKERS` 默认值与覆盖项存在；
- 运行时镜像使用精确版本，`.dockerignore` 排除 `.env` 变体；
- Docker 先按 `requirements.lock` 安装完整生产依赖，再以无依赖解析方式安装项目，使业务源码变更不会使依赖层缓存失效；锁文件测试会解析并校验完整依赖集合、精确版本、平台条件和 PyMySQL 的 RSA 认证支持。

这些测试验证的是配置文本约束，不等于 Docker 实际解析或容器实际启动。

## 3. 本机未证明

本轮环境的权威检查结果为：

```text
DOCKER_COMMAND=missing
DOT_ENV_EXISTS=False
MYSQL_3306_LISTENERS=0
```

因此以下事项尚未在本机证明：

- `docker compose --env-file .env config --quiet`；
- API/Nginx 镜像实际构建；
- 容器内 `nginx -t`；
- MySQL、API、Nginx 三个服务的真实健康状态；
- Alembic 和 `configure-display` 对真实 MySQL 的执行结果；
- `/api/v1/herbs` 从真实服务器数据库返回六种药材；
- 页面通过 Nginx 读取真实价格；
- 容器重启后的数据持久性；
- 真实 CSV 在常用表格软件中的中文显示；
- 2 核 2GB 服务器上的内存、吞吐、响应时间和最终 worker 数。

不得把上述事项写成“已通过”。

## 4. 目标服务器自动化命令

以下命令在完成[部署手册](deployment-web-mvp.md)的备份、迁移和配置步骤后执行。

### 4.1 配置、构建与语法

```bash
docker compose --env-file .env config --quiet
COMPOSE_PARALLEL_LIMIT=1 docker compose --env-file .env build app api nginx
docker compose --env-file .env run --rm --no-deps nginx nginx -t
```

三条命令都必须退出码为 0。`nginx -t` 必须明确报告配置语法有效。

### 4.2 服务健康与真实六药材

```bash
docker compose --env-file .env up -d mysql api nginx
docker compose --env-file .env ps
curl -fsS http://127.0.0.1/healthz
curl -fsS http://127.0.0.1/api/v1/health
curl -fsS http://127.0.0.1/api/v1/herbs -o /tmp/herbs.json
jq -e '
  length == 6 and
  ([.[].name] | sort) == (["党参","黄芪","当归","甘草","白术","茯苓"] | sort)
' /tmp/herbs.json
```

`docker compose ps` 中 `mysql`、`api`、`nginx` 必须均为 `healthy`，`app` 不常驻。

继续为六个返回项逐个调用筛选接口，并从每种药材的 `primary_series_id` 调用摘要与趋势接口。至少确认每种药材有真实报价日期和价格；不能只检查数组长度。

### 4.3 单页路由刷新与 API 代理

```bash
for path in / /prices /comparison /data /prediction; do
  code="$(curl -sS -o /tmp/page.html -w '%{http_code}' "http://127.0.0.1${path}")"
  test "$code" = "200" || exit 1
  grep -q '<div id="app"></div>' /tmp/page.html || exit 1
done

curl -fsS http://127.0.0.1/api/v1/health | grep -q '服务运行正常'
```

这证明 Nginx 能回退到 Vue 入口并保留 `/api/v1` 路径。

### 4.4 响应头与缓存策略

API 不得缓存：

```bash
curl -sS -D - -o /dev/null http://127.0.0.1/api/v1/health
```

响应头应包含 `Cache-Control: no-store`。

HTML 不得长期缓存：

```bash
curl -sS -D - -o /dev/null http://127.0.0.1/index.html
```

应包含 `Cache-Control: no-store, no-cache, must-revalidate`。

抽取一个实际构建的静态资源并验证长期不可变缓存：

```bash
asset="$(curl -fsS http://127.0.0.1/ | sed -n 's/.*src="\([^"]*\.js\)".*/\1/p' | head -n 1)"
test -n "$asset"
curl -sS -D - -o /dev/null "http://127.0.0.1${asset}"
```

应包含 `Cache-Control: public, immutable` 和长期 `Expires`。

### 4.5 基础限流

限流检查会制造瞬时并发，只在维护窗口或隔离验收环境执行：

```bash
seq 1 80 | xargs -P 40 -I{} \
  curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/api/v1/health \
  | sort | uniq -c
```

应同时观察到正常响应和 `429`；随后确认正常单次请求可以恢复。若反向代理前还有 CDN 或负载均衡，应记录实际客户端 IP 传递策略再解释结果。

### 4.6 CSV

从 `/api/v1/herbs` 选择一条真实 `primary_series_id` 替换 `<series_id>`：

```bash
curl -fsS -D /tmp/prices.headers \
  -o /tmp/prices.csv \
  'http://127.0.0.1/api/v1/exports/prices.csv?series_id=<series_id>'
grep -i '^content-type: text/csv' /tmp/prices.headers
grep -i '^content-disposition: attachment;' /tmp/prices.headers
test "$(xxd -p -l 3 /tmp/prices.csv)" = "efbbbf"
head -n 2 /tmp/prices.csv
```

在实际答辩使用的表格软件中打开文件，确认中文、列顺序和“元”显示正常。还要用日期范围导出并与明细页当前筛选逐行抽查。

### 4.7 数据持久性

在允许短暂停机的验收窗口记录一条药材摘要，重启 MySQL 后再次读取：

```bash
curl -fsS 'http://127.0.0.1/api/v1/prices/summary?series_id=<series_id>' \
  -o /tmp/summary.before.json
docker compose --env-file .env restart mysql
docker compose --env-file .env ps
curl --retry 12 --retry-all-errors --retry-delay 5 -fsS \
  'http://127.0.0.1/api/v1/prices/summary?series_id=<series_id>' \
  -o /tmp/summary.after.json
cmp /tmp/summary.before.json /tmp/summary.after.json
```

重启期间 API 可能短暂返回 503；最终三个常驻服务必须恢复健康，摘要内容必须一致。

### 4.8 目标机完整测试

源代码级测试应在装有 Python 3.11+、Node.js 22 和开发依赖的构建机或 CI 执行：

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
cd web
npm ci
npx playwright install --with-deps chromium
npm run test -- --run
npm run build
npm run test:e2e
```

干净 Linux/CI 必须先安装 Playwright Chromium 及系统依赖，除非基础镜像已经明确预装并记录版本。`playwright.config.ts` 在当前 Windows 本机可回退使用固定路径的系统 Chrome；该行为不是 Linux/CI 的浏览器前提，也不能替代上述安装。生产 `app` 镜像不包含测试文件或开发依赖，不能把它当作 Python 测试镜像。无论使用目标机还是 CI，都必须记录提交 SHA、锁文件和命令输出，不能用别的提交结果替代。

## 5. 2 核 2GB 资源验收

默认以 `UVICORN_WORKERS=2` 启动，先记录空闲和常用操作后的资源：

```bash
free -h
docker stats --no-stream
docker compose --env-file .env logs --since=10m api mysql nginx
```

连续执行首页切换、趋势、市场比较、分页和 CSV 导出后再次记录。重点检查：

- API、MySQL 是否出现 OOM、重启或连接失败；
- Swap 是否持续大量换入换出；
- 常用查询是否出现明显等待；
- 磁盘与日志是否异常增长。

若内存持续紧张，将 `UVICORN_WORKERS=1` 后重建 API 容器，重做相同验收并比较。最终结论应写入服务器验收记录，本文不预设结果。后续论文性能结论应使用 JMeter 或等价工具记录并发量、响应时间、错误率和测试持续时间。

## 6. 人工业务验收清单

每项记录“通过/不通过、时间、浏览器、药材/筛选条件、截图或响应证据”。

1. 六种药材均可切换，并能从真实数据库显示对应的报价日期和价格；
2. 药材、市场、产地、规格、日期筛选只允许真实组合，日度与月度结果可切换；
3. 最高价、最低价、均价、区间涨跌、7 日和 30 日涨跌符合接口口径，缺少基准时显示“暂无足够历史数据”而不是 0%；
4. 市场对比只包含同药材、同产地、同规格和共同报价日期，不混用不同规格或不同日期；
5. 用户端不出现记录数、序列数、采集状态、质量状态、批次、路径、哈希或内部主键；
6. 所有用户可见导航、按钮、标题、图例、提示和空状态使用中文，不出现英文标签；
7. 价格只显示“元”，不出现“元/公斤”等重量单位；
8. 首页只有趋势图内的 1 月、3 月、1 年、全部时间选择，它不改变固定 7 日、30 日指标；
9. CSV 与当前筛选和日期范围一致，只有日期、药材、市场、产地、规格、价格、价格单位七列，中文显示正常；
10. 首页价格预测卡在首屏醒目，未启用时显示“预测模型正在准备中”，页面不出现伪造预测值、曲线或区间；
11. 桌面与手机宽度的五个页面均可操作、无页面级横向溢出，直接刷新 `/prices`、`/comparison`、`/data`、`/prediction` 不返回 404。

## 7. 目标服务器证据记录模板

```text
日期与时区：
提交 SHA：
Docker / Compose 版本：
docker compose config：
镜像构建：
nginx -t：
Alembic 版本：
configure-display：
mysql/api/nginx 健康状态：
六种药材及每种真实报价证据：
页面路由刷新：
响应头：
限流：
CSV/BOM/表格软件：
持久性重启：
2 核 2GB 资源快照：
UVICORN_WORKERS 最终值与理由：
人工验收 1–11：
遗留问题与负责人：
```
