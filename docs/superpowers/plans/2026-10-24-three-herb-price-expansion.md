# Three-Herb Price Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为丹参、麦冬、川芎建立可追溯的药通网 2020—2026 历史价格批次，导入本地临时数据库，并通过九味药材公开 API 与现有网页完成真实数据验收。

**Architecture:** 复用现有无凭证药通网采集器、质量报告和幂等导入器；三种药材分别使用独立配置、试采目录、正式 `run_id` 和运行 ledger。历史价格 MVP 已通过提交 `5675f54` 合入 `master`，因此采集、导入、FastAPI 和 Vue 验证都在同一已集成工作区完成；旧六味制品只读复用，新三味制品使用新的运行目录，不覆盖旧批次。

**Tech Stack:** Python 3.11+、pytest、httpx、SQLAlchemy、SQLite（本地真实链路验收）、FastAPI、Vue 3、Vitest、Playwright、JSON、PowerShell。

---

## 文件与职责

- `config/herbs/danshen.json`：丹参正式价格序列身份与请求参数。
- `config/herbs/maidong.json`：麦冬正式价格序列身份与请求参数。
- `config/herbs/chuanxiong.json`：川芎正式价格序列身份与请求参数。
- `docs/data/2026-10-24-three-herb-coverage.json`：三种药材在四大药市的公开来源证据和启用决定。
- `docs/data/2026-10-24-three-herb-runs.json`：三个验收通过的正式批次 ledger。
- `docs/data/2026-10-24-three-herb-local-verification.json`：九味药材本地导入、幂等、API 和浏览器验收结果。
- `tests/test_herb_configs.py`：八份 `config/herbs/*.json`、两份覆盖记录和全局 `series_id` 唯一性契约。
- `tests/test_three_herb_runs.py`：三药材正式批次 ledger 的静态契约。
- `config/display.json`：九味药材公开代码、代表序列和显示顺序。
- `tests/test_display_config.py`：现有六味配置不变、新三味代表序列来自正式配置的契约。
- `web/src/views/DashboardView.vue`：把硬编码数量标题改为“中药材行情概览”。
- `web/tests/dashboard.spec.ts`：九味药材首页单元测试。
- `web/e2e/market.spec.ts`：九味药材选择和既有五条公开页面浏览器回归。
- `README.md`、`docs/testing-web-mvp.md`：新配置、批次和本地验证证据。

## 执行边界

- 不使用 Cookie、Token、登录状态、验证码绕过或未授权账号。
- 不并行采集三个药材；相邻系列继续使用现有至少 3 秒间隔。
- `429`、访问阻断或验证码出现时停止当前批次，不连续重试。
- 来源未明确单位时保持 `unit=null`，不推断重量单位。
- 不删除或改写旧六味药材批次。
- 本计划只证明本地 SQLite、API 和浏览器链路，不执行服务器 MySQL 或线上部署。

### Task 1: 确认已集成主工作区基线

**Files:**
- Work in: `D:/毕设/herb-price-pipeline` (`master`)

- [ ] **Step 1: 使用工作树技能检查执行环境**

调用 `using-git-worktrees` 技能并检查当前工作区。历史价格 MVP 已在 `master`，不再引用已归档的 `historical-price-mvp` 工作树：

```powershell
git -C D:\毕设\herb-price-pipeline status --short
git -C D:\毕设\herb-price-pipeline worktree list --porcelain
git -C D:\毕设\herb-price-pipeline log --oneline --decorate -6
Test-Path D:\毕设\herb-price-pipeline\src\herb_price_pipeline\api\app.py
Test-Path D:\毕设\herb-price-pipeline\web\src\views\DashboardView.vue
git -C D:\毕设\herb-price-pipeline rev-parse HEAD | Set-Content -Encoding ascii D:\毕设\herb-price-pipeline\.superpowers\three-herb-base.txt
```

Expected: 当前工作区除本计划执行产生的预期修改外保持干净；日志包含 `5675f54 merge: historical price MVP`；两个 `Test-Path` 均为 `True`；基线提交写入被忽略的 `.superpowers/three-herb-base.txt`。若出现用户修改，停止并先向用户报告，不覆盖修改。

- [ ] **Step 2: 运行变更前基线测试**

```powershell
$env:PYTHONPATH = 'src'
.venv\Scripts\python -m pytest tests/test_herb_configs.py tests/test_display_config.py tests/api/test_catalog.py -v
Push-Location web
npm run test -- --run tests/dashboard.spec.ts
Pop-Location
```

Expected: 后端与前端聚焦测试全部通过。若失败，先使用 `systematic-debugging` 技能确认是环境问题还是已有回归，不在本任务中掩盖基线失败。

