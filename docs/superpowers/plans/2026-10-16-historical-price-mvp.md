# 中药材历史价格查询与可视化 MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 使用现有六种药材 MySQL 真实数据，交付一个全中文、可筛选、可统计、可比较、可导出并预留价格预测入口的 Web MVP。

**Architecture:** 采用模块化单体。Nginx 提供 Vue 3 静态文件并反向代理 `/api`，FastAPI 按目录、行情、比较、首页、导出和预测模块提供只读 REST API，MySQL 继续保存价格事实并新增首页展示配置与预测结果表。采集与训练保持离线，用户请求链路不运行采集或模型训练。

**Tech Stack:** Python 3.13、FastAPI、Pydantic、SQLAlchemy 2、Alembic、MySQL 8.4、Pytest、Vue 3、TypeScript、Vite、Vue Router、Pinia、Element Plus、ECharts、Vitest、Playwright、Nginx、Docker Compose

---

## 实施前提

- 设计依据：`docs/superpowers/specs/2026-10-16-historical-price-mvp-design.md`。
- 正式执行前必须取得用户单独确认；计划获批不等于允许开始写代码。
- 开始执行时先使用 `using-git-worktrees` 创建隔离工作区。
- 每项业务改动遵循 TDD：先写失败测试，再写最小实现。
- 不修改现有采集行为，不删除或重写用户已经导入的数据。
- 所有用户可见文字必须为中文；价格只显示“元”，不显示重量单位。

## 目标文件结构

```text
herb-price-pipeline/
├─ config/display.json
├─ deploy/nginx/default.conf
├─ migrations/versions/20261016_02_web_mvp_schema.py
├─ src/herb_price_pipeline/
│  ├─ api/
│  │  ├─ __init__.py
│  │  ├─ app.py
│  │  ├─ dependencies.py
│  │  ├─ errors.py
│  │  ├─ health.py
│  │  ├─ catalog.py
│  │  ├─ pricing.py
│  │  ├─ comparison.py
│  │  ├─ dashboard.py
│  │  ├─ exports.py
│  │  └─ predictions.py
│  └─ database/display_config.py
├─ tests/
│  ├─ api/conftest.py
│  ├─ api/test_health.py
│  ├─ api/test_catalog.py
│  ├─ api/test_pricing.py
│  ├─ api/test_comparison.py
│  ├─ api/test_dashboard.py
│  ├─ api/test_exports.py
│  └─ api/test_predictions.py
├─ web/
│  ├─ package.json
│  ├─ vite.config.ts
│  ├─ tsconfig.json
│  ├─ index.html
│  ├─ Dockerfile
│  ├─ src/
│  │  ├─ main.ts
│  │  ├─ App.vue
│  │  ├─ router.ts
│  │  ├─ styles/tokens.css
│  │  ├─ api/client.ts
│  │  ├─ api/types.ts
│  │  ├─ stores/market.ts
│  │  ├─ components/AppHeader.vue
│  │  ├─ components/HerbSelector.vue
│  │  ├─ components/PredictionFeatureCard.vue
│  │  ├─ components/PriceMetricCard.vue
│  │  ├─ components/PriceTrendChart.vue
│  │  ├─ components/MarketComparison.vue
│  │  ├─ components/LoadingPanel.vue
│  │  ├─ components/EmptyPanel.vue
│  │  └─ views/
│  │     ├─ DashboardView.vue
│  │     ├─ PricesView.vue
│  │     ├─ ComparisonView.vue
│  │     ├─ DataView.vue
│  │     └─ PredictionView.vue
│  ├─ tests/
│  │  ├─ app-header.spec.ts
│  │  └─ dashboard.spec.ts
│  └─ e2e/market.spec.ts
├─ compose.yaml
├─ Dockerfile
├─ pyproject.toml
└─ README.md
```

## Task 1: 建立后端 API 应用骨架与健康检查

**Files:**
- Modify: `pyproject.toml`
- Create: `src/herb_price_pipeline/api/__init__.py`
- Create: `src/herb_price_pipeline/api/dependencies.py`
- Create: `src/herb_price_pipeline/api/errors.py`
- Create: `src/herb_price_pipeline/api/health.py`
- Create: `src/herb_price_pipeline/api/app.py`
- Create: `tests/api/__init__.py`
- Create: `tests/api/test_health.py`

- [ ] **Step 1: 增加 API 测试并确认失败**

```python
from fastapi.testclient import TestClient

from herb_price_pipeline.api.app import create_app


def test_health_endpoint_returns_chinese_ready_state() -> None:
    client = TestClient(create_app())

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "message": "服务运行正常"}
```

Run: `python -m pytest tests/api/test_health.py -v`  
Expected: FAIL，提示 `herb_price_pipeline.api` 不存在。

- [ ] **Step 2: 添加运行依赖**

