# Zyctd Price Collector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a configuration-driven Python command that downloads the three verified Zyctd dangshen price series without credentials and writes traceable raw JSON, normalized CSV, and a quality report.

**Architecture:** A typed configuration layer feeds a single-site HTTP client. Raw response bytes are saved before parsing; pure parsing and quality functions turn them into normalized records and metrics; a CLI coordinator isolates failures per series and writes one immutable run directory.

**Tech Stack:** Python 3.13, `httpx` 0.28, standard-library `dataclasses`/`decimal`/`csv`/`hashlib`, `pytest` 8.4.

---

## File map

| File | Responsibility |
| --- | --- |
| `pyproject.toml` | Package metadata, dependencies, pytest settings, console entry point |
| `.gitignore` | Ignore environments, caches, and generated data |
| `config/series.json` | The three verified series and their source IDs |
| `src/herb_price_pipeline/models.py` | Immutable configuration, record, parse-result, and fetch-result types |
| `src/herb_price_pipeline/config.py` | Parse and validate `series.json` |
| `src/herb_price_pipeline/parser.py` | Validate source identity and normalize `ChartPriceList` |
| `src/herb_price_pipeline/quality.py` | Calculate coverage, gaps, distinct prices, and change counts |
| `src/herb_price_pipeline/storage.py` | Atomic raw JSON, CSV, and report writes plus SHA-256 |
| `src/herb_price_pipeline/client.py` | Credential-free POST request and bounded retry behavior |
| `src/herb_price_pipeline/runner.py` | Coordinate one run while isolating per-series failures |
| `src/herb_price_pipeline/cli.py` | Parse command-line arguments and return a process exit code |
| `tests/fixtures/get_spec_price_sample.json` | Small, anonymized response-shaped fixture |
| `tests/test_*.py` | Unit and integration tests with no live network calls |
| `README.md` | Setup, commands, output layout, and data limitations |

### Task 1: Package skeleton and validated series configuration

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `src/herb_price_pipeline/__init__.py`
- Create: `src/herb_price_pipeline/models.py`
- Create: `src/herb_price_pipeline/config.py`
- Create: `config/series.json`
- Test: `tests/test_config.py`

- [ ] **Step 1: Create packaging metadata and ignore generated artifacts**

```toml
# pyproject.toml
[build-system]
requires = ["setuptools>=75"]
build-backend = "setuptools.build_meta"

[project]
name = "herb-price-pipeline"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["httpx>=0.28,<0.29"]

[project.optional-dependencies]
dev = ["pytest>=8.4,<9"]

[project.scripts]
herb-price = "herb_price_pipeline.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
```

```gitignore
.venv/
__pycache__/
.pytest_cache/
*.py[cod]
data/raw/
data/processed/
data/reports/
```

- [ ] **Step 2: Write failing configuration tests**

```python
# tests/test_config.py
import json

import pytest

from herb_price_pipeline.config import ConfigError, load_series


def valid_item(series_id: str = "s1") -> dict:
    return {
        "series_id": series_id,
        "herb": "党参",
        "market": "荷花池药市",
        "origin": "甘肃",
        "specification": "小条",
        "unit": None,
        "request": {
            "tcmId": "132",
            "productId": 7,
            "areaId": 510199,
            "mId": 15101990001320200,
            "mbsId": 13202,
        },
    }


def test_loads_valid_series(tmp_path):
    path = tmp_path / "series.json"
    path.write_text(json.dumps({"series": [valid_item()]}, ensure_ascii=False), encoding="utf-8")
    loaded = load_series(path)
    assert loaded[0].market == "荷花池药市"
    assert loaded[0].request.mbs_id == 13202


def test_rejects_duplicate_series_id(tmp_path):
    path = tmp_path / "series.json"
    path.write_text(
        json.dumps({"series": [valid_item(), valid_item()]}, ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="duplicate series_id"):
        load_series(path)


def test_rejects_missing_request_id(tmp_path):
    item = valid_item()
    del item["request"]["mId"]
    path = tmp_path / "series.json"
    path.write_text(json.dumps({"series": [item]}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ConfigError, match="mId"):
        load_series(path)
```

- [ ] **Step 3: Run tests and verify the RED state**

Run: `python -m pip install -e ".[dev]"` then `python -m pytest tests/test_config.py -v`