### Task 2: 用测试锁定三药材配置与覆盖记录契约

**Files:**
- Modify: `tests/test_herb_configs.py`
- Create later in this task: `config/herbs/danshen.json`
- Create later in this task: `config/herbs/maidong.json`
- Create later in this task: `config/herbs/chuanxiong.json`
- Create later in this task: `docs/data/2026-10-24-three-herb-coverage.json`

- [ ] **Step 1: 重构现有五药材测试并加入三药材失败契约**

保留现有五药材断言，增加以下常量和分组验证；不要删除对旧覆盖记录的检查：

```python
FIVE_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-15-five-herb-coverage.json"
)
THREE_HERB_COVERAGE_PATH = (
    ROOT / "docs" / "data" / "2026-10-24-three-herb-coverage.json"
)
FIVE_HERBS = {
    "huangqi.json": "黄芪",
    "danggui.json": "当归",
    "gancao.json": "甘草",
    "baizhu.json": "白术",
    "fuling.json": "茯苓",
}
THREE_HERBS = {
    "danshen.json": "丹参",
    "maidong.json": "麦冬",
    "chuanxiong.json": "川芎",
}
EXPECTED = {**FIVE_HERBS, **THREE_HERBS}
```

把单个测试拆为共享函数与两个入口：

```python
def _assert_group(
    expected: dict[str, str],
    coverage_path: Path,
    all_series_ids: set[str],
) -> None:
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    assert coverage["source"] == "https://www.zyctd.com/"
    assert set(coverage["markets"]) == MARKETS
    assert set(coverage["herbs"]) == set(expected.values())

    for filename, herb in expected.items():
        config_path = CONFIG_DIR / filename
        series = load_series(config_path)
        series_ids = [item.series_id for item in series]
        assert series
        assert all(item.herb == herb for item in series)
        assert {item.market for item in series} <= MARKETS
        assert all(item.unit is None for item in series)
        assert len(series_ids) == len(set(series_ids))
        assert all_series_ids.isdisjoint(series_ids)
        all_series_ids.update(series_ids)

        herb_coverage = coverage["herbs"][herb]
        assert herb_coverage["config"] == f"config/herbs/{filename}"
        assert set(herb_coverage["coverage"]) == MARKETS
        config_ids_by_market: dict[str, set[str]] = {}
        for item in series:
            config_ids_by_market.setdefault(item.market, set()).add(item.series_id)

        covered_ids: set[str] = set()
        for market in MARKETS:
            decision = herb_coverage["coverage"][market]
            assert decision["status"] in {"available", "unavailable"}
            assert isinstance(decision["evidence"], str)
            assert decision["evidence"].strip()
            assert isinstance(decision["series_ids"], list)
            market_ids = set(decision["series_ids"])
            if decision["status"] == "available":
                assert market_ids
                assert market_ids <= config_ids_by_market.get(market, set())
            else:
                assert not market_ids
            covered_ids.update(market_ids)
        assert covered_ids == set(series_ids)


def test_all_herb_configs_are_expected() -> None:
    assert {path.name for path in CONFIG_DIR.glob("*.json")} == set(EXPECTED)


def test_five_herb_configs_match_verified_coverage_manifest() -> None:
    ids = {item.series_id for item in load_series(ROOT / "config" / "series.json")}
    _assert_group(FIVE_HERBS, FIVE_HERB_COVERAGE_PATH, ids)


def test_three_herb_configs_match_verified_coverage_manifest() -> None:
    ids = {item.series_id for item in load_series(ROOT / "config" / "series.json")}
    _assert_group(FIVE_HERBS, FIVE_HERB_COVERAGE_PATH, ids)
    _assert_group(THREE_HERBS, THREE_HERB_COVERAGE_PATH, ids)
```

- [ ] **Step 2: 运行测试并确认缺少三药材文件**

```powershell
.venv\Scripts\python -m pytest tests/test_herb_configs.py -v
```

Expected: FAIL，原因只应是新增三个配置或新覆盖记录尚不存在；旧五药材检查继续通过。

- [ ] **Step 3: 从公开页面发现三种药材身份**

逐药材、逐市场检查药通网公开价格页及其公开请求。记录页面展示文本与响应字段中的：

```text
tcmId, productId, areaId, mId, mbsId,
MName, MArea, MSpec, MBID, MID
```

市场固定为：

```text
安国药市 areaId=130699
亳州药市 areaId=341699
荷花池药市 areaId=510199
玉林药市 areaId=450999
```

先在 `data/probes/<herb>/config/representative.json` 为每种药材保存一条身份完整的临时代表序列。该目录已被忽略；不得把浏览器 Cookie、请求 Token、完整浏览器配置或账号数据写入文件。

