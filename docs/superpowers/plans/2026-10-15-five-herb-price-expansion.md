# Five-Herb Price Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add verified 2020–2026 price-series configurations and collected datasets for 黄芪、当归、甘草、白术、茯苓, then import each herb into the existing MySQL service without changing or duplicating the existing 党参 data.

**Architecture:** Keep the collector and normalized MySQL schema shared across all herbs. Store one independently runnable JSON configuration per herb under `config/herbs/`; record the official-site coverage decision for every herb/market pair in a machine-checkable manifest; collect and import one herb per run so failures and retries are isolated. The public zyctd endpoint remains credential-free and low-frequency, and the importer remains the boundary that validates CSV identity, quality reports, and raw-file SHA-256 values.

**Tech Stack:** Python 3.11+, pytest, httpx, JSON, Docker Compose, MySQL 8.4 LTS, Alibaba Cloud Linux.

---

## Source-of-truth files

- Existing 党参 configuration: `config/series.json` — do not modify.
- New configurations: `config/herbs/huangqi.json`, `danggui.json`, `gancao.json`, `baizhu.json`, `fuling.json`.
- Coverage evidence: `docs/data/2026-10-15-five-herb-coverage.json`.
- Collection run ledger: `docs/data/2026-10-15-five-herb-runs.json`.
- Design contract: `docs/superpowers/specs/2026-10-15-five-herb-price-expansion-design.md`.

The live source determines the actual number of series. A market is not considered covered merely because a request returns HTTP 200: the response identity must agree with the herb, market, origin, and specification written into the configuration. Do not invent an unavailable market/specification pair and do not infer a unit.

### Task 1: Make the request Referer follow each herb

**Files:**
- Modify: `src/herb_price_pipeline/client.py`
- Modify: `tests/test_client.py`

- [ ] **Step 1: Add a failing test for a non-党参 `tcmId`**

Add a second `SeriesConfig` in `tests/test_client.py` whose `tcm_id` is `"999"`, then add this test:

```python
def test_referer_uses_the_requested_herb_tcm_id():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})

    other_herb = SeriesConfig(
        series_id="other-herb-bozhou",
        herb="测试药材",
        market="亳州药市",
        origin="测试产地",
        specification="测试规格",
        unit=None,
        request=RequestIds(
            tcm_id="999",
            product_id=8,
            area_id=341699,
            m_id=13416990009990100,
            mbs_id=99901,
        ),
    )

    client_for(handler).fetch(other_herb, [2026])

    assert seen[0].headers["Referer"] == (
        "https://www.zyctd.com/data/price.html?id=999&type=1"
    )
```

- [ ] **Step 2: Run the focused test and confirm the current hard-coded header fails**

Run:

```powershell
.venv\Scripts\python -m pytest tests/test_client.py::test_referer_uses_the_requested_herb_tcm_id -v
```

Expected: FAIL; the actual Referer contains `id=132`.

- [ ] **Step 3: Generate the Referer per request without adding credentials**

In `src/herb_price_pipeline/client.py`, keep the four static public headers in `HEADERS`, remove the static `Referer`, and build a request-local header mapping inside `fetch`:

```python
headers = {
    **HEADERS,
    "Referer": str(
        httpx.URL("https://www.zyctd.com/data/price.html").copy_with(
            params={"id": ids.tcm_id, "type": "1"}
        )
    ),
}
request = httpx.Request("POST", ENDPOINT, headers=headers, json=body)
```

Keep `auth=None`, `follow_redirects=False`, `trust_env=False`, and the existing test asserting that no Cookie, Authorization, token, or user-agent is sent.

- [ ] **Step 4: Update the existing request test and run the complete client suite**

The existing 党参 test must continue to expect `id=132`.

Run:

```powershell
.venv\Scripts\python -m pytest tests/test_client.py -v
```

Expected: all client tests pass.

- [ ] **Step 5: Commit the client correction**

```powershell
git add src/herb_price_pipeline/client.py tests/test_client.py
git commit -m "fix: derive zyctd referer from herb id"
```