在 `pyproject.toml` 的 `dependencies` 中加入：

```toml
  "fastapi>=0.115,<1",
  "uvicorn[standard]>=0.34,<1",
```

- [ ] **Step 3: 实现应用工厂、依赖和统一错误结构**

`dependencies.py` 使用 `app.state.session_factory` 注入 SQLAlchemy 会话，并在请求结束时关闭会话。`errors.py` 定义以下稳定结构：

```python
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ApiError(Exception):
    status_code: int
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def error_payload(error: ApiError) -> dict[str, object]:
    return {
        "error": {
            "code": error.code,
            "message": error.message,
            "details": error.details,
        }
    }
```

`app.py` 创建标题为“中药材行情分析与预测平台”的 FastAPI 应用，注册 `ApiError` 处理器与健康检查路由；仅当路由请求数据库时才读取数据库环境变量，确保健康检查单测不依赖 MySQL。文件末尾必须定义 `app = create_app()`，供 Uvicorn 使用。

- [ ] **Step 4: 运行测试**

Run: `python -m pytest tests/api/test_health.py tests/test_db_settings.py -v`  
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add pyproject.toml src/herb_price_pipeline/api tests/api
git commit -m "feat: add FastAPI application foundation"
```

## Task 2: 新增首页配置与预测结果数据库结构

**Files:**
- Modify: `src/herb_price_pipeline/database/models.py`
- Create: `migrations/versions/20261016_02_web_mvp_schema.py`
- Modify: `tests/test_db_models.py`
- Modify: `tests/test_migrations.py`

- [ ] **Step 1: 先扩展模型测试**

将 `herb_display_config`、`prediction_run`、`price_prediction` 加入 `EXPECTED_TABLES`，并增加以下约束测试：

```python
def test_prediction_interval_must_contain_prediction(session, seeded_series) -> None:
    run = PredictionRun(
        model_name="LSTM",
        model_version="v1",
        status="published",
        generated_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()
    session.add(
        PricePrediction(
            run_id=run.id,
            series_id=seeded_series.id,
            target_date=date(2027, 1, 1),
            predicted_price=Decimal("60"),
            lower_price=Decimal("65"),
            upper_price=Decimal("70"),
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()
```

Run: `python -m pytest tests/test_db_models.py tests/test_migrations.py -v`  
Expected: FAIL，缺少三个模型和数据表。

- [ ] **Step 2: 实现 ORM 模型**

新增：

```python
class HerbDisplayConfig(TimestampMixin, Base):
    __tablename__ = "herb_display_config"

    herb_id: Mapped[int] = mapped_column(
        ForeignKey("herb.id", ondelete="CASCADE"), primary_key=True
    )
    primary_series_id: Mapped[int] = mapped_column(
        ForeignKey("price_series.id"), unique=True, nullable=False
    )
    public_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False)


class PredictionRun(TimestampMixin, Base):
    __tablename__ = "prediction_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','published','failed')",
            name="ck_prediction_run_status",
        ),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class PricePrediction(TimestampMixin, Base):
    __tablename__ = "price_prediction"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "series_id", "target_date", name="uq_prediction_run_series_date"
        ),
        CheckConstraint("predicted_price > 0", name="ck_prediction_positive"),
        CheckConstraint("lower_price > 0", name="ck_prediction_lower_positive"),
        CheckConstraint("upper_price > 0", name="ck_prediction_upper_positive"),
        CheckConstraint("lower_price <= predicted_price", name="ck_prediction_lower_bound"),
        CheckConstraint("predicted_price <= upper_price", name="ck_prediction_upper_bound"),
    )

    id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("prediction_run.id"), nullable=False)
    series_id: Mapped[int] = mapped_column(ForeignKey("price_series.id"), nullable=False)
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    predicted_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    lower_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    upper_price: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
```

- [ ] **Step 3: 编写可升降级迁移**

迁移 `down_revision` 指向 `20261014_01`，升级顺序为 `herb_display_config`、`prediction_run`、`price_prediction`，降级时反向删除。SQLite 测试中使用与现有迁移相同的 `BIGINT_PK` 变体。

- [ ] **Step 4: 验证模型与迁移**

Run: `python -m pytest tests/test_db_models.py tests/test_migrations.py -v`  
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add src/herb_price_pipeline/database/models.py migrations/versions tests/test_db_models.py tests/test_migrations.py
git commit -m "feat: add display and prediction schema"
```

## Task 3: 配置六种药材的首页代表序列

**Files:**
- Create: `config/display.json`
- Create: `src/herb_price_pipeline/database/display_config.py`
- Modify: `src/herb_price_pipeline/db_cli.py`
- Modify: `tests/test_db_cli.py`
- Create: `tests/test_display_config.py`

- [ ] **Step 1: 写入失败测试**