- [ ] **Step 4: 每种药材执行一条 2026 年代表序列试采**

按顺序运行，不并行：

```powershell
.venv\Scripts\python -m herb_price_pipeline.cli collect --config data/probes/danshen/config/representative.json --data-root data/probes/danshen/representative --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config data/probes/maidong/config/representative.json --data-root data/probes/maidong/representative --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config data/probes/chuanxiong/config/representative.json --data-root data/probes/chuanxiong/representative --start-year 2026 --end-year 2026
```

Expected for each: exit code 0、`successful_series=1`、`failed_series=0`、记录数大于 0，且响应身份与临时配置完全一致。

- [ ] **Step 5: 创建正式配置和覆盖记录**

使用已验证的来源值创建三个正式配置。每个 `series_id` 使用：

```text
zyctd-<herb-code>-<market-code>-<origin-code>-<specification-code>
```

其中药材代码固定为 `danshen`、`maidong`、`chuanxiong`；市场代码固定为 `anguo`、`bozhou`、`hehuachi`、`yulin`。产地和规格代码按来源中文文本稳定转写，不合并不同产地或规格。

创建 `docs/data/2026-10-24-three-herb-coverage.json`，顶层键为 `checked_at`、`source`、`markets`、`herbs`。每个药材必须包含四个市场；启用项记录实际 `series_ids` 和公开证据，停用项使用空数组并说明“来源未提供”或“身份不完整”的具体字段。

- [ ] **Step 6: 运行配置契约和加载器测试**

```powershell
.venv\Scripts\python -m pytest tests/test_herb_configs.py tests/test_config.py -v
rg -n 'cookie|authorization|token|"(productId|areaId|mId|mbsId)": 1\b|来源中的|占位' config/herbs docs/data/2026-10-24-three-herb-coverage.json
```

Expected: pytest 全部通过；`rg` 无匹配。

- [ ] **Step 7: 提交已验证配置与覆盖证据**

```powershell
git add tests/test_herb_configs.py config/herbs/danshen.json config/herbs/maidong.json config/herbs/chuanxiong.json docs/data/2026-10-24-three-herb-coverage.json
git commit -m "feat: add verified three herb price configs"
```

### Task 3: 对全部候选序列执行低频试采

**Files:**
- Inspect: `data/probes/danshen/`
- Inspect: `data/probes/maidong/`
- Inspect: `data/probes/chuanxiong/`
- Modify only if source proves a mismatch: three configs and coverage record from Task 2

- [ ] **Step 1: 逐药材运行完整 2026 年试采**

```powershell
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/danshen.json --data-root data/probes/danshen/all-series --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/maidong.json --data-root data/probes/maidong/all-series --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/chuanxiong.json --data-root data/probes/chuanxiong/all-series --start-year 2026 --end-year 2026
```

Expected: 三条命令分别退出 0；每个配置中的系列都成功。若出现 `429`、`AccessBlocked` 或验证码，停止本任务，不运行后续药材。

- [ ] **Step 2: 汇总全部试采质量报告**

```powershell
Get-ChildItem data/probes -Recurse -Filter quality.json | ForEach-Object {
  $report = Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
  [pscustomobject]@{
    Report = $_.FullName
    Requested = $report.requested_series
    Successful = $report.successful_series
    Failed = $report.failed_series
    Skipped = $report.skipped_series
    Rows = ($report.series | Measure-Object -Property record_count -Sum).Sum
  }
} | Format-Table -AutoSize
```

Expected: 三个 `all-series` 报告均满足 `Requested == Successful`、`Failed == 0`、`Skipped == 0`、`Rows > 0`。

- [ ] **Step 3: 只按来源证据修正身份差异**

若解析器报告药材、市场、产地、规格或 ID 不一致，回到公开页面和原始响应重新核实。只在公开证据证明替代值时修改配置和对应覆盖说明；不得放宽解析器身份校验。

- [ ] **Step 4: 运行采集相关回归测试并提交必要修正**

```powershell
.venv\Scripts\python -m pytest tests/test_herb_configs.py tests/test_client.py tests/test_parser.py tests/test_quality.py tests/test_runner.py tests/test_storage.py -v
git status --short
```

Expected: 全部通过。若配置或证据发生修正：

```powershell
git add config/herbs docs/data/2026-10-24-three-herb-coverage.json
git commit -m "fix: align three herb identities with probes"
```

没有修正时跳过提交。

### Task 4: 生成并审计三个正式 2020—2026 批次

**Files:**
- Create ignored runtime data: `data/raw/<date>/<run_id>/*.json`
- Create ignored runtime data: `data/processed/<run_id>/prices.csv`
- Create ignored runtime data: `data/reports/<run_id>/quality.json`
- Create: `docs/data/2026-10-24-three-herb-runs.json`
- Create: `tests/test_three_herb_runs.py`