Expected: collection fails with `ModuleNotFoundError: No module named 'herb_price_pipeline.config'`.

- [ ] **Step 4: Implement immutable models and strict config loading**

```python
# src/herb_price_pipeline/models.py
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RequestIds:
    tcm_id: str
    product_id: int
    area_id: int
    m_id: int
    mbs_id: int


@dataclass(frozen=True)
class SeriesConfig:
    series_id: str
    herb: str
    market: str
    origin: str
    specification: str
    unit: str | None
    request: RequestIds


@dataclass(frozen=True)
class PriceRecord:
    source: str
    series_id: str
    herb: str
    market: str
    origin: str
    specification: str
    quote_date: date
    price: Decimal
    unit: str | None
    unit_status: str
    fetched_at: datetime
    raw_path: Path
    raw_sha256: str


@dataclass(frozen=True)
class ParseResult:
    records: tuple[PriceRecord, ...]
    duplicate_count: int
    conflict_count: int
    isolated_count: int


@dataclass(frozen=True)
class FetchResult:
    raw_bytes: bytes
    payload: dict[str, Any]
```

```python
# src/herb_price_pipeline/config.py
import json
from pathlib import Path

from .models import RequestIds, SeriesConfig


class ConfigError(ValueError):
    pass


def _required_text(item: dict, key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key} must be a non-empty string")
    return value.strip()


def load_series(path: Path) -> list[SeriesConfig]:
    document = json.loads(path.read_text(encoding="utf-8"))
    items = document.get("series")
    if not isinstance(items, list) or not items:
        raise ConfigError("series must be a non-empty list")
    result: list[SeriesConfig] = []
    seen: set[str] = set()
    for item in items:
        series_id = _required_text(item, "series_id")
        if series_id in seen:
            raise ConfigError(f"duplicate series_id: {series_id}")
        seen.add(series_id)
        request = item.get("request")
        if not isinstance(request, dict):
            raise ConfigError("request must be an object")
        for key in ("productId", "areaId", "mId", "mbsId"):
            if not isinstance(request.get(key), int):
                raise ConfigError(f"{key} must be an integer")
        tcm_id = request.get("tcmId")
        if not isinstance(tcm_id, str) or not tcm_id:
            raise ConfigError("tcmId must be a non-empty string")
        result.append(
            SeriesConfig(
                series_id=series_id,
                herb=_required_text(item, "herb"),
                market=_required_text(item, "market"),
                origin=_required_text(item, "origin"),
                specification=_required_text(item, "specification"),
                unit=item.get("unit"),
                request=RequestIds(
                    tcm_id=tcm_id,
                    product_id=request["productId"],
                    area_id=request["areaId"],
                    m_id=request["mId"],
                    mbs_id=request["mbsId"],
                ),
            )
        )
    return result
```

Create an empty `src/herb_price_pipeline/__init__.py`. Create `config/series.json` with the three exact configurations below:

```json
{
  "series": [
    {
      "series_id": "zyctd-dangshen-bozhou-gansu-zhongtiao",
      "herb": "党参", "market": "亳州药市", "origin": "甘肃", "specification": "中条", "unit": null,
      "request": {"tcmId": "132", "productId": 7, "areaId": 341699, "mId": 13416990001320100, "mbsId": 13201}
    },
    {
      "series_id": "zyctd-dangshen-hehuachi-gansu-zhongtiao",
      "herb": "党参", "market": "荷花池药市", "origin": "甘肃", "specification": "中条", "unit": null,
      "request": {"tcmId": "132", "productId": 7, "areaId": 510199, "mId": 15101990001320100, "mbsId": 13201}
    },
    {
      "series_id": "zyctd-dangshen-hehuachi-gansu-xiaotiao",
      "herb": "党参", "market": "荷花池药市", "origin": "甘肃", "specification": "小条", "unit": null,
      "request": {"tcmId": "132", "productId": 7, "areaId": 510199, "mId": 15101990001320200, "mbsId": 13202}
    }
  ]
}
```

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_config.py -v`

Expected: `3 passed`.

Commit:

```powershell
git add pyproject.toml .gitignore config src/herb_price_pipeline tests/test_config.py
git commit -m "feat: add validated series configuration"
```

### Task 2: Response parsing and source identity checks

**Files:**
- Create: `src/herb_price_pipeline/parser.py`
- Create: `tests/fixtures/get_spec_price_sample.json`
- Test: `tests/test_parser.py`

- [ ] **Step 1: Save a small response-shaped fixture**

```json
{
  "code": 0,
  "message": "成功",
  "data": {
    "TodayPriceInfo": {"MName": "党参", "MArea": "荷花池药市", "MSpec": "小条 甘肃"},
    "ChartPriceList": [
      {"Price": 39.0, "CreateDate": "2020-01-01"},
      {"Price": 39.0, "CreateDate": "2020-01-02"},
      {"Price": 40.0, "CreateDate": "2020-01-04"}
    ]
  }
}
```

- [ ] **Step 2: Write failing parser tests**

```python
# tests/test_parser.py
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from herb_price_pipeline.models import RequestIds, SeriesConfig
from herb_price_pipeline.parser import IdentityMismatch, parse_price_response