测试要求配置导入幂等、拒绝不存在的序列，并验证 `herb_id` 与代表序列的药材一致。

```python
def test_apply_display_config_is_idempotent(session_factory, seeded_series) -> None:
    entries = [
        DisplayEntry(
            herb_code="dangshen",
            primary_series_code=seeded_series.series_code,
            display_order=1,
        )
    ]

    first = apply_display_config(session_factory, entries)
    second = apply_display_config(session_factory, entries)

    assert first == {"configured": 1}
    assert second == {"configured": 1}
```

Run: `python -m pytest tests/test_display_config.py tests/test_db_cli.py -v`  
Expected: FAIL，缺少配置模块与命令。

- [ ] **Step 2: 创建明确的代表序列配置**

`config/display.json` 使用以下六条已存在系列：

```json
{
  "herbs": [
    {"herb_code":"dangshen","primary_series_code":"zyctd-dangshen-anguo-gansu-zhongtiao","display_order":1},
    {"herb_code":"huangqi","primary_series_code":"zyctd-huangqi-anguo-gansu-jiazhongtongge","display_order":2},
    {"herb_code":"danggui","primary_series_code":"zyctd-danggui-bozhou-gansu-xiangzhuang","display_order":3},
    {"herb_code":"gancao","primary_series_code":"zyctd-gancao-bozhou-jiaoguang-58ding","display_order":4},
    {"herb_code":"baizhu","primary_series_code":"zyctd-baizhu-anguo-anhui-tongge","display_order":5},
    {"herb_code":"fuling","primary_series_code":"zyctd-fuling-anguo-anhui-zhongxinding","display_order":6}
  ]
}
```

`display_config.py` 定义输入类型，测试与实现统一使用该类型：

```python
@dataclass(frozen=True)
class DisplayEntry:
    herb_code: str
    primary_series_code: str
    display_order: int
```

- [ ] **Step 3: 实现配置导入命令**

新增 `herb-db configure-display --config config/display.json`。命令读取 JSON、校验药材和序列身份，以 `herb_id` 为键执行插入或更新，并输出：

```json
{"configured": 6}
```

错误输出继续沿用现有脱敏策略，不打印数据库凭据。

- [ ] **Step 4: 运行测试**

Run: `python -m pytest tests/test_display_config.py tests/test_db_cli.py -v`  
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add config/display.json src/herb_price_pipeline/database/display_config.py src/herb_price_pipeline/db_cli.py tests/test_display_config.py tests/test_db_cli.py
git commit -m "feat: configure homepage herb series"
```

## Task 4: 建立 API 测试数据与目录筛选接口

**Files:**
- Create: `tests/api/conftest.py`
- Create: `tests/api/test_catalog.py`
- Create: `src/herb_price_pipeline/api/catalog.py`
- Modify: `src/herb_price_pipeline/api/app.py`

- [ ] **Step 1: 创建固定测试数据**

在 SQLite 内存库创建两种药材、两个市场、同一产地、两个规格和三条系列；为党参的两个市场各插入三天价格，并建立 `HerbDisplayConfig`。Fixture 返回注入测试 `session_factory` 的 `TestClient`。

- [ ] **Step 2: 写目录接口失败测试**

```python
def test_filters_only_return_existing_combinations(client) -> None:
    herb_id = client.get("/api/v1/herbs").json()[0]["id"]

    response = client.get(f"/api/v1/herbs/{herb_id}/filters")

    assert response.status_code == 200
    payload = response.json()
    assert payload["markets"]
    assert payload["origins"]
    assert payload["specifications"]
    assert all(item["series_id"] for item in payload["combinations"])
```

Run: `python -m pytest tests/api/test_catalog.py -v`  
Expected: FAIL，路由不存在。

- [ ] **Step 3: 实现目录查询**

`GET /api/v1/herbs` 只返回 `public_visible=true` 的药材，按 `display_order` 排序；响应包含 `id`、`code`、`name`、`primary_series_id`。  
`GET /api/v1/herbs/{id}/filters` 联结 `PriceSeries`、`Market`、`Region`、`HerbSpecification`，只返回启用系列实际存在的组合。

- [ ] **Step 4: 覆盖不存在药材的 404**

断言错误代码为 `HERB_NOT_FOUND`，中文消息为“未找到指定药材”。

- [ ] **Step 5: 运行测试并提交**

Run: `python -m pytest tests/api/test_catalog.py -v`  
Expected: PASS。

```bash
git add src/herb_price_pipeline/api tests/api
git commit -m "feat: add herb catalog API"
```

## Task 5: 实现价格摘要、涨跌与趋势接口

**Files:**
- Create: `src/herb_price_pipeline/api/pricing.py`
- Create: `tests/api/test_pricing.py`
- Modify: `src/herb_price_pipeline/api/app.py`

- [ ] **Step 1: 为统计口径写失败测试**

至少覆盖：最新价格、7/30 日向前寻找基准、基准缺失返回 `null`、区间最高/最低/均价、少于两点涨跌为 `null`、月均值和空月份不插值。

```python
def test_monthly_trend_uses_mean_and_keeps_missing_month_absent(client, series_id) -> None:
    response = client.get(
        "/api/v1/prices/trend",
        params={"series_id": series_id, "granularity": "month"},
    )

    assert response.status_code == 200
    assert response.json()["points"] == [
        {"date": "2026-01-01", "price": "51.0000", "label": "月均价格"},
        {"date": "2026-03-01", "price": "60.0000", "label": "月均价格"},
    ]
