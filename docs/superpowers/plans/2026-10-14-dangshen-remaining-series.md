# Dangshen Remaining Series Collection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand the verified dangshen market configuration from three to eight series and produce one new, traceable 2020–2026 collection run containing all eight.

**Architecture:** Keep the collector unchanged and treat the five additional series as verified configuration data. Add a production-configuration regression test, update the configuration and documentation, then use the existing batch command and integrity checks to create and validate a new immutable run.

**Tech Stack:** Python 3.13, pytest 8.4, JSON configuration, the existing `herb_price_pipeline` CLI, PowerShell.

---

## File map

| File | Responsibility |
| --- | --- |
| `tests/test_config.py` | Assert the production configuration contains the exact eight verified series identities |
| `config/series.json` | Store the three existing and five new dangshen market series |
| `README.md` | Document the complete eight-series scope and run command |
| `data/raw/<date>/<run_id>/*.json` | Preserve source response bytes for the new run |
| `data/processed/<run_id>/prices.csv` | Store normalized rows for all successful series in the new run |
| `data/reports/<run_id>/quality.json` | Record per-series status and quality metrics |

### Task 1: Lock the eight verified production identities

**Files:**
- Modify: `tests/test_config.py`

- [ ] **Step 1: Add a failing production-configuration test**

Append this test to `tests/test_config.py`:

```python
def test_production_config_contains_all_verified_dangshen_market_series() -> None:
    config_path = Path(__file__).parents[1] / "config" / "series.json"
    loaded = load_series(config_path)
    identities = {
        (
            item.series_id,
            item.market,
            item.origin,
            item.specification,
            item.request.area_id,
            item.request.m_id,
            item.request.mbs_id,
        )
        for item in loaded
    }

    assert identities == {
        ("zyctd-dangshen-anguo-gansu-zhongtiao", "安国药市", "甘肃", "中条", 130699, 11306990001320100, 13201),
        ("zyctd-dangshen-anguo-gansu-xiaotiao", "安国药市", "甘肃", "小条", 130699, 11306990001320200, 13202),
        ("zyctd-dangshen-bozhou-gansu-zhongtiao", "亳州药市", "甘肃", "中条", 341699, 13416990001320100, 13201),
        ("zyctd-dangshen-bozhou-gansu-xiaotiao", "亳州药市", "甘肃", "小条", 341699, 13416990001320200, 13202),
        ("zyctd-dangshen-hehuachi-gansu-zhongtiao", "荷花池药市", "甘肃", "中条", 510199, 15101990001320100, 13201),
        ("zyctd-dangshen-hehuachi-gansu-xiaotiao", "荷花池药市", "甘肃", "小条", 510199, 15101990001320200, 13202),
        ("zyctd-dangshen-yulin-gansu-zhongtiao", "玉林药市", "甘肃", "中条", 450999, 14509990001320100, 13201),
        ("zyctd-dangshen-yulin-gansu-xiaotiao", "玉林药市", "甘肃", "小条", 450999, 14509990001320200, 13202),
    }
    assert all(item.herb == "党参" for item in loaded)
    assert all(item.unit is None for item in loaded)
    assert all(item.request.tcm_id == "132" for item in loaded)
    assert all(item.request.product_id == 7 for item in loaded)
```

- [ ] **Step 2: Run the new test and verify the RED state**

Run:

```powershell
python -m pytest tests/test_config.py::test_production_config_contains_all_verified_dangshen_market_series -v
```

Expected: FAIL because `config/series.json` contains only the three existing identities.

### Task 2: Add the five remaining series and update documentation

**Files:**
- Modify: `config/series.json`
- Modify: `README.md`

- [ ] **Step 1: Add the five verified configuration objects**

Add entries with these exact values to the `series` array in `config/series.json`:

```json
{
  "series_id": "zyctd-dangshen-anguo-gansu-zhongtiao",
  "herb": "党参",
  "market": "安国药市",
  "origin": "甘肃",
  "specification": "中条",
  "unit": null,
  "request": {"tcmId": "132", "productId": 7, "areaId": 130699, "mId": 11306990001320100, "mbsId": 13201}
},
{
  "series_id": "zyctd-dangshen-anguo-gansu-xiaotiao",
  "herb": "党参",
  "market": "安国药市",
  "origin": "甘肃",
  "specification": "小条",
  "unit": null,
  "request": {"tcmId": "132", "productId": 7, "areaId": 130699, "mId": 11306990001320200, "mbsId": 13202}
},
{
  "series_id": "zyctd-dangshen-bozhou-gansu-xiaotiao",
  "herb": "党参",
  "market": "亳州药市",
  "origin": "甘肃",
  "specification": "小条",
  "unit": null,
  "request": {"tcmId": "132", "productId": 7, "areaId": 341699, "mId": 13416990001320200, "mbsId": 13202}
},
{
  "series_id": "zyctd-dangshen-yulin-gansu-zhongtiao",
  "herb": "党参",
  "market": "玉林药市",
  "origin": "甘肃",
  "specification": "中条",
  "unit": null,
  "request": {"tcmId": "132", "productId": 7, "areaId": 450999, "mId": 14509990001320100, "mbsId": 13201}
},
{
  "series_id": "zyctd-dangshen-yulin-gansu-xiaotiao",
  "herb": "党参",
  "market": "玉林药市",
  "origin": "甘肃",
  "specification": "小条",
  "unit": null,
  "request": {"tcmId": "132", "productId": 7, "areaId": 450999, "mId": 14509990001320200, "mbsId": 13202}
}
```