SERIES = SeriesConfig(
    "s1", "党参", "荷花池药市", "甘肃", "小条", None,
    RequestIds("132", 7, 510199, 15101990001320200, 13202),
)


def load_fixture() -> dict:
    return json.loads(Path("tests/fixtures/get_spec_price_sample.json").read_text(encoding="utf-8"))


def test_parses_and_sorts_valid_records():
    result = parse_price_response(
        load_fixture(), SERIES, 2020, 2026,
        datetime(2026, 10, 14, tzinfo=UTC), Path("data/raw/sample.json"), "abc",
    )
    assert [str(row.price) for row in result.records] == ["39.0", "39.0", "40.0"]
    assert result.records[0].quote_date.isoformat() == "2020-01-01"


def test_rejects_wrong_market_identity():
    payload = load_fixture()
    payload["data"]["TodayPriceInfo"]["MArea"] = "玉林药市"
    with pytest.raises(IdentityMismatch, match="market"):
        parse_price_response(payload, SERIES, 2020, 2026, datetime.now(UTC), Path("raw.json"), "abc")


def test_counts_duplicate_conflict_and_invalid_rows():
    payload = load_fixture()
    payload["data"]["ChartPriceList"] += [
        {"Price": 39, "CreateDate": "2020-01-01"},
        {"Price": 41, "CreateDate": "2020-01-02"},
        {"Price": 0, "CreateDate": "2020-01-03"},
        {"Price": 42, "CreateDate": "2019-12-31"},
    ]
    result = parse_price_response(payload, SERIES, 2020, 2026, datetime.now(UTC), Path("raw.json"), "abc")
    assert result.duplicate_count == 1
    assert result.conflict_count == 1
    assert result.isolated_count == 2
    assert [r.quote_date.isoformat() for r in result.records] == ["2020-01-01", "2020-01-04"]
```

- [ ] **Step 3: Run tests and verify the RED state**

Run: `python -m pytest tests/test_parser.py -v`

Expected: fails because `herb_price_pipeline.parser` does not exist.

- [ ] **Step 4: Implement strict normalization**

```python
# src/herb_price_pipeline/parser.py
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .models import ParseResult, PriceRecord, SeriesConfig


class ResponseError(ValueError):
    pass


class IdentityMismatch(ResponseError):
    pass


def _norm(value: Any) -> str:
    return " ".join(str(value or "").split())


