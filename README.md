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