- [ ] **Step 1: 逐药材执行正式采集**

```powershell
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/danshen.json --start-year 2020 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/maidong.json --start-year 2020 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/chuanxiong.json --start-year 2020 --end-year 2026
```

Expected: 三个不同 `run_id`，每条命令退出 0。保存命令输出，不把试采 `run_id` 写入正式 ledger。

- [ ] **Step 2: 为 ledger 写失败测试**

创建 `tests/test_three_herb_runs.py`：

```python
import json
import re
from pathlib import Path


ROOT = Path(__file__).parents[1]
LEDGER = ROOT / "docs" / "data" / "2026-10-24-three-herb-runs.json"
EXPECTED = {
    "丹参": "config/herbs/danshen.json",
    "麦冬": "config/herbs/maidong.json",
    "川芎": "config/herbs/chuanxiong.json",
}
RUN_ID = re.compile(r"^\d{8}T\d{12}Z$")


def test_three_herb_run_ledger_records_accepted_formal_runs() -> None:
    document = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert document["period"] == {"start_year": 2020, "end_year": 2026}
    assert set(document["runs"]) == set(EXPECTED)
    seen_run_ids: set[str] = set()
    for herb, config in EXPECTED.items():
        run = document["runs"][herb]
        assert run["config"] == config
        assert RUN_ID.fullmatch(run["run_id"])
        assert run["run_id"] not in seen_run_ids
        seen_run_ids.add(run["run_id"])
        assert isinstance(run["series_count"], int) and run["series_count"] > 0
        assert isinstance(run["record_count"], int) and run["record_count"] > 0
```

- [ ] **Step 3: 运行测试并确认 ledger 尚不存在**

```powershell
.venv\Scripts\python -m pytest tests/test_three_herb_runs.py -v
```

Expected: FAIL，原因是 `2026-10-24-three-herb-runs.json` 不存在。

- [ ] **Step 4: 用正式质量报告的真实值创建 ledger**

创建 `docs/data/2026-10-24-three-herb-runs.json`。只写入三个正式命令返回的 `run_id`；`series_count` 使用对应报告的 `successful_series`，`record_count` 使用对应 `series[].record_count` 之和。

- [ ] **Step 5: 校验报告、CSV、日期唯一性和原始哈希**

对 ledger 中三个 `run_id` 执行：

```powershell
$ledger = Get-Content -Raw docs/data/2026-10-24-three-herb-runs.json | ConvertFrom-Json
foreach ($entry in $ledger.runs.PSObject.Properties) {
  $run = $entry.Value
  $reportPath = "data/reports/$($run.run_id)/quality.json"
  $csvPath = "data/processed/$($run.run_id)/prices.csv"
  $report = Get-Content -Raw -LiteralPath $reportPath | ConvertFrom-Json
  $rows = Import-Csv -LiteralPath $csvPath
  if ($report.requested_series -ne $report.successful_series -or $report.failed_series -ne 0 -or $report.skipped_series -ne 0) { throw "批次质量失败: $($entry.Name)" }
  if (($rows | Group-Object series_id,quote_date | Where-Object Count -gt 1).Count -ne 0) { throw "重复日期: $($entry.Name)" }
  foreach ($row in $rows) {
    $raw = Join-Path (Get-Location) $row.raw_path
    if (-not (Test-Path -LiteralPath $raw)) { throw "缺少原始文件: $raw" }
    $hash = (Get-FileHash -LiteralPath $raw -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $row.raw_sha256.ToLowerInvariant()) { throw "哈希不一致: $raw" }
  }
}
```

Expected: 无异常；缺失日期和长间隔保留在报告中，不插值。

- [ ] **Step 6: 运行 ledger 测试并提交**

```powershell
.venv\Scripts\python -m pytest tests/test_three_herb_runs.py tests/test_herb_configs.py -v
git add tests/test_three_herb_runs.py docs/data/2026-10-24-three-herb-runs.json
git commit -m "docs: record accepted three herb runs"
```

### Task 5: 扩展九味药材公开配置并修正首页数量文案

**Files:**
- Modify: `config/display.json`
- Modify: `tests/test_display_config.py`
- Modify: `web/src/views/DashboardView.vue`
- Modify: `web/tests/dashboard.spec.ts`
- Modify: `web/e2e/market.spec.ts`

- [ ] **Step 1: 为公开配置加入失败契约**

保留 `EXPECTED_DISPLAY_CONFIG` 中现有六项不变。把仓库配置测试改为先断言前六项，再验证后三项：