```

Run: `python -m pytest tests/api/test_pricing.py -v`  
Expected: FAIL。

- [ ] **Step 2: 实现纯计算函数**

在 `pricing.py` 中将计算与路由分开，至少提供：

```python
def percent_change(current: Decimal, baseline: Decimal | None) -> Decimal | None:
    if baseline is None or baseline == 0:
        return None
    return ((current - baseline) / baseline * Decimal("100")).quantize(
        Decimal("0.01")
    )
```

SQL 查询始终以 `series_id` 和日期范围约束，不对多条系列聚合。为避免 SQLite 测试与 MySQL 生产逻辑分叉，月度聚合统一在读取单条序列的有序结果后使用 Python 按年月分组计算；单条序列最多约数千个日点，内存开销可控。

- [ ] **Step 3: 实现接口**

```text
GET /api/v1/prices/summary?series_id=&start_date=&end_date=
GET /api/v1/prices/trend?series_id=&start_date=&end_date=&granularity=day|month
```

响应固定包含 `currency: "CNY"`、`display_unit: "元"`。无记录返回 HTTP 200 和空点列表；不能找到系列返回 404。

- [ ] **Step 4: 运行定向与全量后端测试**

Run: `python -m pytest tests/api/test_pricing.py -v`  
Expected: PASS。  
Run: `python -m pytest -q`  
Expected: 所有现有采集和数据库测试继续通过。

- [ ] **Step 5: 提交**

```bash
git add src/herb_price_pipeline/api/pricing.py src/herb_price_pipeline/api/app.py tests/api/test_pricing.py
git commit -m "feat: add price trend and summary API"
```

## Task 6: 实现严格可比的跨市场接口

**Files:**
- Create: `src/herb_price_pipeline/api/comparison.py`
- Create: `tests/api/test_comparison.py`
- Modify: `src/herb_price_pipeline/api/app.py`

- [ ] **Step 1: 写可比性失败测试**

测试两市场同药材、同产地、同规格时返回共同最近日期；规格不同的系列绝不进入结果；没有共同日期时返回空结果和中文原因。

```python
def test_market_comparison_uses_latest_common_date(client, comparable_ids) -> None:
    response = client.get(
        "/api/v1/prices/market-comparison",
        params=comparable_ids,
    )

    payload = response.json()
    assert response.status_code == 200
    assert payload["comparison_date"] == "2026-01-02"
    assert {item["market_name"] for item in payload["markets"]} == {
        "安国药市",
        "亳州药市",
    }
```

- [ ] **Step 2: 实现共同日期查询**

先查询满足药材、产地、规格的启用系列；再选择至少两个市场同时存在数据的最大日期；最后只读取该日期的市场价格。不要使用各市场各自最新日期拼接结果。

- [ ] **Step 3: 返回价差摘要**

响应包含 `comparison_date`、`markets`、`highest_price`、`lowest_price`、`spread`、`display_unit`。无法比较时返回 `markets: []` 和 `reason: "暂无同规格跨市场数据"`。

- [ ] **Step 4: 验证并提交**

Run: `python -m pytest tests/api/test_comparison.py -v`  
Expected: PASS。

```bash
git add src/herb_price_pipeline/api/comparison.py src/herb_price_pipeline/api/app.py tests/api/test_comparison.py
git commit -m "feat: add comparable market prices API"
```

## Task 7: 实现涨跌排行与首页聚合接口

**Files:**
- Create: `src/herb_price_pipeline/api/dashboard.py`
- Create: `tests/api/test_dashboard.py`
- Modify: `src/herb_price_pipeline/api/app.py`

- [ ] **Step 1: 写首页聚合失败测试**

```python
def test_dashboard_returns_one_page_payload(client, visible_herb_id) -> None:
    response = client.get(
        "/api/v1/dashboard",
        params={"herb_id": visible_herb_id, "trend_range": "1y"},
    )

    payload = response.json()
    assert response.status_code == 200
    assert payload["herb"]["name"] == "党参"
    assert payload["prediction"]["status"] == "preparing"
    assert payload["data_as_of"] == "2026-01-03"
    assert "summary" in payload
    assert "trend" in payload
    assert "market_comparison" in payload
    assert "ranking" in payload
    assert "herb_overview" in payload