def parse_price_response(payload, series, start_year, end_year, fetched_at, raw_path, raw_sha256):
    if not isinstance(payload, dict):
        raise ResponseError("response root must be an object")
    if payload.get("code") != 0:
        raise ResponseError(f"business code is {payload.get('code')!r}")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("ChartPriceList"), list):
        raise ResponseError("data.ChartPriceList must be a list")
    info = data.get("TodayPriceInfo") or {}
    expected_spec = _norm(f"{series.specification} {series.origin}")
    checks = {
        "herb": (_norm(info.get("MName")), _norm(series.herb)),
        "market": (_norm(info.get("MArea")), _norm(series.market)),
        "specification": (_norm(info.get("MSpec")), expected_spec),
    }
    for label, (actual, expected) in checks.items():
        if actual != expected:
            raise IdentityMismatch(f"{label} mismatch: {actual!r} != {expected!r}")

    by_date: dict[date, Decimal] = {}
    conflicts: set[date] = set()
    duplicates = 0
    isolated = 0
    for item in data["ChartPriceList"]:
        try:
            quote_date = date.fromisoformat(item["CreateDate"])
            price = Decimal(str(item["Price"]))
            if not start_year <= quote_date.year <= end_year or price <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError, InvalidOperation):
            isolated += 1
            continue
        if quote_date in by_date:
            if by_date[quote_date] == price:
                duplicates += 1
            else:
                conflicts.add(quote_date)
            continue
        by_date[quote_date] = price

    records = tuple(
        PriceRecord(
            source="zyctd", series_id=series.series_id, herb=series.herb,
            market=series.market, origin=series.origin, specification=series.specification,
            quote_date=quote_date, price=price, unit=series.unit,
            unit_status="known" if series.unit else "unknown", fetched_at=fetched_at,
            raw_path=raw_path, raw_sha256=raw_sha256,
        )
        for quote_date, price in sorted(by_date.items())
        if quote_date not in conflicts
    )
    return ParseResult(records, duplicates, len(conflicts), isolated)
```

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_parser.py -v`

Expected: `3 passed`.

Commit:

```powershell
git add src/herb_price_pipeline/parser.py tests/test_parser.py tests/fixtures
git commit -m "feat: normalize zyctd price responses"
```

### Task 3: Coverage and gap quality metrics

**Files:**
- Create: `src/herb_price_pipeline/quality.py`
- Test: `tests/test_quality.py`

- [ ] **Step 1: Write the failing quality test**

```python
# tests/test_quality.py
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from herb_price_pipeline.models import PriceRecord
from herb_price_pipeline.quality import build_quality


def record(day: int, price: str) -> PriceRecord:
    return PriceRecord(
        "zyctd", "s1", "党参", "荷花池药市", "甘肃", "小条",
        date(2024, 7, day), Decimal(price), None, "unknown",
        datetime(2026, 10, 14, tzinfo=UTC), Path("raw.json"), "abc",
    )


def test_reports_missing_dates_and_price_changes():
    quality = build_quality((record(12, "145"), record(13, "145"), record(15, "140")), 1, 2, 3)
    assert quality["record_count"] == 3
    assert quality["missing_days"] == 1
    assert quality["max_gap_days"] == 1
    assert quality["gaps"] == [{"from": "2024-07-13", "to": "2024-07-15", "missing_days": 1}]
    assert quality["distinct_prices"] == 2
    assert quality["price_changes"] == 1
    assert quality["duplicate_count"] == 1
```

- [ ] **Step 2: Run the test and verify the RED state**

Run: `python -m pytest tests/test_quality.py -v`

Expected: fails because `herb_price_pipeline.quality` does not exist.

- [ ] **Step 3: Implement quality calculation**

```python
# src/herb_price_pipeline/quality.py
from .models import PriceRecord


def build_quality(records: tuple[PriceRecord, ...], duplicate_count: int, conflict_count: int, isolated_count: int) -> dict:
    gaps = []
    for previous, current in zip(records, records[1:]):
        missing = (current.quote_date - previous.quote_date).days - 1
        if missing > 0:
            gaps.append({
                "from": previous.quote_date.isoformat(),
                "to": current.quote_date.isoformat(),
                "missing_days": missing,
            })
    prices = [row.price for row in records]
    return {
        "record_count": len(records),
        "first_date": records[0].quote_date.isoformat() if records else None,
        "last_date": records[-1].quote_date.isoformat() if records else None,
        "missing_days": sum(gap["missing_days"] for gap in gaps),
        "max_gap_days": max((gap["missing_days"] for gap in gaps), default=0),
        "gaps": gaps,
        "duplicate_count": duplicate_count,
        "conflict_count": conflict_count,
        "isolated_count": isolated_count,
        "distinct_prices": len(set(prices)),
        "price_changes": sum(a != b for a, b in zip(prices, prices[1:])),
    }
```

- [ ] **Step 4: Run tests and commit**

Run: `python -m pytest tests/test_quality.py -v`

Expected: `1 passed`.

Commit:

```powershell
git add src/herb_price_pipeline/quality.py tests/test_quality.py
git commit -m "feat: report price-series quality"
```

### Task 4: Atomic evidence and normalized output storage