```python
def test_repository_display_config_has_expected_entries_in_order() -> None:
    root = Path(__file__).parents[1]
    document = json.loads((root / "config" / "display.json").read_text(encoding="utf-8"))
    assert document["herbs"][:6] == EXPECTED_DISPLAY_CONFIG

    new_entries = document["herbs"][6:]
    assert [entry["herb_code"] for entry in new_entries] == [
        "danshen",
        "maidong",
        "chuanxiong",
    ]
    assert [entry["display_order"] for entry in new_entries] == [7, 8, 9]

    config_by_code = {
        "danshen": root / "config" / "herbs" / "danshen.json",
        "maidong": root / "config" / "herbs" / "maidong.json",
        "chuanxiong": root / "config" / "herbs" / "chuanxiong.json",
    }
    market_rank = {"安国药市": 0, "亳州药市": 1, "荷花池药市": 2, "玉林药市": 3}
    for entry in new_entries:
        series = load_series(config_by_code[entry["herb_code"]])
        expected_primary = min(
            series,
            key=lambda item: (market_rank[item.market], item.series_id),
        )
        assert entry["primary_series_code"] == expected_primary.series_id
```

在文件顶部增加：

```python
from herb_price_pipeline.config import load_series
```

- [ ] **Step 2: 运行公开配置测试并确认只有三项缺失**

```powershell
.venv\Scripts\python -m pytest tests/test_display_config.py::test_repository_display_config_has_expected_entries_in_order -v
```

Expected: FAIL，因为 `config/display.json` 仍只有六项。

- [ ] **Step 3: 按确定性规则扩展 `config/display.json`**

对丹参、麦冬、川芎分别选择市场优先级“安国、亳州、荷花池、玉林”中第一个可用市场，再选择该市场按 `series_id` 排序的第一条序列。追加公开代码 `danshen`、`maidong`、`chuanxiong`，显示顺序为 7、8、9。

- [ ] **Step 4: 先把前端测试夹具扩展为九味药材**

在 `web/tests/dashboard.spec.ts` 和 `web/e2e/market.spec.ts` 的 `herbs` 数组末尾加入：

```typescript
{ id: 7, code: 'danshen', name: '丹参', primary_series_id: 701 },
{ id: 8, code: 'maidong', name: '麦冬', primary_series_id: 801 },
{ id: 9, code: 'chuanxiong', name: '川芎', primary_series_id: 901 },
```

把首页测试名称中的“六种药材”改为“九种药材”，把该文件内所有“六种药材行情概览”断言改为“中药材行情概览”，卡片名称断言追加丹参、麦冬、川芎。先运行：

```powershell
Push-Location web
npm run test -- --run tests/dashboard.spec.ts
Pop-Location
```

Expected: FAIL，页面仍显示“六种药材行情概览”。

- [ ] **Step 5: 修正唯一一处硬编码标题**

在 `web/src/views/DashboardView.vue` 中把：

```vue
<h2 id="overview-title">六种药材行情概览</h2>
```

改为：

```vue
<h2 id="overview-title">中药材行情概览</h2>
```

在 `web/e2e/market.spec.ts` 的主流程中，首页加载后增加：

```typescript
await page.getByLabel('选择药材').selectOption('8')
await expect(page.getByText('麦冬行情概览')).toBeVisible()
```

随后保留原有切换到黄芪的步骤，证明九味列表不会破坏后续流程。

- [ ] **Step 6: 运行公开配置和前端测试**

```powershell
.venv\Scripts\python -m pytest tests/test_display_config.py tests/test_db_importer.py tests/api/test_catalog.py -v
Push-Location web
npm run test -- --run tests/dashboard.spec.ts
npm run test:e2e
Pop-Location
rg -n '六种药材行情概览' web/src web/tests web/e2e
```

Expected: 测试全部通过，`rg` 无匹配；五条公开页面在 375px 宽度下仍无页面级横向溢出。

- [ ] **Step 7: 提交公开配置和最小前端文案修正**

```powershell
git add config/display.json tests/test_display_config.py web/src/views/DashboardView.vue web/tests/dashboard.spec.ts web/e2e/market.spec.ts
git commit -m "feat: expose three herbs in public catalog"
```

### Task 6: 运行全量自动化和制品审计

**Files:**
- No source changes expected

- [ ] **Step 1: 运行完整后端测试**

```powershell
$env:PYTHONPATH = 'src'
.venv\Scripts\python -m pytest -v
```

Expected: 全部通过；记录实际通过数量，不沿用旧基线数字。

- [ ] **Step 2: 运行完整前端验证**

```powershell
Push-Location web
npm run test -- --run
npm run build
npm run test:e2e
npm audit --audit-level=high
npm audit --omit=dev --audit-level=high
Pop-Location
```