```

- [ ] **Step 2: 实现代表序列排行**

`GET /api/v1/rankings?period=7d|30d` 只遍历公开药材的 `primary_series_id`。基准缺失的药材不进入排序，响应 `missing_count` 记录数量。

- [ ] **Step 3: 实现首页聚合**

`GET /api/v1/dashboard` 调用既有目录、行情、比较与排行服务，避免复制统计公式。`trend_range` 仅接受 `1m`、`3m`、`1y`、`all`，默认 `1y`。`data_as_of` 返回当前代表序列最新业务日期，前端可显示“行情数据截至 YYYY-MM-DD”，不得返回内部导入时间。

- [ ] **Step 4: 验证并提交**

Run: `python -m pytest tests/api/test_dashboard.py tests/api/test_pricing.py tests/api/test_comparison.py -v`  
Expected: PASS。

```bash
git add src/herb_price_pipeline/api/dashboard.py src/herb_price_pipeline/api/app.py tests/api/test_dashboard.py
git commit -m "feat: add market dashboard API"
```

## Task 8: 实现价格明细、CSV 导出与预测状态

**Files:**
- Modify: `src/herb_price_pipeline/api/pricing.py`
- Create: `src/herb_price_pipeline/api/exports.py`
- Create: `src/herb_price_pipeline/api/predictions.py`
- Create: `tests/api/test_exports.py`
- Create: `tests/api/test_predictions.py`
- Create: `tests/api/test_errors.py`
- Modify: `src/herb_price_pipeline/api/app.py`

- [ ] **Step 1: 写分页与导出失败测试**

断言页码从 1 开始、默认 50、最大 200；CSV 使用 UTF-8 BOM，列顺序固定为“日期、药材、市场、产地、规格、价格、价格单位”，且筛选结果与 JSON 明细一致。

```python
def test_csv_export_is_utf8_bom_and_has_public_columns(client, series_id) -> None:
    response = client.get("/api/v1/exports/prices.csv", params={"series_id": series_id})

    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf")
    text = response.content.decode("utf-8-sig")
    assert text.splitlines()[0] == "日期,药材,市场,产地,规格,价格,价格单位"
    assert "raw_artifact" not in text
```

- [ ] **Step 2: 实现明细与安全 CSV**

`GET /api/v1/prices` 返回公开列和分页元数据。`exports.py` 使用生成器流式写出 CSV；所有文本字段若以 `=`, `+`, `-`, `@` 开头则在前面加单引号。

- [ ] **Step 3: 写预测状态失败测试**

无已发布运行时，`/api/v1/predictions/status` 和具体序列接口返回 HTTP 200、`enabled=false`、`status=preparing`。插入已发布运行与结果后，返回按目标日期排序的预测点和模型版本。

- [ ] **Step 4: 实现预测读取**

只读取最新 `status='published'` 的运行；不得返回草稿或失败运行。响应包含预测值、上下界、训练时间、生成时间、模型名称和版本。

- [ ] **Step 5: 验证数据库异常不会泄露内部信息**

使用抛出 `SQLAlchemyError` 的测试会话模拟数据库不可用，断言 API 返回 HTTP 503、错误代码 `DATABASE_UNAVAILABLE`、中文重试提示，响应正文不包含 SQL、密码、服务器路径或 Python 堆栈。实现统一数据库异常处理器，未知异常只写入服务端日志。

- [ ] **Step 6: 验证并提交**

Run: `python -m pytest tests/api/test_exports.py tests/api/test_predictions.py tests/api/test_errors.py tests/api/test_pricing.py -v`  
Expected: PASS。

```bash
git add src/herb_price_pipeline/api tests/api
git commit -m "feat: add public price export and prediction status"
```

## Task 9: 创建 Vue 3 前端工程与 API 客户端

**Files:**
- Create: `web/package.json`
- Create: `web/tsconfig.json`
- Create: `web/vite.config.ts`
- Create: `web/index.html`
- Create: `web/src/main.ts`
- Create: `web/src/App.vue`
- Create: `web/src/router.ts`
- Create: `web/src/api/client.ts`
- Create: `web/src/api/types.ts`
- Create: `web/src/stores/market.ts`
- Create: `web/src/views/DashboardView.vue`
- Create: `web/src/views/PricesView.vue`
- Create: `web/src/views/ComparisonView.vue`
- Create: `web/src/views/DataView.vue`
- Create: `web/src/views/PredictionView.vue`

- [ ] **Step 1: 初始化确定版本的前端依赖**

`package.json` 脚本必须包含 `dev`、`build`、`test`、`test:e2e`，依赖包含 Vue 3、Vue Router、Pinia、Element Plus、ECharts 和 Axios，开发依赖包含 TypeScript、Vite、Vitest、Vue Test Utils、jsdom 与 Playwright。

- [ ] **Step 2: 创建五条全中文页面路由**

```typescript
export const routes = [
  { path: '/', name: 'dashboard', component: () => import('./views/DashboardView.vue') },
  { path: '/prices', name: 'prices', component: () => import('./views/PricesView.vue') },
  { path: '/comparison', name: 'comparison', component: () => import('./views/ComparisonView.vue') },
  { path: '/data', name: 'data', component: () => import('./views/DataView.vue') },
  { path: '/prediction', name: 'prediction', component: () => import('./views/PredictionView.vue') },
]
```

同时为五个 View 创建可构建的中文初始内容，例如首页为：

```vue
<template>
  <main><h1>行情总览</h1></main>