- [ ] **Step 2: Update the README series table**

Change the introduction from “三条党参序列” to “八条党参序列”, and replace the three-row table with rows for all eight `series_id` values and their market, origin, and specification.

- [ ] **Step 3: Run the focused test and verify GREEN**

Run:

```powershell
python -m pytest tests/test_config.py::test_production_config_contains_all_verified_dangshen_market_series -v
```

Expected: PASS.

- [ ] **Step 4: Run all configuration tests**

Run:

```powershell
python -m pytest tests/test_config.py -v
```

Expected: all configuration tests pass.

- [ ] **Step 5: Commit the configuration expansion**

```powershell
git add tests/test_config.py config/series.json README.md
git commit -m "feat: add remaining dangshen market series"
```

### Task 3: Verify the collector before live access

**Files:**
- Verify: `src/herb_price_pipeline/*.py`
- Verify: `tests/*.py`

- [ ] **Step 1: Run the complete automated suite**

Run:

```powershell
python -m pytest -v
```

Expected: every test passes with no failures.

- [ ] **Step 2: Confirm the worktree only contains intended tracked changes**

Run:

```powershell
git status --short
```

Expected: no tracked changes remain after the Task 2 commit.

### Task 4: Collect all eight series in one immutable run

**Files:**
- Generate: `data/raw/<date>/<run_id>/*.json`
- Generate: `data/processed/<run_id>/prices.csv`
- Generate: `data/reports/<run_id>/quality.json`

- [ ] **Step 1: Run the existing low-frequency batch collector**

Run:

```powershell
$existingRuns = @(Get-ChildItem data/reports -Directory -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
python -m herb_price_pipeline.cli collect --config config/series.json --start-year 2020 --end-year 2026
if ($LASTEXITCODE -ne 0) { throw "collection failed with exit code $LASTEXITCODE" }
$runId = @(Get-ChildItem data/reports -Directory | Where-Object Name -NotIn $existingRuns | Select-Object -ExpandProperty Name)
if ($runId.Count -ne 1) { throw "expected exactly one new run, found $($runId.Count)" }
Write-Output "new run_id: $runId"
```

Expected: the command prints a new `run_id`, eight `success` statuses, one CSV path, and one quality-report path; exit code is `0`. The existing runner waits at least three seconds between adjacent series.

- [ ] **Step 2: Inspect the new quality report**

Run in the same PowerShell session:

```powershell
Get-Content -Raw "data/reports/$runId/quality.json"
```

Expected: `requested_series`, `successful_series`, and the number of entries in `series` are all `8`; `failed_series` is `0`; every entry has `status: "success"`.

### Task 5: Validate traceability and dataset identity

**Files:**
- Verify: `data/raw/<date>/<run_id>/*.json`
- Verify: `data/processed/<run_id>/prices.csv`
- Verify: `data/reports/<run_id>/quality.json`

- [ ] **Step 1: Run an integrity check against the new run**

Run in the same PowerShell session, using `$runId` captured by Task 4:

```powershell
@'
import csv
import hashlib
import json
import sys
from pathlib import Path

run_id = sys.argv[1]
root = Path.cwd()
report_path = root / "data" / "reports" / run_id / "quality.json"
csv_path = root / "data" / "processed" / run_id / "prices.csv"
report = json.loads(report_path.read_text(encoding="utf-8"))
assert report["requested_series"] == 8
assert report["successful_series"] == 8
assert report["failed_series"] == 0
assert len(report["series"]) == 8
assert all(item["status"] == "success" for item in report["series"])

with csv_path.open(encoding="utf-8-sig", newline="") as handle:
    rows = list(csv.DictReader(handle))
assert rows
series_ids = {row["series_id"] for row in rows}
assert len(series_ids) == 8
for row in rows:
    raw_path = root / Path(row["raw_path"])
    assert raw_path.is_file(), raw_path
    assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == row["raw_sha256"]
print(json.dumps({"run_id": run_id, "rows": len(rows), "series": sorted(series_ids)}, ensure_ascii=False, indent=2))
'@ | python - $runId
```

Expected: the command exits successfully and prints the run ID, a positive row count, and eight unique series IDs.

- [ ] **Step 2: Confirm earlier runs remain present**

Run:

```powershell
Get-ChildItem data/reports -Directory | Sort-Object Name | Select-Object -ExpandProperty Name
```

Expected: the three earlier run IDs `20261014T092904775081Z`, `20261014T092927361258Z`, and `20261014T092951214317Z` are still listed together with the new run ID.

- [ ] **Step 3: Record final repository state**

Run:

```powershell
git status --short --branch
```

Expected: branch `master` has no uncommitted tracked changes; generated `data/` files remain ignored.