### Task 2: Add a machine-checkable five-herb configuration contract

**Files:**
- Create: `tests/test_herb_configs.py`
- Create later in Task 3: `docs/data/2026-10-15-five-herb-coverage.json`
- Create later in Task 3: `config/herbs/huangqi.json`
- Create later in Task 3: `config/herbs/danggui.json`
- Create later in Task 3: `config/herbs/gancao.json`
- Create later in Task 3: `config/herbs/baizhu.json`
- Create later in Task 3: `config/herbs/fuling.json`

- [ ] **Step 1: Write the configuration/coverage contract test**

Create `tests/test_herb_configs.py` with:

```python
import json
from pathlib import Path

from herb_price_pipeline.config import load_series


ROOT = Path(__file__).parents[1]
CONFIG_DIR = ROOT / "config" / "herbs"
COVERAGE_PATH = ROOT / "docs" / "data" / "2026-10-15-five-herb-coverage.json"
EXPECTED = {
    "huangqi.json": "黄芪",
    "danggui.json": "当归",
    "gancao.json": "甘草",
    "baizhu.json": "白术",
    "fuling.json": "茯苓",
}
MARKETS = {"安国药市", "亳州药市", "荷花池药市", "玉林药市"}


def test_five_herb_configs_match_verified_coverage_manifest() -> None:
    assert {path.name for path in CONFIG_DIR.glob("*.json")} == set(EXPECTED)
    coverage = json.loads(COVERAGE_PATH.read_text(encoding="utf-8"))
    assert coverage["source"] == "https://www.zyctd.com/"
    assert set(coverage["markets"]) == MARKETS
    assert set(coverage["herbs"]) == set(EXPECTED.values())

    all_series_ids = set()
    for filename, herb_name in EXPECTED.items():
        series = load_series(CONFIG_DIR / filename)
        assert series
        assert {item.herb for item in series} == {herb_name}
        assert {item.market for item in series} <= MARKETS
        assert all(item.unit is None for item in series)
        ids = {item.series_id for item in series}
        assert len(ids) == len(series)
        assert not (all_series_ids & ids)
        all_series_ids.update(ids)

        herb_coverage = coverage["herbs"][herb_name]
        assert herb_coverage["config"] == f"config/herbs/{filename}"
        assert set(herb_coverage["coverage"]) == MARKETS
        covered_ids = set()
        for market, decision in herb_coverage["coverage"].items():
            assert decision["status"] in {"available", "unavailable"}
            assert isinstance(decision["evidence"], str) and decision["evidence"]
            decision_ids = decision["series_ids"]
            assert isinstance(decision_ids, list)
            if decision["status"] == "available":
                assert decision_ids
                assert {item.market for item in series if item.series_id in decision_ids} == {market}
            else:
                assert decision_ids == []
            covered_ids.update(decision_ids)
        assert covered_ids == ids
```

- [ ] **Step 2: Run the test and confirm it fails because evidence/configuration files do not exist yet**

Run:

```powershell
.venv\Scripts\python -m pytest tests/test_herb_configs.py -v
```

Expected: FAIL on missing `config/herbs` or coverage manifest.

- [ ] **Step 3: Commit only the red test**

```powershell
git add tests/test_herb_configs.py
git commit -m "test: define five herb configuration contract"
```

### Task 3: Discover and record official series identities

**Files:**
- Create: `docs/data/2026-10-15-five-herb-coverage.json`
- Create: all five `config/herbs/*.json` files listed above

- [ ] **Step 1: Inspect the public price page for each herb**

For each of 黄芪、当归、甘草、白术、茯苓, open the official public price page or search result, select each of 安国药市、亳州药市、荷花池药市、玉林药市, and inspect the page's public network request to:

```text
POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice
```

Record the exact `tcmId`, `productId`, `areaId`, `mId`, and `mbsId` plus the response's herb, market, origin, and specification labels. Do not use an authenticated request, copy cookies, solve/bypass a challenge, or increase request frequency to defeat rate limiting.

- [ ] **Step 2: Apply the inclusion rule to every herb/market pair**

For each of the 20 pairs:

1. Mark `available` only when at least one public main origin/specification can be selected and its response identity is unambiguous.
2. Mark `unavailable` when the public page exposes no usable series; store a short factual evidence note.
3. Include all publicly exposed main series selected under the design; do not silently omit a visible main series.
4. Keep `unit` as `null` unless the response explicitly defines the unit.

- [ ] **Step 3: Create one configuration per herb**

Each file has the existing format:

```json
{
  "series": [
    {
      "series_id": "zyctd-<pinyin-herb>-<pinyin-market>-<pinyin-origin>-<pinyin-specification>",
      "herb": "来源中的药材名",
      "market": "来源中的市场名",
      "origin": "来源中的产地名",
      "specification": "来源中的规格名",
      "unit": null,
      "request": {
        "tcmId": "来源请求中的字符串值",
        "productId": 1,
        "areaId": 1,
        "mId": 1,
        "mbsId": 1
      }
    }
  ]
}
```

The angle-bracket labels and numeric `1` values above describe the schema only. They must never appear in a committed production configuration; copy every production value from the verified public request/response pair. Keep `series_id` lowercase ASCII and globally unique.

- [ ] **Step 4: Create the coverage manifest**

Use this exact top-level shape, replacing each market decision with observed evidence and real series IDs:

```json
{
  "checked_at": "2026-10-15T00:00:00+08:00",
  "source": "https://www.zyctd.com/",
  "markets": ["安国药市", "亳州药市", "荷花池药市", "玉林药市"],
  "herbs": {
    "黄芪": {"config": "config/herbs/huangqi.json", "coverage": {}},
    "当归": {"config": "config/herbs/danggui.json", "coverage": {}},
    "甘草": {"config": "config/herbs/gancao.json", "coverage": {}},
    "白术": {"config": "config/herbs/baizhu.json", "coverage": {}},
    "茯苓": {"config": "config/herbs/fuling.json", "coverage": {}}
  }
}
```

Every `coverage` object must contain all four markets, and each decision must contain `status`, `evidence`, and `series_ids` as enforced by the test. Use the actual inspection timestamp rather than the example midnight value.

- [ ] **Step 5: Run the contract test**

```powershell
.venv\Scripts\python -m pytest tests/test_herb_configs.py -v
```

Expected: PASS with five non-empty configs, 20 explicit market decisions, no duplicate series IDs, and no guessed unit.

- [ ] **Step 6: Search for forbidden placeholders and accidental secrets**

Run:

```powershell
rg -n '<|来源中的|"(productId|areaId|mId|mbsId)": 1\b|cookie|authorization|token' config/herbs docs/data/2026-10-15-five-herb-coverage.json
```

Expected: no matches. If a legitimate evidence sentence contains one of these English words, rewrite it without credential material before committing.

- [ ] **Step 7: Commit verified configurations and evidence together**

```powershell
git add config/herbs docs/data/2026-10-15-five-herb-coverage.json
git commit -m "data: add verified five herb series configs"
```

### Task 4: Probe every new series with a current-year request

**Files:**
- Inspect only: `data/probes/<herb>/raw/`, `data/probes/<herb>/processed/`, `data/probes/<herb>/reports/`
- Modify if a source mismatch is found: the affected `config/herbs/*.json`
- Modify if a source mismatch is found: `docs/data/2026-10-15-five-herb-coverage.json`

- [ ] **Step 1: Run one low-frequency probe batch per herb**

Run sequentially, not in parallel:

```powershell
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/huangqi.json --data-root data/probes/huangqi --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/danggui.json --data-root data/probes/danggui --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/gancao.json --data-root data/probes/gancao --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/baizhu.json --data-root data/probes/baizhu --start-year 2026 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/fuling.json --data-root data/probes/fuling --start-year 2026 --end-year 2026
```

Expected for each command: exit code 0; every listed series prints `success`; a non-empty CSV and `quality.json` are produced. The runner's existing three-second inter-series delay must remain enabled.

- [ ] **Step 2: Inspect all probe quality reports**

Run:

```powershell
Get-ChildItem data/probes -Recurse -Filter quality.json | ForEach-Object {
  $report = Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
  [pscustomobject]@{
    Report = $_.FullName
    Requested = $report.requested_series
    Successful = $report.successful_series
    Failed = $report.failed_series
    Rows = ($report.series | Measure-Object -Property record_count -Sum).Sum
  }
} | Format-Table -AutoSize
```

Expected: five rows; `Requested` equals `Successful`; `Failed` is 0; `Rows` is greater than 0.

- [ ] **Step 3: Correct mismatches at their source**

If a probe fails identity validation or returns no records, revisit the public page and network response. Correct the configuration and the matching coverage entry only when the official response proves the replacement values. Do not weaken parser identity validation.

- [ ] **Step 4: Rerun the contract and collector test suites**

```powershell
.venv\Scripts\python -m pytest tests/test_herb_configs.py tests/test_client.py tests/test_parser.py tests/test_runner.py -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit only if discovery corrections were required**

```powershell
git add config/herbs docs/data/2026-10-15-five-herb-coverage.json
git commit -m "fix: align five herb identities with probe responses"
```

If nothing changed, skip this commit.

### Task 5: Perform five formal 2020–2026 collections

**Files:**
- Create (ignored runtime data): `data/raw/<date>/<run_id>/*.json`
- Create (ignored runtime data): `data/processed/<run_id>/prices.csv`
- Create (ignored runtime data): `data/reports/<run_id>/quality.json`
- Create: `docs/data/2026-10-15-five-herb-runs.json`

- [ ] **Step 1: Run one formal collection per herb**

Run sequentially:

```powershell
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/huangqi.json --start-year 2020 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/danggui.json --start-year 2020 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/gancao.json --start-year 2020 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/baizhu.json --start-year 2020 --end-year 2026
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/herbs/fuling.json --start-year 2020 --end-year 2026
```

Expected: five distinct run IDs and exit code 0 for each command. If the source returns a retryable error, allow the existing bounded retry policy to finish; do not start parallel replacement requests.

- [ ] **Step 2: Validate each formal report and CSV**

For each run ID:

1. `requested_series == successful_series` and `failed_series == 0`.
2. Every configured `series_id` appears exactly once in the report.
3. Every CSV row date is between `2020-01-01` and `2026-12-31`.
4. Every CSV `(series_id, quote_date)` pair is unique.
5. `unit` is empty and `unit_status` is `unknown` unless explicit source evidence changed the design.
6. Each referenced raw JSON exists and its SHA-256 equals `raw_sha256`.
7. Missing days and long gaps remain reported, not interpolated.

Use `Get-FileHash -Algorithm SHA256` for raw-file checks and compare its lower-case hash to the CSV value.

- [ ] **Step 3: Record the five accepted runs**

Create `docs/data/2026-10-15-five-herb-runs.json` with this structure and actual results:

```json
{
  "period": {"start_year": 2020, "end_year": 2026},
  "runs": {
    "黄芪": {"config": "config/herbs/huangqi.json", "run_id": "actual-run-id", "series_count": 1, "record_count": 1},
    "当归": {"config": "config/herbs/danggui.json", "run_id": "actual-run-id", "series_count": 1, "record_count": 1},
    "甘草": {"config": "config/herbs/gancao.json", "run_id": "actual-run-id", "series_count": 1, "record_count": 1},
    "白术": {"config": "config/herbs/baizhu.json", "run_id": "actual-run-id", "series_count": 1, "record_count": 1},
    "茯苓": {"config": "config/herbs/fuling.json", "run_id": "actual-run-id", "series_count": 1, "record_count": 1}
  }
}
```

Replace every example `actual-run-id` and count with the accepted report values. This ledger is audit metadata; the ignored raw/CSV/report files are still the import source and must be copied to the server.

- [ ] **Step 4: Confirm the ledger contains no example values**

```powershell
rg -n 'actual-run-id|"(series_count|record_count)": 1\b' docs/data/2026-10-15-five-herb-runs.json
```

Expected: no matches. If an actual count is legitimately 1, validate it directly against the report before allowing that line.

- [ ] **Step 5: Commit the run ledger**

```powershell
git add docs/data/2026-10-15-five-herb-runs.json
git commit -m "docs: record accepted five herb collection runs"
```

### Task 6: Document the multi-herb workflow and verify locally

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Update README scope and commands**

Document:

1. The existing 党参 config remains `config/series.json`.
2. The five new herb configs live under `config/herbs/`.
3. One herb is collected and imported per command/run.
4. The coverage and run ledgers identify exactly what was accepted.
5. Unit handling, low-frequency access, and no-auth rules remain unchanged.
6. Server import examples use a real run ID from the committed run ledger, not angle-bracket placeholders.

- [ ] **Step 2: Run the complete test suite**

```powershell
.venv\Scripts\python -m pytest -v
```

Expected: all tests pass; the previous baseline was 191 tests before this feature.

- [ ] **Step 3: Review the implementation against the design**

Run:

```powershell
git diff HEAD~4 -- docs/superpowers/specs/2026-10-15-five-herb-price-expansion-design.md src tests config docs/data README.md
rg -n 'TODO|FIXME|TBD|placeholder|example-run|actual-run-id' src tests config docs/data README.md
```

Expected: no unresolved placeholder/TODO text in production configs or run metadata; all five herbs and all four markets are explicitly accounted for.

- [ ] **Step 4: Check repository state and commit documentation**

```powershell
git status --short
git add README.md
git commit -m "docs: explain multi-herb collection workflow"
```

Do not add `.env`, probe data, credentials, cookies, or unrelated user files.

### Task 7: Copy accepted artifacts to the server

**Files on server:**
- Modify: `/opt/herb-price-pipeline/src/`
- Modify: `/opt/herb-price-pipeline/config/herbs/`
- Create: `/opt/herb-price-pipeline/data/raw/<date>/<run_id>/`
- Create: `/opt/herb-price-pipeline/data/processed/<run_id>/`
- Create: `/opt/herb-price-pipeline/data/reports/<run_id>/`

- [ ] **Step 1: Verify the destination before copying**

On the server:

```bash
cd /opt/herb-price-pipeline
pwd
docker compose ps
docker compose --env-file .env config --quiet
```

Expected: `pwd` is exactly `/opt/herb-price-pipeline`; MySQL is healthy; Compose configuration validates. Do not overwrite `.env`.

- [ ] **Step 2: Transfer code, configs, and only the five accepted runs**

Copy the tracked source/config changes plus, for each run ID in `docs/data/2026-10-15-five-herb-runs.json`, its exact raw directory, processed CSV directory, and report directory. Preserve paths because CSV `raw_path` values are relative to the project root.

- [ ] **Step 3: Verify artifact completeness on the server**

For every ledger run ID:

```bash
test -s data/processed/RUN_ID/prices.csv
test -s data/reports/RUN_ID/quality.json
find data/raw -path "*/RUN_ID/*.json" -type f -size +0c
```

Replace `RUN_ID` with the exact ledger value before execution. Expected: CSV/report checks succeed and the number of raw files equals that run's successful series count.

- [ ] **Step 4: Rebuild only the application image and verify database health**

```bash
docker compose build app
docker compose run --rm app herb-db verify
```

Expected: application image builds; verify returns JSON with database `herb_market`, current Alembic revision, and status `ok`. MySQL remains bound to `127.0.0.1:3306` only.

### Task 8: Import each herb twice and prove idempotency

**Files:**
- No source-file changes
- Database changes: five ingest runs, new dimensions/series/observations/artifacts/quality records

- [ ] **Step 1: Capture the pre-import counts**

Run on the server:

```bash
docker compose exec -T mysql sh -lc 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -N -e "SELECT COUNT(*) FROM herb; SELECT COUNT(*) FROM price_series; SELECT COUNT(*) FROM price_observation; SELECT COUNT(*) FROM price_revision;"'
```

Expected before the new imports: 1 herb and 8 series, with the established 党参 observations intact. Record the exact observation and revision baselines.

- [ ] **Step 2: Import 黄芪 twice**

```bash
docker compose run --rm app herb-db import-run --config config/herbs/huangqi.json --csv data/processed/HUANGQI_RUN_ID/prices.csv --report data/reports/HUANGQI_RUN_ID/quality.json --project-root .
docker compose run --rm app herb-db import-run --config config/herbs/huangqi.json --csv data/processed/HUANGQI_RUN_ID/prices.csv --report data/reports/HUANGQI_RUN_ID/quality.json --project-root .
```

Use the exact 黄芪 ledger run ID. First output: positive `inserted_observations`, zero unexpected revisions. Second output: `inserted_observations == 0`, `revised_observations == 0`, and all rows unchanged.

- [ ] **Step 3: Import 当归 twice**

Run the same two commands with `config/herbs/danggui.json` and the exact 当归 ledger run ID. Apply the same first-import and second-import assertions.

- [ ] **Step 4: Import 甘草 twice**

Run the same two commands with `config/herbs/gancao.json` and the exact 甘草 ledger run ID. Apply the same first-import and second-import assertions.

- [ ] **Step 5: Import 白术 twice**

Run the same two commands with `config/herbs/baizhu.json` and the exact 白术 ledger run ID. Apply the same first-import and second-import assertions.

- [ ] **Step 6: Import 茯苓 twice**

Run the same two commands with `config/herbs/fuling.json` and the exact 茯苓 ledger run ID. Apply the same first-import and second-import assertions.

- [ ] **Step 7: Verify post-import counts and identities**

Run:

```bash
docker compose exec -T mysql sh -lc 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -N -e "SELECT name FROM herb ORDER BY name; SELECT COUNT(*) FROM price_series; SELECT COUNT(*) FROM price_observation; SELECT COUNT(*) FROM price_revision; SELECT h.name, COUNT(DISTINCT ps.id), COUNT(po.id) FROM herb h JOIN price_series ps ON ps.herb_id=h.id LEFT JOIN price_observation po ON po.series_id=ps.id GROUP BY h.id,h.name ORDER BY h.name;"'
docker compose run --rm app herb-db verify
docker compose ps
ss -lntp | grep ':3306'
```

Expected:

- Herb names are exactly 党参、黄芪、当归、甘草、白术、茯苓 (ordering depends on collation).
- Herb count grows from 1 to 6.
- Series count grows by exactly the total series count in the five accepted configs.
- Observation count grows by exactly the sum of the five ledger `record_count` values.
- No revisions are created by repeated import of the same runs.
- MySQL remains healthy and port 3306 listens only on loopback.

### Task 9: Back up and complete the audit

**Files on server:**
- Create: `/opt/herb-price-pipeline/backups/mysql/herb_market_<timestamp>.sql.gz`

- [ ] **Step 1: Create and test a fresh backup**

```bash
cd /opt/herb-price-pipeline
bash scripts/backup_mysql.sh
latest_backup=$(find backups/mysql -maxdepth 1 -type f -name '*.sql.gz' -printf '%T@ %p\n' | sort -nr | head -n1 | cut -d' ' -f2-)
test -n "$latest_backup"
gzip -t "$latest_backup"
ls -lh "$latest_backup"
```

Expected: a non-empty newest gzip file and `gzip -t` exits 0.

- [ ] **Step 2: Confirm the scheduled backup remains installed**

```bash
crontab -l | grep -F '20 3 * * * cd /opt/herb-price-pipeline'
```

Expected: exactly the existing daily 03:20 entry; do not add a duplicate cron job.

- [ ] **Step 3: Run final local verification**

```powershell
.venv\Scripts\python -m pytest -v
git status --short
git log --oneline -8
```

Expected: all tests pass. Only intentionally ignored runtime data may remain outside Git; tracked working tree is clean after any final audit-note commit.

- [ ] **Step 4: Report exact outcomes**

Report, per herb: accepted series count, observation count, first/last dates or material gaps from quality reports, formal run ID, and import idempotency result. Also report total database herb/series/observation/revision counts, MySQL health, loopback binding, and the verified backup filename.