</template>
```

其余页面分别使用“历史价格”“市场对比”“数据明细”“价格预测”标题；Task 11 和 Task 12 再以测试驱动方式替换为完整页面。

- [ ] **Step 3: 实现类型安全 API 客户端**

`client.ts` 创建 `baseURL: '/api/v1'` 的 Axios 实例，并把统一错误响应转换为中文 `ApiFailure`。`types.ts` 明确定义 `Herb`、`PricePoint`、`PriceSummary`、`MarketComparison`、`RankingItem`、`DashboardPayload`、`PredictionStatus` 和分页明细类型，不使用 `any`。

- [ ] **Step 4: 实现 Pinia 状态**

Store 保存药材列表、当前药材 ID 和加载状态；首次进入页面时加载 `/herbs` 并选择第一种公开药材。URL 中存在合法 `herb_id` 时优先恢复该选择。

- [ ] **Step 5: 安装、类型检查并提交**

Run: `cd web && npm install`  
Run: `npm run build`  
Expected: 构建成功，无 TypeScript 错误。

```bash
git add web
git commit -m "feat: scaffold Vue market application"
```

## Task 10: 实现全局视觉系统与导航外壳

**Files:**
- Create: `web/src/styles/tokens.css`
- Create: `web/src/components/AppHeader.vue`
- Create: `web/src/components/HerbSelector.vue`
- Create: `web/src/components/LoadingPanel.vue`
- Create: `web/src/components/EmptyPanel.vue`
- Create: `web/tests/app-header.spec.ts`
- Modify: `web/src/App.vue`

- [ ] **Step 1: 写导航组件测试**

验证五个中文入口“行情总览、历史价格、市场对比、价格预测、数据明细”均可见，不出现英文菜单。

- [ ] **Step 2: 固化设计令牌**

```css
:root {
  --color-canvas: #f8f6f1;
  --color-surface: #ffffff;
  --color-ink: #242321;
  --color-muted: #8a8378;
  --color-line: #e4ded5;
  --color-primary: #a94438;
  --color-primary-dark: #8f382f;
  --color-gold: #c69857;
  --color-down: #41706d;
  --radius-card: 12px;
  --shadow-card: 0 8px 24px rgba(35, 31, 26, 0.08);
}
```

全局字体优先使用系统中文字体；桌面内容最大宽度 1200px，手机宽度下导航折叠为抽屉，卡片改为单列。

- [ ] **Step 3: 实现应用外壳**

`App.vue` 只负责头部、主内容容器和 `RouterView`。内部数据量、采集状态与质量状态不得进入导航或页脚。

- [ ] **Step 4: 验证并提交**

Run: `cd web && npm run test -- --run`  
Expected: PASS。  
Run: `npm run build`  
Expected: PASS。

```bash
git add web/src
git commit -m "feat: add Chinese market UI shell"
```

## Task 11: 实现第五版首页

**Files:**
- Create: `web/src/components/PredictionFeatureCard.vue`
- Create: `web/src/components/PriceMetricCard.vue`
- Create: `web/src/components/PriceTrendChart.vue`
- Create: `web/src/components/MarketComparison.vue`
- Create: `web/src/views/DashboardView.vue`
- Create: `web/tests/dashboard.spec.ts`

- [ ] **Step 1: 写首页组件失败测试**

Mock `/dashboard`，验证预测主功能卡、四个指标、趋势时间选项、市场对比、涨跌排行和六种药材速览出现；断言不存在“记录数”“序列数”“质量状态”和可见英文单词。

- [ ] **Step 2: 实现首页数据状态**

药材变化时取消上一次请求并重新加载聚合接口。趋势时间范围只控制趋势图；7 日、30 日指标不随趋势范围变化。接口失败时保留页面结构并显示局部重试按钮。

- [ ] **Step 3: 实现预测主功能卡**

采用已确认的横向朱砂红渐变卡，文案为“价格预测”“基于历史行情分析未来价格变化趋势”。未启用时按钮显示“模型准备中”；启用时显示“查看预测”，跳转 `/prediction`。

- [ ] **Step 4: 实现 ECharts 图表**

趋势图提供“1月、3月、1年、全部”四个中文按钮；Tooltip 显示日期、价格和“元”。市场比较仅渲染 API 返回的共同日期结果；空结果显示“暂无同规格跨市场数据”。组件卸载时销毁 ECharts 实例，尺寸变化时调用 `resize()`。

- [ ] **Step 5: 验证并提交**

Run: `cd web && npm run test -- --run dashboard.spec.ts`  
Expected: PASS。  
Run: `npm run build`  
Expected: PASS。

```bash
git add web/src web/tests/dashboard.spec.ts
git commit -m "feat: build public market dashboard"
```

## Task 12: 实现历史价格、市场对比、明细与预测页面

**Files:**
- Create: `web/src/views/PricesView.vue`
- Create: `web/src/views/ComparisonView.vue`
- Create: `web/src/views/DataView.vue`
- Create: `web/src/views/PredictionView.vue`
- Create: `web/src/components/SeriesFilters.vue`
- Create: `web/src/components/PriceSummaryGrid.vue`

- [ ] **Step 1: 实现逐级筛选**

药材变化后清空市场、产地和规格；其余选项只能来自 `/herbs/{id}/filters` 的真实组合。唯一确定 `series_id` 前不请求摘要和趋势，并提示“请选择完整的市场、产地和规格”。

- [ ] **Step 2: 实现历史价格页**

支持日度/月度切换和日期范围。摘要卡显示最高价、最低价、平均价、区间涨跌；值为 `null` 时显示“暂无足够历史数据”。查询条件同步到 URL。

- [ ] **Step 3: 实现市场对比页**

只选择药材、产地和规格，由 API 返回可比市场。显示多市场折线、共同可比日期、最高最低和价差；不得提供“忽略规格”的开关。

- [ ] **Step 4: 实现明细与导出**

表格只显示日期、药材、市场、产地、规格、价格。分页参数写入 URL。导出按钮将当前筛选参数附加到 `/api/v1/exports/prices.csv`，浏览器直接下载。

- [ ] **Step 5: 实现预测页**

未启用状态显示“预测模型正在准备中”、功能说明、返回首页和查看历史价格按钮；启用状态预留 ECharts 预测线与可信区间渲染，不显示虚假预测值。

- [ ] **Step 6: 构建并提交**

Run: `cd web && npm run build`  
Expected: PASS。

```bash
git add web/src
git commit -m "feat: add price exploration pages"
```

## Task 13: 完成前端单元测试与端到端主流程

**Files:**
- Modify: `web/package.json`
- Create: `web/playwright.config.ts`
- Create: `web/e2e/market.spec.ts`
- Create: `web/tests/setup.ts`

- [ ] **Step 1: 增加页面状态测试**

覆盖加载、空数据、API 失败与重试、预测未启用、涨跌值为 `null`、页面无英文标签。

- [ ] **Step 2: 编写端到端主流程**

```typescript
test('用户可以查询价格并导出当前结果', async ({ page }) => {
  await page.goto('/')
  await page.getByText('历史价格').click()
  await page.getByLabel('选择药材').click()
  await page.getByText('党参').click()
  await page.getByText('月度').click()
  await expect(page.getByText('月均价格')).toBeVisible()
  await page.getByText('数据明细').click()
  await expect(page.getByRole('columnheader', { name: '价格' })).toBeVisible()
})
```

另外覆盖首页切换药材、无同规格比较空状态和预测占位页。

- [ ] **Step 3: 运行前端测试**

Run: `cd web && npm run test -- --run`  
Expected: PASS。  
Run: `npx playwright test`  
Expected: PASS。

- [ ] **Step 4: 提交**

```bash
git add web/package.json web/playwright.config.ts web/tests
git commit -m "test: cover public market workflows"
```

## Task 14: 完成 Docker Compose 与 Nginx 部署

**Files:**
- Modify: `Dockerfile`
- Create: `web/Dockerfile`
- Create: `deploy/nginx/default.conf`
- Modify: `compose.yaml`
- Modify: `.env.example`
- Modify: `tests/test_compose_config.py`

- [ ] **Step 1: 先写部署配置失败测试**

验证 `api` 不暴露宿主端口、`nginx` 仅暴露 `${HTTP_PORT:-80}:80`、`nginx` 依赖 API 健康检查、MySQL 继续只绑定 `127.0.0.1:3306`，并检查 Nginx 将 `/api/` 转发到 `api:8000`。

- [ ] **Step 2: 配置 API 容器**

保留现有 `app` 工具服务；新增使用同一 Python 镜像的 `api` 服务：

```yaml
api:
  build:
    context: .
  command: ["uvicorn", "herb_price_pipeline.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
  environment:
    MYSQL_HOST: mysql
    MYSQL_PORT: "3306"
    MYSQL_DATABASE: ${MYSQL_DATABASE}
    MYSQL_USER: ${MYSQL_USER}
    MYSQL_PASSWORD: ${MYSQL_PASSWORD}
    TZ: ${TZ:-Asia/Shanghai}
  depends_on:
    mysql:
      condition: service_healthy
  restart: unless-stopped
```

健康检查请求 `/api/v1/health`。若目标服务器实测两工作进程内存紧张，则以环境变量将工作进程降为 1，并在部署文档记录实测值。

- [ ] **Step 3: 构建前端 Nginx 镜像**

`web/Dockerfile` 使用 Node LTS 构建 `dist`，再复制到固定版本 Nginx Alpine 镜像。Nginx 配置包含 Vue history fallback、`/api/` 代理、静态资源缓存、gzip 和基础限流；不得缓存 API 响应。

- [ ] **Step 4: 运行配置测试与镜像构建**

Run: `python -m pytest tests/test_compose_config.py -v`  
Expected: PASS。  
Run: `docker compose --env-file .env config --quiet`  
Expected: exit code 0。  
Run: `docker compose build api nginx`  
Expected: 两个镜像构建成功。

- [ ] **Step 5: 提交**

```bash
git add Dockerfile web/Dockerfile deploy/nginx/default.conf compose.yaml .env.example tests/test_compose_config.py
git commit -m "feat: deploy market web application"
```

## Task 15: 完成真实数据验证、文档与最终验收

**Files:**
- Modify: `README.md`
- Create: `docs/deployment-web-mvp.md`
- Create: `docs/api-web-mvp.md`
- Create: `docs/testing-web-mvp.md`

- [ ] **Step 1: 写部署步骤**

文档必须给出以下真实顺序：备份数据库、拉取代码、构建镜像、运行 Alembic、执行 `configure-display`、启动 API 与 Nginx、检查健康状态、回滚。不得把数据库导入和迁移顺序写反。

- [ ] **Step 2: 写接口与统计口径说明**

记录每个公开接口、查询参数、示例响应、涨跌公式、月均规则、共同可比日期规则、价格单位“元”和预测未启用响应。

- [ ] **Step 3: 使用真实六药材数据库验证**

```bash
docker compose run --rm app python -m alembic upgrade head
docker compose run --rm app herb-db configure-display --config config/display.json
docker compose up -d mysql api nginx
docker compose ps
curl -fsS http://127.0.0.1/api/v1/health
curl -fsS http://127.0.0.1/api/v1/herbs
```

Expected: 三个常驻服务健康；药材接口返回六种公开药材；浏览器能加载首页真实价格。

- [ ] **Step 4: 运行完整自动化验证**

```bash
python -m pytest -q
cd web
npm run test -- --run
npm run build
npx playwright test
cd ..
docker compose --env-file .env config --quiet
```

Expected: 全部命令 exit code 0。

- [ ] **Step 5: 执行人工验收清单**

- 首页无记录数、序列数、采集状态和质量状态；
- 首页价格预测卡位于首屏且醒目；
- 网站无用户可见英文标签；
- 六种药材都能切换；
- 价格只显示“元”；
- 1 月、3 月、1 年、全部只控制趋势图；
- 不同规格不会被放入同一市场比较；
- CSV 只含公开列并匹配当前筛选；
- 手机宽度不出现横向页面溢出；
- 预测未启用时不显示虚假结果。

- [ ] **Step 6: 更新 README 并提交**

```bash
git add README.md docs/deployment-web-mvp.md docs/api-web-mvp.md docs/testing-web-mvp.md
git commit -m "docs: document market web MVP"
```

## Task 16: 完成前最终复核

**Files:**
- Review: all changed files

- [ ] **Step 1: 检查工作区与提交历史**

Run: `git status --short`  
Expected: 无未提交文件。  
Run: `git log --oneline --decorate -15`  
Expected: 每个任务拥有独立、可理解的提交。

- [ ] **Step 2: 检查设计覆盖**

逐项对照 `docs/superpowers/specs/2026-10-16-historical-price-mvp-design.md` 的 11 条验收标准，记录对应测试或人工验证证据。

- [ ] **Step 3: 运行完成前验证**

重新运行 Task 15 的全部命令，并保存最终输出摘要。任何命令失败都必须先修复并重跑，不得在失败状态下宣布完成。

- [ ] **Step 4: 请求代码审查**

使用 `requesting-code-review` 技能检查实现是否符合设计、是否泄露内部数据、统计口径是否一致、部署是否适配 2 核 2GB。

- [ ] **Step 5: 提供交付选择**

全部验证通过后使用 `finishing-a-development-branch` 技能，让用户选择合并、创建 PR、保留分支或清理工作区。