**Files:**
- Create: `src/herb_price_pipeline/storage.py`
- Test: `tests/test_storage.py`

- [ ] **Step 1: Write failing storage tests**

```python
# tests/test_storage.py
import csv
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from herb_price_pipeline.models import PriceRecord
from herb_price_pipeline.storage import save_raw, write_prices_csv, write_report


def test_save_raw_preserves_bytes_and_returns_hash(tmp_path):
    raw = b'{"code":0}'
    path, digest = save_raw(tmp_path, "20261014T030000Z", "s1", raw)
    assert path.read_bytes() == raw
    assert digest == hashlib.sha256(raw).hexdigest()
    assert not list(path.parent.glob("*.tmp"))


def test_writes_csv_and_json_report(tmp_path):
    row = PriceRecord(
        "zyctd", "s1", "党参", "荷花池药市", "甘肃", "小条",
        date(2024, 7, 13), Decimal("145"), None, "unknown",
        datetime(2026, 10, 14, 3, tzinfo=UTC), Path("data/raw/a.json"), "abc",
    )
    csv_path = write_prices_csv(tmp_path, "run1", [row])
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        saved = list(csv.DictReader(handle))
    assert saved[0]["price"] == "145"
    assert saved[0]["unit_status"] == "unknown"
    report_path = write_report(tmp_path, "run1", {"successful_series": 1})
    assert json.loads(report_path.read_text(encoding="utf-8"))["successful_series"] == 1
```

- [ ] **Step 2: Run tests and verify the RED state**

Run: `python -m pytest tests/test_storage.py -v`

Expected: fails because `herb_price_pipeline.storage` does not exist.

- [ ] **Step 3: Implement atomic storage**

```python
# src/herb_price_pipeline/storage.py
import csv
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from .models import PriceRecord


CSV_FIELDS = [
    "source", "series_id", "herb", "market", "origin", "specification",
    "quote_date", "price", "unit", "unit_status", "fetched_at", "raw_path", "raw_sha256",
]


def _atomic_write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)
    return path


def save_raw(data_root: Path, run_id: str, series_id: str, raw_bytes: bytes) -> tuple[Path, str]:
    day = run_id[:8]
    path = data_root / "raw" / f"{day[:4]}-{day[4:6]}-{day[6:8]}" / run_id / f"{series_id}.json"
    _atomic_write(path, raw_bytes)
    return path, hashlib.sha256(raw_bytes).hexdigest()


def write_prices_csv(data_root: Path, run_id: str, records: list[PriceRecord]) -> Path:
    path = data_root / "processed" / run_id / "prices.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in records:
            writer.writerow({
                "source": row.source, "series_id": row.series_id, "herb": row.herb,
                "market": row.market, "origin": row.origin, "specification": row.specification,
                "quote_date": row.quote_date.isoformat(), "price": format(row.price, "f"),
                "unit": row.unit or "", "unit_status": row.unit_status,
                "fetched_at": row.fetched_at.isoformat(), "raw_path": row.raw_path.as_posix(),
                "raw_sha256": row.raw_sha256,
            })
    os.replace(temporary, path)
    return path


def write_report(data_root: Path, run_id: str, report: dict) -> Path:
    path = data_root / "reports" / run_id / "quality.json"
    content = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
    return _atomic_write(path, content)
```

- [ ] **Step 4: Run tests and commit**

Run: `python -m pytest tests/test_storage.py -v`

Expected: `2 passed`.

Commit:

```powershell
git add src/herb_price_pipeline/storage.py tests/test_storage.py
git commit -m "feat: persist raw and normalized price data"
```

### Task 5: Credential-free HTTP client with bounded retries

**Files:**
- Create: `src/herb_price_pipeline/client.py`
- Test: `tests/test_client.py`

- [ ] **Step 1: Write failing client tests with `httpx.MockTransport`**