Expected: Vitest、类型检查、Vite 构建和 Playwright 全部退出 0；两次高危审计退出 0。

- [ ] **Step 3: 检查正式文件没有敏感信息或未决值**

```powershell
rg -n 'TODO|TBD|FIXME|来源中的|占位' config/herbs docs/data/2026-10-24-three-herb-coverage.json docs/data/2026-10-24-three-herb-runs.json
rg -n -i '"(cookie|authorization|token|password)"\s*:' config/herbs docs/data/2026-10-24-three-herb-coverage.json docs/data/2026-10-24-three-herb-runs.json
git status --short
```

Expected: 两次 `rg` 均无匹配；Git 只显示本计划预期的文档更新（如尚未提交）。

### Task 7: 用真实九味数据完成本地 SQLite、API 与幂等验证

**Files:**
- Create ignored temporary file: `.superpowers/verify_three_herb_local.py`
- Create ignored temporary database: `.superpowers/three-herb-integration.sqlite3`
- Create: `docs/data/2026-10-24-three-herb-local-verification.json`

- [ ] **Step 1: 确认旧六味与新三味制品位置**

旧六味与新三味制品都位于当前项目的 `data`，但使用互不相同的 `run_id`。执行：

```powershell
Test-Path D:\毕设\herb-price-pipeline\data\processed\20261014T104104891034Z\prices.csv
Test-Path D:\毕设\herb-price-pipeline\docs\data\2026-10-15-five-herb-runs.json
Test-Path .\docs\data\2026-10-24-three-herb-runs.json
```

Expected: 三项均为 `True`。若旧制品已移动，先定位并验证原始路径、数量和哈希，不重新抓取旧六味数据。

- [ ] **Step 2: 创建一次性真实数据验证程序**

使用 `apply_patch` 创建 `.superpowers/verify_three_herb_local.py`，完整内容如下：

