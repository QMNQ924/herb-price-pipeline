# 中药材行情分析与预测平台

本项目包含两条相互独立但共享数据库的数据链路：

- 采集与入库：保存可追溯的中药材历史价格，并通过 Alembic 和导入命令维护 MySQL；
- Web MVP：面向普通用户提供党参、黄芪、当归、甘草、白术、茯苓、丹参、麦冬、川芎、白芍、黄连、金银花、板蓝根、连翘、黄芩、桔梗、苍术十七种药材的行情总览、历史趋势、市场对比、数据明细和 CSV 导出。

当前 Web MVP 不在服务器训练或调用预测模型。首页和独立页面已保留醒目的“价格预测”入口；没有已发布预测结果时，接口状态为 `preparing`，页面明确显示“预测模型正在准备中”，不生成假数据。用户端价格统一显示为“元”；来源未声明重量单位时，采集配置保留 `unit: null`，不标注或推断重量单位。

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
MySQL 8.4：十七种药材历史价格、首页展示配置与后续预测结果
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

若要让本地 API 读取 MySQL，先按[部署手册](docs/deployment-web-mvp.md)完成迁移和首页展示配置，再设置 `MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_DATABASE`、`MYSQL_USER`、`MYSQL_PASSWORD`，然后运行：

```powershell
.venv\Scripts\python -m uvicorn herb_price_pipeline.api.app:app --reload
```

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

当前历史价格的唯一来源是[中药材天地网（ZYCTD）官网](https://www.zyctd.com/)，不是药通网。其[行情页面](https://www.zyctd.com/data/price.html)对应的实际历史价格请求为 `POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice`；采集器保存该接口的原始响应，并核对药材、市场、产地、规格及来源 ID。

现有配置覆盖党参、黄芪、当归、甘草、白术、茯苓、丹参、麦冬、川芎、白芍、黄连、金银花、板蓝根、连翘、黄芩、桔梗、苍术。党参配置位于 `config/series.json`，其余十六种药材位于 `config/herbs/`；最新一批新增 `config/herbs/banlangen.json`、`lianqiao.json`、`huangqin.json`、`jiegeng.json` 和 `cangzhu.json`。正常 CLI 采集模板如下（正式批次使用的额外停止保护见[最新验收记录](docs/testing-web-mvp.md#2026-10-28-最新十七药验收)）：

```bash
herb-price collect --config config/series.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/huangqi.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/danshen.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/maidong.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/chuanxiong.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/baishao.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/huanglian.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/jinyinhua.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/banlangen.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/lianqiao.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/huangqin.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/jiegeng.json --start-year 2020 --end-year 2026
herb-price collect --config config/herbs/cangzhu.json --start-year 2020 --end-year 2026
```

每次运行使用独立 `run_id`，原始响应、标准化 CSV 和质量报告分别保存在 `data/raw/`、`data/processed/` 和 `data/reports/`。为复核保留这些被 Git 忽略的运行制品及单系列探测制品；Git 跟踪配置、覆盖记录、运行台账（含哈希）和验证记录，不提交价格原始数据。来源覆盖与正式运行记录见：

- [覆盖记录](docs/data/2026-10-15-five-herb-coverage.json)
- [运行记录](docs/data/2026-10-15-five-herb-runs.json)
- [三药材覆盖与单系列探测记录](docs/data/2026-10-24-three-herb-coverage.json)
- [三药材正式运行台账与 CSV/质量报告 SHA-256](docs/data/2026-10-24-three-herb-runs.json)
- [三药材本地 SQLite、API 与浏览器验证](docs/data/2026-10-24-three-herb-local-verification.json)
- [本批三药四市场覆盖与单系列探测记录](docs/data/2026-10-28-next-three-herb-coverage.json)
- [本批三药正式运行台账与 CSV/质量报告 SHA-256](docs/data/2026-10-28-next-three-herb-runs.json)
- [十二药本地 SQLite、API 与浏览器验证](docs/data/2026-10-28-next-three-herb-local-verification.json)
- [新增五药覆盖与规格身份记录](docs/data/2026-10-28-next-five-herb-coverage.json)
- [新增五药正式运行台账与 CSV/质量报告 SHA-256](docs/data/2026-10-28-next-five-herb-runs.json)
- [十七药本地 SQLite、API 与浏览器验证](docs/data/2026-10-28-next-five-herb-local-verification.json)

三药正式批次各含 4 个市场系列、9,964 条价格，共 29,892 条，实际报价日期为 `2020-01-01` 至 `2026-10-27`。12 个系列均缺少 `2023-01-04`，保留缺失，不填补；上述文档文件名中的 `2026-10-24` 是约定命名，不是实际采集日。

本批白芍、黄连、金银花各含 4 个市场系列、9,968 条价格，共 29,904 条；每个系列覆盖 `2020-01-01` 至 `2026-10-28` 的 2,492 个报价日，均缺少 `2023-01-04`，原样保留。

最新一批板蓝根、连翘、黄芩、苍术各含 4 个系列、9,968 条；桔梗有 3 个系列、7,476 条，荷花池没有通过身份核验的可用规格。五药合计 19 个系列、47,348 条，每系列均为 `2020-01-01` 至 `2026-10-28` 的 2,492 个报价日，缺少的 `2023-01-04` 不插值。桔梗的三条系列产地或规格不同，安国代表系列的市场对比显示真实空态；苍术仅比较内蒙光统个的安国、荷花池、玉林三市，不混入亳州“较广”。

`config/display.json` 已包含按上述顺序排列的十七项公开展示配置。真实批次入库并执行 `configure-display` 后，`HerbDisplayConfig.public_visible` 使已有公开 API 和网页显示新增药材；配置文件本身不会替目标数据库执行导入或配置。

导入前必须先执行数据库迁移；只导入已核验且配置、CSV、质量报告相互匹配的批次。本轮十七药已在本机 SQLite、FastAPI 和 Vite/Chrome 中联调；这不能推断 Docker、MySQL、Nginx 或线上部署已经通过验收，也不能把历史行数当作目标服务器已经导入成功的证据。

## 安全边界

- `.env` 不提交到版本库，生产密码只通过环境变量注入；
- 不在公网或安全组开放 3306；
- 用户端不展示采集批次、记录数、原始文件、哈希或质量报告；
- CSV 只输出公开列，并对公式前缀进行安全转义；
- 模型继续在本地训练，服务器只读取经过校验并已发布的预测结果。