```python
# tests/test_client.py
import httpx
import pytest

from herb_price_pipeline.client import AccessBlocked, ZyctdClient
from herb_price_pipeline.models import RequestIds, SeriesConfig


SERIES = SeriesConfig("s1", "党参", "荷花池药市", "甘肃", "小条", None, RequestIds("132", 7, 510199, 15101990001320200, 13202))


def test_builds_request_without_credentials():
    captured = {}
    def handler(request):
        captured["headers"] = request.headers
        captured["body"] = request.read().decode()
        return httpx.Response(200, json={"code": 0, "data": {"ChartPriceList": []}})
    client = ZyctdClient(httpx.Client(transport=httpx.MockTransport(handler)), sleeper=lambda _: None)
    result = client.fetch(SERIES, [2020, 2021])
    assert result.payload["code"] == 0
    assert "cookie" not in captured["headers"]
    assert "token" not in captured["headers"]
    assert '"years":"2020,2021"' in captured["body"].replace(" ", "")


def test_retries_5xx_then_succeeds():
    statuses = iter([500, 502, 200])
    waits = []
    def handler(request):
        status = next(statuses)
        return httpx.Response(status, json={"code": 0, "data": {"ChartPriceList": []}})
    client = ZyctdClient(httpx.Client(transport=httpx.MockTransport(handler)), sleeper=waits.append)
    client.fetch(SERIES, [2020])
    assert waits == [30, 120]


def test_does_not_retry_forbidden():
    client = ZyctdClient(
        httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(403))),
        sleeper=lambda _: None,
    )
    with pytest.raises(AccessBlocked):
        client.fetch(SERIES, [2020])
```

- [ ] **Step 2: Run tests and verify the RED state**

Run: `python -m pytest tests/test_client.py -v`

Expected: fails because `herb_price_pipeline.client` does not exist.

- [ ] **Step 3: Implement the client**

```python
# src/herb_price_pipeline/client.py
import json
import time

import httpx

from .models import FetchResult, SeriesConfig


ENDPOINT = "https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice"
HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "plat_id": "1001",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://www.zyctd.com/data/price.html?id=132&type=1",
}


class FetchError(RuntimeError):
    pass


class AccessBlocked(FetchError):
    pass


class ZyctdClient:
    def __init__(self, client: httpx.Client | None = None, sleeper=time.sleep):
        self.client = client or httpx.Client(timeout=httpx.Timeout(30.0, read=60.0))
        self.sleeper = sleeper

    def fetch(self, series: SeriesConfig, years: list[int]) -> FetchResult:
        ids = series.request
        body = {
            "init": 0, "tcmId": ids.tcm_id, "productId": ids.product_id,
            "areaId": ids.area_id, "priceType": "day", "mId": ids.m_id,
            "mbsId": ids.mbs_id, "years": ",".join(map(str, years)),
        }
        delays = [30, 120, 300]
        for attempt in range(4):
            try:
                response = self.client.post(ENDPOINT, headers=HEADERS, json=body)
            except (httpx.TimeoutException, httpx.NetworkError) as error:
                if attempt == 3:
                    raise FetchError(f"network failure after 4 attempts: {type(error).__name__}") from error
                self.sleeper(delays[attempt])
                continue
            if response.status_code in (401, 403):
                raise AccessBlocked(f"access blocked with HTTP {response.status_code}")
            if response.status_code == 429:
                if attempt == 3:
                    raise FetchError("rate limited after 4 attempts")
                retry_after = response.headers.get("Retry-After")
                if retry_after is None:
                    raise FetchError("rate limited without Retry-After")
                self.sleeper(float(retry_after))
                continue
            if 500 <= response.status_code < 600:
                if attempt == 3:
                    raise FetchError(f"server error HTTP {response.status_code} after 4 attempts")
                self.sleeper(delays[attempt])
                continue
            if response.status_code >= 400:
                raise FetchError(f"unexpected HTTP {response.status_code}")
            raw = response.content
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as error:
                text = raw[:1000].decode("utf-8", errors="ignore")
                if "登录" in text or "验证码" in text:
                    raise AccessBlocked("login or captcha response received") from error
                raise FetchError("response is not valid JSON") from error
            return FetchResult(raw, payload)
        raise AssertionError("unreachable")
```

- [ ] **Step 4: Run tests and commit**

Run: `python -m pytest tests/test_client.py -v`

Expected: `3 passed`.

Commit:

```powershell
git add src/herb_price_pipeline/client.py tests/test_client.py
git commit -m "feat: add credential-free zyctd client"
```

### Task 6: Batch runner and command-line interface