```python
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select

from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.database.display_config import DisplayEntry, apply_display_config
from herb_price_pipeline.database.importer import import_collection_run
from herb_price_pipeline.database.models import (
    Base,
    Herb,
    PriceObservation,
    PriceRevision,
    PriceSeries,
)
from herb_price_pipeline.database.session import create_session_factory


CURRENT_ROOT = Path.cwd().resolve()
if not (CURRENT_ROOT / "src" / "herb_price_pipeline" / "api" / "app.py").is_file():
    raise RuntimeError("run from the integrated herb-price-pipeline root")
BASE_ROOT = CURRENT_ROOT
TEMP_DIR = CURRENT_ROOT / ".superpowers"
TEMP_DIR.mkdir(exist_ok=True)
DATABASE_PATH = TEMP_DIR / "three-herb-integration.sqlite3"
if DATABASE_PATH.exists():
    DATABASE_PATH.unlink()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def artifact_paths(root: Path, run_id: str) -> tuple[Path, Path]:
    return (
        root / "data" / "processed" / run_id / "prices.csv",
        root / "data" / "reports" / run_id / "quality.json",
    )


five_herb_ledger = read_json(
    BASE_ROOT / "docs" / "data" / "2026-10-15-five-herb-runs.json"
)
three_herb_ledger = read_json(
    CURRENT_ROOT / "docs" / "data" / "2026-10-24-three-herb-runs.json"
)

legacy_runs = [
    ("党参", BASE_ROOT / "config" / "series.json", "20261014T104104891034Z")
]
for herb, item in five_herb_ledger["runs"].items():
    legacy_runs.append((herb, BASE_ROOT / item["config"], item["run_id"]))

new_runs = [
    (herb, CURRENT_ROOT / item["config"], item["run_id"])
    for herb, item in three_herb_ledger["runs"].items()
]

engine = create_engine(
    f"sqlite+pysqlite:///{DATABASE_PATH.as_posix()}",
    connect_args={"check_same_thread": False},
)
Base.metadata.create_all(engine)
session_factory = create_session_factory(engine)

first_imports: dict[str, dict] = {}
for herb, config_path, run_id in legacy_runs:
    csv_path, report_path = artifact_paths(BASE_ROOT, run_id)
    first_imports[herb] = asdict(
        import_collection_run(
            session_factory,
            config_path,
            csv_path,
            report_path,
            BASE_ROOT,
        )
    )

for herb, config_path, run_id in new_runs:
    csv_path, report_path = artifact_paths(CURRENT_ROOT, run_id)
    first_imports[herb] = asdict(
        import_collection_run(
            session_factory,
            config_path,
            csv_path,
            report_path,
            CURRENT_ROOT,
        )
    )

reimports: dict[str, dict] = {}
for herb, config_path, run_id in new_runs:
    csv_path, report_path = artifact_paths(CURRENT_ROOT, run_id)
    summary = import_collection_run(
        session_factory,
        config_path,
        csv_path,
        report_path,
        CURRENT_ROOT,
    )
    if summary.inserted_observations != 0 or summary.revised_observations != 0:
        raise AssertionError(f"non-idempotent reimport: {herb}")
    reimports[herb] = asdict(summary)

display_document = read_json(CURRENT_ROOT / "config" / "display.json")
display_result = apply_display_config(
    session_factory,
    [DisplayEntry(**entry) for entry in display_document["herbs"]],
)

expected_names = [
    "党参",
    "黄芪",
    "当归",
    "甘草",
    "白术",
    "茯苓",
    "丹参",
    "麦冬",
    "川芎",
]
api_checks: dict[str, dict] = {}
with TestClient(create_app(session_factory)) as client:
    catalog_response = client.get("/api/v1/herbs")
    catalog_response.raise_for_status()
    catalog = catalog_response.json()
    if [item["name"] for item in catalog] != expected_names:
        raise AssertionError("unexpected public herb order")

    for herb_name in ("丹参", "麦冬", "川芎"):
        herb = next(item for item in catalog if item["name"] == herb_name)
        filters_response = client.get(f"/api/v1/herbs/{herb['id']}/filters")
        filters_response.raise_for_status()
        filters = filters_response.json()
        if not filters["combinations"]:
            raise AssertionError(f"empty filters: {herb_name}")

        trend_response = client.get(
            "/api/v1/prices/trend",
            params={
                "series_id": herb["primary_series_id"],
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "granularity": "day",
            },
        )
        trend_response.raise_for_status()
        trend = trend_response.json()
        if not trend["points"]:
            raise AssertionError(f"empty 2026 trend: {herb_name}")
        api_checks[herb_name] = {
            "public_code": herb["code"],
            "primary_series_id": herb["primary_series_id"],
            "filter_combinations": len(filters["combinations"]),
            "trend_points_2026": len(trend["points"]),
        }

with session_factory() as session:
    totals = {
        "herbs": session.scalar(select(func.count()).select_from(Herb)),
        "series": session.scalar(select(func.count()).select_from(PriceSeries)),
        "observations": session.scalar(
            select(func.count()).select_from(PriceObservation)
        ),
        "revisions": session.scalar(select(func.count()).select_from(PriceRevision)),
    }

verification = {
    "scope": "local_sqlite_api",
    "display": display_result,
    "totals": totals,
    "new_first_imports": {
        herb: first_imports[herb] for herb in ("丹参", "麦冬", "川芎")
    },
    "new_reimports": reimports,
    "api": {
        "catalog_names": expected_names,
        "new_herbs": api_checks,
    },
}
output_path = (
    CURRENT_ROOT
    / "docs"
    / "data"
    / "2026-10-24-three-herb-local-verification.json"
)
output_path.write_text(
    json.dumps(verification, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print(json.dumps(verification, ensure_ascii=False, sort_keys=True))
engine.dispose()
```

- [ ] **Step 3: 运行真实数据验证程序**

```powershell
$env:PYTHONPATH = 'src'
.venv\Scripts\python .superpowers\verify_three_herb_local.py
```

Expected: 退出 0；输出九味药材，三次新批次重导入均为零新增、零修订；验证 JSON 不包含密码、环境变量或绝对用户目录。

- [ ] **Step 4: 复核验证记录并提交**

```powershell
Get-Content -Raw docs/data/2026-10-24-three-herb-local-verification.json | ConvertFrom-Json | Format-List
git add docs/data/2026-10-24-three-herb-local-verification.json
git commit -m "docs: record three herb local integration"
```

### Task 8: 用真实临时数据库完成浏览器冒烟检查

**Files:**
- Create ignored temporary file: `.superpowers/serve_three_herb_api.py`
- Reuse: `.superpowers/three-herb-integration.sqlite3`
- Modify: `docs/data/2026-10-24-three-herb-local-verification.json`

- [ ] **Step 1: 创建临时 SQLite API 启动文件**

使用 `apply_patch` 创建 `.superpowers/serve_three_herb_api.py`：

```python
from pathlib import Path

import uvicorn
from sqlalchemy import create_engine

from herb_price_pipeline.api.app import create_app
from herb_price_pipeline.database.session import create_session_factory


database_path = Path(__file__).with_name("three-herb-integration.sqlite3")
engine = create_engine(
    f"sqlite+pysqlite:///{database_path.as_posix()}",
    connect_args={"check_same_thread": False},
)
app = create_app(create_session_factory(engine))


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
```

- [ ] **Step 2: 启动临时 API 和 Vue 开发服务器**

在两个独立终端会话中运行：

```powershell
$env:PYTHONPATH = 'src'
.venv\Scripts\python .superpowers\serve_three_herb_api.py
```

```powershell
Set-Location web
npm run dev -- --host 127.0.0.1
```

Expected: API 只监听 `127.0.0.1:8000`，Vite 只监听本机地址；不打印或读取生产密码。

- [ ] **Step 3: 逐路由检查三种新药材**

使用真实浏览器打开 Vite 输出的本机 URL，检查：

- `/`：药材选择器含丹参、麦冬、川芎，标题为“中药材行情概览”；
- `/prices`：逐一选择三种药材，市场、产地、规格和趋势能够加载；
- `/comparison`：有可比市场时显示真实结果，无共同日期时显示真实空态；
- `/data`：新药材明细表和 CSV 链接可用；
- `/prediction`：仍显示“预测模型正在准备中”，没有虚构预测值。

把视口改为 375×800，重新检查五条路由不存在页面级横向溢出。

- [ ] **Step 4: 更新浏览器验收证据**

在 `docs/data/2026-10-24-three-herb-local-verification.json` 增加：

```json
"browser": {
  "routes": ["/", "/prices", "/comparison", "/data", "/prediction"],
  "herbs_checked": ["丹参", "麦冬", "川芎"],
  "mobile_width": 375,
  "page_overflow_failures": 0,
  "prediction_status": "preparing"
}
```

只有实际检查全部通过后才能写入上述结果。

- [ ] **Step 5: 停止临时服务并提交浏览器证据**

停止两个已知终端会话，确认端口释放。保留忽略目录中的临时 SQLite 到最终复核结束，不把它加入 Git。

```powershell
git add docs/data/2026-10-24-three-herb-local-verification.json
git commit -m "docs: record three herb browser verification"
```

### Task 9: 更新说明、最终验证与交付审查

**Files:**
- Modify: `README.md`
- Modify: `docs/testing-web-mvp.md`

- [ ] **Step 1: 更新采集与展示说明**

在 `README.md` 中：

- 把现有六味药材说明更新为九味；
- 列出丹参、麦冬、川芎三个配置路径；
- 增加三条正式采集命令；
- 链接三药材覆盖记录、运行 ledger 和本地验证记录；
- 说明公开配置扩展后现有网页会自动显示三味新药材；
- 保留“本地验证不等于服务器已部署”的证据边界。

在 `docs/testing-web-mvp.md` 中记录本轮实际测试数量、构建结果、三药材真实记录数、正式 `run_id`、本地 SQLite 总计数、API 结果和浏览器路由结果。

- [ ] **Step 2: 运行最终验证**

调用 `verification-before-completion` 技能，然后运行：

```powershell
$env:PYTHONPATH = 'src'
.venv\Scripts\python -m pytest -v
Push-Location web
npm run test -- --run
npm run build
npm run test:e2e
npm audit --audit-level=high
npm audit --omit=dev --audit-level=high
Pop-Location
git diff --check
git status --short
```

Expected: 所有命令退出 0；只剩 README 和测试证据文档为预期未提交修改。

- [ ] **Step 3: 检查范围和敏感信息**

```powershell
rg -n 'TODO|TBD|FIXME|来源中的|占位' config/herbs docs/data README.md docs/testing-web-mvp.md
rg -n -i '"(cookie|authorization|token|password)"\s*:' config/herbs docs/data
$baseCommit = (Get-Content -Raw .superpowers\three-herb-base.txt).Trim()
git diff --stat "$baseCommit..HEAD"
```

Expected: 不含未决值、凭证或密码；差异仅包含本计划列出的配置、测试、公开展示、单行前端文案、数据 ledger 和文档。

- [ ] **Step 4: 提交最终文档**

```powershell
git add README.md docs/testing-web-mvp.md
git commit -m "docs: explain three herb collection workflow"
```

- [ ] **Step 5: 请求代码审查**

调用 `requesting-code-review` 技能，对照设计和本计划审查：来源身份、批次隔离、哈希完整性、幂等导入、公开代码映射、九味目录顺序、中文页面、移动端溢出和服务器证据边界。修复审查发现后，重新运行受影响测试与最终验证。

- [ ] **Step 6: 记录最终仓库状态并保留运行制品**

```powershell
git status --short
git log --oneline --decorate -10
```

Expected: 跟踪文件工作区干净，提交历史包含本计划的配置、批次、公开目录、真实联调、浏览器证据和说明文档提交。`data/` 下被忽略的新三味运行制品必须保留；未经用户明确要求，不清理这些制品。