**Files:**
- Create: `src/herb_price_pipeline/runner.py`
- Create: `src/herb_price_pipeline/cli.py`
- Test: `tests/test_runner.py`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write the failing partial-success runner test**

```python
# tests/test_runner.py
import json
from pathlib import Path

from herb_price_pipeline.models import FetchResult
from herb_price_pipeline.runner import run_collection


class FakeClient:
    def fetch(self, series, years):
        if series.series_id == "bad":
            raise RuntimeError("sample failure")
        payload = {
            "code": 0,
            "data": {
                "TodayPriceInfo": {"MName": series.herb, "MArea": series.market, "MSpec": f"{series.specification} {series.origin}"},
                "ChartPriceList": [{"Price": 10, "CreateDate": "2020-01-01"}],
            },
        }
        return FetchResult(json.dumps(payload, ensure_ascii=False).encode(), payload)


def test_keeps_successful_output_when_another_series_fails(tmp_path):
    config = tmp_path / "series.json"
    base = {"herb": "党参", "market": "荷花池药市", "origin": "甘肃", "specification": "小条", "unit": None,
            "request": {"tcmId": "132", "productId": 7, "areaId": 1, "mId": 2, "mbsId": 3}}
    config.write_text(json.dumps({"series": [{**base, "series_id": "good"}, {**base, "series_id": "bad"}]}, ensure_ascii=False), encoding="utf-8")
    result = run_collection(config, tmp_path / "data", 2020, 2020, None, FakeClient(), sleeper=lambda _: None, run_id="20261014T030000Z")
    assert result.exit_code == 1
    assert result.report["successful_series"] == 1
    assert result.report["failed_series"] == 1
    assert result.csv_path.exists()
```

- [ ] **Step 2: Run the runner test and verify the RED state**

Run: `python -m pytest tests/test_runner.py -v`

Expected: fails because `herb_price_pipeline.runner` does not exist.

- [ ] **Step 3: Implement run coordination**

```python
# src/herb_price_pipeline/runner.py
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .config import load_series
from .models import PriceRecord
from .parser import parse_price_response
from .quality import build_quality
from .storage import save_raw, write_prices_csv, write_report


@dataclass(frozen=True)
class RunResult:
    run_id: str
    exit_code: int
    csv_path: Path
    report_path: Path
    report: dict


def run_collection(config_path, data_root, start_year, end_year, series_id, client, sleeper=time.sleep, run_id=None):
    if start_year > end_year:
        raise ValueError("start_year must not exceed end_year")
    selected = load_series(config_path)
    if series_id:
        selected = [item for item in selected if item.series_id == series_id]
        if not selected:
            raise ValueError(f"unknown series_id: {series_id}")
    run_id = run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    all_records: list[PriceRecord] = []
    entries = []
    years = list(range(start_year, end_year + 1))
    for index, series in enumerate(selected):
        if index:
            sleeper(3)
        fetched_at = datetime.now(UTC)
        try:
            fetched = client.fetch(series, years)
            raw_path, digest = save_raw(data_root, run_id, series.series_id, fetched.raw_bytes)
            parsed = parse_price_response(fetched.payload, series, start_year, end_year, fetched_at, raw_path, digest)
            all_records.extend(parsed.records)
            entries.append({"series_id": series.series_id, "status": "success", **build_quality(parsed.records, parsed.duplicate_count, parsed.conflict_count, parsed.isolated_count)})
        except Exception as error:
            entries.append({"series_id": series.series_id, "status": "failed", "error": f"{type(error).__name__}: {error}"})
    csv_path = write_prices_csv(data_root, run_id, all_records)
    successful = sum(item["status"] == "success" for item in entries)
    report = {
        "run_id": run_id, "requested_series": len(selected),
        "successful_series": successful, "failed_series": len(selected) - successful,
        "series": entries,
    }
    report_path = write_report(data_root, run_id, report)
    return RunResult(run_id, int(successful != len(selected)), csv_path, report_path, report)
```

- [ ] **Step 4: Run the runner test and verify GREEN**

Run: `python -m pytest tests/test_runner.py -v`

Expected: `1 passed`.

- [ ] **Step 5: Write a failing CLI argument test**

```python
# tests/test_cli.py
from herb_price_pipeline.cli import build_parser


def test_cli_accepts_collection_scope():
    args = build_parser().parse_args(["collect", "--config", "config/series.json", "--start-year", "2020", "--end-year", "2026"])
    assert args.command == "collect"
    assert args.start_year == 2020
    assert args.end_year == 2026
```

- [ ] **Step 6: Run the CLI test and verify the RED state**

Run: `python -m pytest tests/test_cli.py -v`

Expected: fails because `herb_price_pipeline.cli` does not exist.

- [ ] **Step 7: Implement the CLI**

```python
# src/herb_price_pipeline/cli.py
import argparse
from datetime import datetime
from pathlib import Path

from .client import ZyctdClient
from .runner import run_collection


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="herb-price")
    subparsers = parser.add_subparsers(dest="command", required=True)
    collect = subparsers.add_parser("collect")
    collect.add_argument("--config", type=Path, default=Path("config/series.json"))
    collect.add_argument("--data-root", type=Path, default=Path("data"))
    collect.add_argument("--series-id")
    collect.add_argument("--start-year", type=int, default=2020)
    collect.add_argument("--end-year", type=int, default=datetime.now().year)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    result = run_collection(args.config, args.data_root, args.start_year, args.end_year, args.series_id, ZyctdClient())
    print(f"run_id: {result.run_id}")
    for item in result.report["series"]:
        print(f"{item['series_id']}: {item['status']}")
    print(f"csv: {result.csv_path}")
    print(f"quality: {result.report_path}")
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 8: Run all tests and commit**

Run: `python -m pytest -v`

Expected: all tests pass.

Commit:

```powershell
git add src/herb_price_pipeline/runner.py src/herb_price_pipeline/cli.py tests/test_runner.py tests/test_cli.py
git commit -m "feat: add batch collection command"
```

### Task 7: Documentation, live smoke run, and acceptance checks

**Files:**
- Create: `README.md`
- Generated: `data/raw/<date>/<run_id>/*.json`
- Generated: `data/processed/<run_id>/prices.csv`
- Generated: `data/reports/<run_id>/quality.json`

- [ ] **Step 1: Write the README with exact setup and run commands**

````markdown
# 中药材价格采集器

## 安装

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

## 测试

```powershell
.venv\Scripts\python -m pytest -v
```

## 采集全部已配置序列

```powershell
.venv\Scripts\python -m herb_price_pipeline.cli collect --config config/series.json --start-year 2020 --end-year 2026
```

程序不需要 Cookie 或登录 Token。原始响应写入 `data/raw`，规范价格写入 `data/processed`，质量报告写入 `data/reports`。来源接口没有给出价格单位，因此首版 `unit` 留空、`unit_status` 为 `unknown`。连续日期重复价格按来源原样保留；缺失日期只报告，不插值。
````

- [ ] **Step 2: Run the complete automated suite**

Run: `python -m pytest -v`

Expected: all tests pass with no warnings or errors.

- [ ] **Step 3: Run one live series as a low-frequency smoke test**

Run:

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --series-id zyctd-dangshen-hehuachi-gansu-xiaotiao --start-year 2020 --end-year 2026
```

Expected report values for the source snapshot previously checked on 2026-10-14: `record_count` 2478, first date `2020-01-01`, last date `2026-10-14`, one missing day, 41 distinct prices, and 58 price changes. If the live source has changed, record the new result rather than changing the parser to force the old counts.

- [ ] **Step 4: Run all three configured series**

Run:

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --start-year 2020 --end-year 2026
```

Expected: three raw JSON files, one CSV, one report, no credential use, and at least 3 seconds between requests. The report must show three successful series. Compare the output with the earlier evidence: 6849 total rows at the 2026-10-14 snapshot, with the known long gap in the 荷花池／中条 series. Source updates may increase or revise the counts.

- [ ] **Step 5: Verify traceability and non-overwrite behavior**

Run the same command a second time. Confirm that the two printed `run_id` values differ, both run directories remain present, every CSV row points to an existing raw JSON file, and each `raw_sha256` matches the referenced file.

- [ ] **Step 6: Commit documentation**

```powershell
git add README.md
git commit -m "docs: document price collection workflow"
```

- [ ] **Step 7: Final repository verification**

Run: `git status --short` and `python -m pytest -v`.

Expected: generated `data/` files remain ignored, Git working tree is clean, and all tests pass.

