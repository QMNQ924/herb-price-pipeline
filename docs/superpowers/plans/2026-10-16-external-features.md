# External Feature Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible pipeline that collects production-area weather, validates curated production/policy/supply evidence, and emits leakage-safe weekly feature rows for the six-herb price dataset.

**Architecture:** Add an `external` package for source acquisition and evidence validation, plus a `features` package for deterministic weekly aggregation and as-of joins. Raw weather responses remain immutable, curated evidence stays version-controlled, and every generated feature batch records input hashes and quality metrics.

**Tech Stack:** Python 3.11+, httpx, pandas 2.2, standard-library dataclasses/CSV/JSON/hashlib, pytest

---

## File map

| Path | Responsibility |
| --- | --- |
| `src/herb_price_pipeline/external/models.py` | Typed external-data records |
| `src/herb_price_pipeline/external/config.py` | Production-area and curated CSV validation |
| `src/herb_price_pipeline/external/weather_client.py` | NASA POWER request and retry behavior |
| `src/herb_price_pipeline/external/weather_parser.py` | JSON-to-daily-weather conversion |
| `src/herb_price_pipeline/external/storage.py` | Raw weather, normalized CSV and report artifacts |
| `src/herb_price_pipeline/external/runner.py` | One-request-per-area weather batch orchestration |
| `src/herb_price_pipeline/features/prices.py` | Read official price batches and aggregate weekly price features |
| `src/herb_price_pipeline/features/weather.py` | Aggregate daily weather and join by production area |
| `src/herb_price_pipeline/features/slow_variables.py` | Leakage-safe production, policy and supply joins |
| `src/herb_price_pipeline/features/builder.py` | Assemble and persist one feature batch |
| `src/herb_price_pipeline/features/quality.py` | Feature coverage and leakage checks |
| `config/external/*` | Versioned mappings and curated public evidence |
| `tests/fixtures/nasa_power_daily_sample.json` | Offline NASA response fixture |

## Task 1: Add external-data models and strict configuration loaders

**Files:**
- Create: `src/herb_price_pipeline/external/__init__.py`
- Create: `src/herb_price_pipeline/external/models.py`
- Create: `src/herb_price_pipeline/external/config.py`
- Create: `tests/test_external_config.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: Write failing model and mapping-loader tests**

Add tests covering resolved and unresolved mappings, duplicate `herb + origin` keys, invalid coordinates, missing evidence URLs, and curated dates where `known_from < published_at`.

```python
def test_mapping_loader_keeps_explicit_unresolved_origin(tmp_path: Path) -> None:
    path = tmp_path / "areas.json"
    path.write_text(json.dumps({"mappings": [
        {"herb": "甘草", "origin": "较广", "status": "unresolved",
         "reason": "来源字段不是行政区域"}
    ]}, ensure_ascii=False), encoding="utf-8")

    mappings = load_production_areas(path)

    assert mappings[("甘草", "较广")].status == "unresolved"
    assert mappings[("甘草", "较广")].areas == ()


def test_resolved_mapping_requires_valid_coordinates_and_source(tmp_path: Path) -> None:
    path = tmp_path / "areas.json"
    path.write_text(json.dumps({"mappings": [
        {"herb": "当归", "origin": "甘肃", "status": "resolved", "areas": [{
            "area_id": "gansu-minxian", "province": "甘肃省", "city": "定西市",
            "county": "岷县", "region_code": "CN-GS-DX-MX",
            "latitude": 95.0, "longitude": 104.04,
            "coordinate_system": "WGS84",
            "coordinate_source_url": "https://www.openstreetmap.org/?mlat=34.43811&mlon=104.03688#map=10/34.43811/104.03688",
            "coordinate_retrieved_at": "2026-10-16",
            "weight": 1.0, "mapping_precision": "county_proxy",
            "mapping_basis": "岷县当归主产区", "source_url": "https://www.gansu.gov.cn/"
        }]}
    ]}, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ExternalConfigError, match="latitude"):
        load_production_areas(path)
```

- [ ] **Step 2: Run the targeted tests and confirm the import failure**

Run: `python -m pytest tests/test_external_config.py -v`

Expected: FAIL because `herb_price_pipeline.external.config` does not exist.

- [ ] **Step 3: Add pandas and implement immutable record types**

Add `"pandas>=2.2,<3"` to project dependencies. Define these dataclasses in `external/models.py`:

```python
@dataclass(frozen=True)
class ProductionArea:
    area_id: str
    province: str
    city: str
    county: str
    region_code: str
    latitude: float
    longitude: float
    coordinate_system: str
    coordinate_source_url: str
    coordinate_retrieved_at: date
    weight: float
    mapping_precision: str
    mapping_basis: str
    source_url: str


@dataclass(frozen=True)
class AreaMapping:
    herb: str
    origin: str
    status: str
    reason: str | None
    areas: tuple[ProductionArea, ...]


@dataclass(frozen=True)
class WeatherRecord:
    area_id: str
    weather_date: date
    temperature_mean_c: float | None
    temperature_max_c: float | None
    temperature_min_c: float | None
    precipitation_mm: float | None
    relative_humidity_pct: float | None
    wind_speed_m_s: float | None
    solar_radiation_kwh_m2_day: float | None
```

Define `ProductionStatistic`, `PolicyEvent`, and `SupplySignal` with the exact columns introduced in Task 2. `ProductionStatistic.feature_scope` is either `origin_level` or `representative_county_context`; `PolicyEvent.applicability` is either `origin_level` or `context_only`. Monetary and quantity fields use `Decimal`; dates use `date`.

- [ ] **Step 4: Implement strict loaders**

`load_production_areas(path)` returns `dict[tuple[str, str], AreaMapping]`. It must reject duplicate keys, unknown status, resolved mappings without areas, unresolved mappings with areas, coordinates outside valid ranges, empty `region_code`, any coordinate system other than `WGS84`, non-HTTPS coordinate or mapping sources, invalid ISO coordinate retrieval dates, weights outside `(0, 1]`, resolved weights not summing to 1 within `1e-9`, and unsafe `area_id` values.

`load_production_statistics`, `load_policy_events`, and `load_supply_signals` use `csv.DictReader`, validate the exact header order from Task 2, reject duplicate record IDs, parse ISO dates, require HTTPS evidence, enforce `published_at <= known_from`, and reject values outside the declared `feature_scope` and `applicability` enums.

```python
class ExternalConfigError(ValueError):
    """An external mapping or curated evidence file is invalid."""


def _https_url(value: str, context: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ExternalConfigError(f"{context} must be an HTTPS URL")
    return value
```

- [ ] **Step 5: Run the loader tests**

Run: `python -m pytest tests/test_external_config.py -v`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add pyproject.toml src/herb_price_pipeline/external tests/test_external_config.py
git commit -m "feat: validate external feature configurations"
```

## Task 2: Add production-area mappings and curated evidence tables

**Files:**
- Create: `config/external/production_areas.json`
- Create: `config/external/production_statistics.csv`
- Create: `config/external/policy_events.csv`
- Create: `config/external/supply_signals.csv`
- Create: `docs/data/external-source-register.md`
- Modify: `tests/test_external_config.py`

- [ ] **Step 1: Add a failing repository-coverage test**

Load the six price configuration files, derive all unique `(herb, origin)` pairs, and require an exact set match with `production_areas.json`. Assert that `("甘草", "较广")` is unresolved and that no unresolved mapping contains coordinates.

```python
def test_repository_area_mapping_covers_every_price_origin() -> None:
    configured = {
        (series.herb, series.origin)
        for path in PRICE_CONFIGS
        for series in load_series(path)
    }
    mappings = load_production_areas(Path("config/external/production_areas.json"))
    assert set(mappings) == configured
    assert mappings[("甘草", "较广")].status == "unresolved"
```

- [ ] **Step 2: Run the coverage test and confirm missing files**

Run: `python -m pytest tests/test_external_config.py::test_repository_area_mapping_covers_every_price_origin -v`

Expected: FAIL with `FileNotFoundError` for `config/external/production_areas.json`.

- [ ] **Step 3: Create the mapping file with evidence-backed states**

Create exactly these ten mapping keys:

| Herb | Origin | State | Representative production area |
| --- | --- | --- | --- |
| 党参 | 甘肃 | resolved | 渭源县 |
| 黄芪 | 甘肃 | resolved | 陇西县 |
| 当归 | 甘肃 | resolved | 岷县 |
| 甘草 | 甘肃 | resolved | 金塔县 |
| 甘草 | 新疆 | resolved | 哈巴河县 |
| 甘草 | 较广 | unresolved | 非地理标签 |
| 白术 | 安徽 | unresolved | 无法证明当前规格对应具体县 |
| 白术 | 河北 | unresolved | 无法证明当前规格对应具体县 |
| 茯苓 | 安徽 | resolved | 金寨县 |
| 茯苓 | 云南 | resolved | 双柏县 |

Use the following administrative-centre proxy coordinates, one area with `weight: 1.0` for each resolved mapping, and `mapping_precision: "county_proxy"`. Each area also records the exact administrative `region_code`, `coordinate_system: "WGS84"`, its coordinate-specific OpenStreetMap HTTPS URL, and `coordinate_retrieved_at: "2026-10-16"`:

| `area_id` | Latitude | Longitude |
| --- | ---: | ---: |
| `gansu-weiyuan` | 35.13649 | 104.21536 |
| `gansu-longxi` | 35.00391 | 104.63446 |
| `gansu-minxian` | 34.43811 | 104.03688 |
| `gansu-jinta` | 39.98304 | 98.90210 |
| `xinjiang-habahe` | 48.06046 | 86.41920 |
| `anhui-jinzhai` | 31.68162 | 115.87818 |
| `yunnan-shuangbai` | 24.68882 | 101.64205 |

Record the government evidence URLs in `docs/data/external-source-register.md`. Government herb evidence justifies the representative county; the separate OpenStreetMap link identifies the WGS84 county administrative-centre proxy used by NASA POWER. Document that OSM is an open geographic reference rather than government authority and that the point is not a field. Do not substitute market-city coordinates for unresolved white-atractylodes origins.

Use these exact production-area evidence URLs:

| Mapping | Evidence URL |
| --- | --- |
| 甘肃党参、黄芪、当归、甘草 | `https://www.gsngd.gov.cn/article/wmverno4LoqJXL4d/xzwDAVWwrKog4Ov2.html` |
| 新疆甘草 | `https://wjw.xinjiang.gov.cn/hfpc/zhgl8/202208/3dbfc887a0ca48abad4136e107474c14.shtml` |
| 安徽茯苓 | `https://jhs.moa.gov.cn/cyfp/202404/t20240428_6454506.htm` |
| 云南茯苓 | `https://www.cxshb.gov.cn/info/1041/48292.htm` |

- [ ] **Step 4: Create the curated CSV schemas and initial evidence rows**

Use these exact headers:

```text
production_statistics.csv:
record_id,herb,origin,region_code,feature_scope,metric,value,unit,period_start,period_end,published_at,known_from,source_org,source_title,source_url

policy_events.csv:
record_id,herb,origin,region_code,applicability,policy_type,published_at,known_from,effective_start,effective_end,subsidy_yuan_per_mu,budget_yuan,minimum_area_mu,insurance_support,evidence_level,source_org,source_title,source_url

supply_signals.csv:
record_id,herb,origin,region_code,signal_date,known_from,metric,value,unit,source_level,source_org,source_title,source_url
```

Seed only evidence already verified in the design research:

- 云南茯苓 2020 planting area and production from the Yunnan government industry report;
- 双柏茯苓 2024 planting area and fresh production from the county government report;
- 2022 insurance eligibility for 当归、党参、黄芪 from the Ministry of Finance response;
- 2025 和政县 per-mu subsidy for 当归、党参、黄芪;
- 2025 云南茯苓 policy support without inventing a per-mu amount;
- 2026-06-03 岷县 market arrival and transaction volumes for 当归、黄芪、党参, marked `merchant_report` and known on 2026-06-04.

Use these exact evidence URLs for the initial rows:

| Evidence | URL |
| --- | --- |
| 云南 2020 茯苓面积和产量 | `https://nync.yn.gov.cn/uploadfile/s38/2023/0518/20230518045813145.pdf` |
| 双柏 2024 茯苓面积和产量 | `https://www.cxshb.gov.cn/info/1041/48292.htm` |
| 财政部 2022 地方优势特色农产品保险答复 | `https://jrs.mof.gov.cn/jytafwgk_8316/2022jytafwgk/zxwytafwgk/202206/t20220628_3822385.htm` |
| 和政县 2025 农业产业奖补方案 | `https://www.hezheng.gov.cn/hzx/zfxxgk/fdzdgknr/zdmsxx/snbt/art/2025/art_22dd26daf3d14562a88739701e649c27.html` |
| 云南 2025 云茯苓政策答复 | `https://lcj.yn.gov.cn/html/2025/jianyitianbanli_0610/74766.html` |
| 岷县 2026-06-03 产销统计 | `https://m.zyctd.com/zixun/201/1111466.html` |

Rows without a published numeric amount leave the numeric cell empty. Each distinct metric gets its own row and stable lowercase `record_id`.

Encode the initial numeric records exactly as follows:

| Record IDs | Herb/origin | Period or signal date | Values | `known_from` |
| --- | --- | --- | --- | --- |
| `prod-fuling-yunnan-2020-area`, `prod-fuling-yunnan-2020-output` | 茯苓/云南 | 2020 calendar year | `feature_scope=origin_level`; `planted_area=64472 mu`; `production=35290.6 tonne` | 2023-05-18 |
| `prod-fuling-shuangbai-2024-area`, `prod-fuling-shuangbai-2024-output` | 茯苓/云南 | 2024 calendar year | `feature_scope=representative_county_context`; `planted_area=132000 mu`; `fresh_production_sales=28600 tonne` | 2025-05-26 |
| `policy-insurance-{herb}-2022` | 当归、党参、黄芪/甘肃 | starts 2022-06-28 | `insurance_support=true`; monetary fields empty | 2022-06-28 |
| `policy-hezheng-{herb}-2025` | 当归、党参、黄芪/甘肃 | 2025-04-01 through 2025-12-31 | `subsidy_yuan_per_mu=500`; `minimum_area_mu=50` | 2025-04-01 |
| `policy-fuling-yunnan-2025` | 茯苓/云南 | starts 2025-06-03 | direction-level support; numeric fields empty | 2025-06-10 |
| `supply-minxian-{herb}-20260603-arrival` | 当归、黄芪、党参/甘肃 | 2026-06-03 | `82`, `98`, `32 tonne` respectively | 2026-06-04 |
| `supply-minxian-{herb}-20260603-traded` | 当归、黄芪、党参/甘肃 | 2026-06-03 | `8.2`, `16.7`, `11.2 tonne` respectively | 2026-06-04 |

Set `published_at` equal to the source publication date shown above. Use `region_code=CN-YN` for provincial Yunnan records, `CN-YN-CX-SB` for Shuangbai, `CN` for the national insurance eligibility, `CN-GS-LX-HZ` for Hezheng, and `CN-GS-DX-MX` for Minxian. Set provincial Yunnan production to `feature_scope=origin_level` and Shuangbai production to `feature_scope=representative_county_context`. Set the national insurance and Yunnan Fuling policy to `applicability=origin_level`, and the three Hezheng rows to `applicability=context_only`. Use `evidence_level=explicit_amount` for the Hezheng subsidy, `eligibility_only` for insurance, and `direction_only` for the Yunnan policy. Use `source_level=merchant_report` for all six Minxian supply rows.

- [ ] **Step 5: Document every source and modeling limitation**

`external-source-register.md` must list the source title, publisher, URL, publication date, extracted fields, reliability tier, applicable region, and the reason each representative county was selected. It must document `feature_scope` and `applicability` downstream rules, all coordinate source URLs, the 2026-10-16 manual check, OSM's non-government-authority limitation, and NASA POWER reproducibility. Explicitly state that `较广` and unresolved white-atractylodes origins receive missing weather features.

- [ ] **Step 6: Run configuration coverage and validation**

Run: `python -m pytest tests/test_external_config.py -v`

Expected: PASS with all ten keys and all curated rows valid.

- [ ] **Step 7: Commit**

```powershell
git add config/external docs/data/external-source-register.md tests/test_external_config.py
git commit -m "data: register external feature evidence"
```

## Task 3: Implement the NASA POWER client and parser

**Files:**
- Create: `src/herb_price_pipeline/external/weather_client.py`
- Create: `src/herb_price_pipeline/external/weather_parser.py`
- Create: `tests/fixtures/nasa_power_daily_sample.json`
- Create: `tests/test_weather_client.py`
- Create: `tests/test_weather_parser.py`

- [ ] **Step 1: Add failing request and retry tests**

Use `httpx.MockTransport` to assert a GET to `https://power.larc.nasa.gov/api/temporal/daily/point` with `community=AG`, `format=JSON`, `time-standard=LST`, `start/end` in `YYYYMMDD`, coordinates, and these seven parameters:

```python
POWER_PARAMETERS = (
    "T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR",
    "RH2M", "WS2M", "ALLSKY_SFC_SW_DWN",
)
```

Test one transport retry, one HTTP 429 with bounded `Retry-After`, terminal 5xx failure, non-JSON response preservation, and a response root that is not an object.

- [ ] **Step 2: Add failing parser tests**

The fixture covers three dates, one `-999` missing sentinel, and all seven variables. Assert sorted `WeatherRecord` output, `-999 -> None`, mismatched parameter date sets rejected, duplicate dates impossible, and requested-range clipping.

- [ ] **Step 3: Run both test files and confirm missing modules**

Run: `python -m pytest tests/test_weather_client.py tests/test_weather_parser.py -v`

Expected: FAIL because the weather modules do not exist.

- [ ] **Step 4: Implement `NasaPowerClient`**

Follow the existing `ZyctdClient` context-manager pattern. Use `httpx.Timeout(30.0, read=60.0)`, `trust_env=False`, four total attempts, retry delays `(2, 5, 10)`, and a maximum `Retry-After` of 60 seconds.

```python
@dataclass(frozen=True)
class WeatherFetchResult:
    raw_bytes: bytes
    payload: dict[str, Any]
    fetched_at: datetime
    request_url: str


def fetch(self, area: ProductionArea, start_date: date, end_date: date) -> WeatherFetchResult:
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")
    params = {
        "parameters": ",".join(POWER_PARAMETERS),
        "community": "AG",
        "longitude": f"{area.longitude:.5f}",
        "latitude": f"{area.latitude:.5f}",
        "start": start_date.strftime("%Y%m%d"),
        "end": end_date.strftime("%Y%m%d"),
        "format": "JSON",
        "time-standard": "LST",
    }
```

Define `WeatherFetchError` and `WeatherRateLimitExceeded`; attach `raw_bytes` to errors when a response body exists. Do not include response bodies or full query URLs in exception messages.

- [ ] **Step 5: Implement strict parsing**

Require `payload["properties"]["parameter"]` to contain all seven parameter objects. Build the union of dates, reject any parameter with a different date set, parse `YYYYMMDD`, clip to the requested range, convert finite numeric values, and treat exactly `-999` as missing.

```python
FIELD_BY_PARAMETER = {
    "T2M": "temperature_mean_c",
    "T2M_MAX": "temperature_max_c",
    "T2M_MIN": "temperature_min_c",
    "PRECTOTCORR": "precipitation_mm",
    "RH2M": "relative_humidity_pct",
    "WS2M": "wind_speed_m_s",
    "ALLSKY_SFC_SW_DWN": "solar_radiation_kwh_m2_day",
}
```

- [ ] **Step 6: Run client and parser tests**

Run: `python -m pytest tests/test_weather_client.py tests/test_weather_parser.py -v`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add src/herb_price_pipeline/external tests/test_weather_client.py tests/test_weather_parser.py tests/fixtures/nasa_power_daily_sample.json
git commit -m "feat: collect and parse NASA weather data"
```

## Task 4: Persist auditable weather batches

**Files:**
- Create: `src/herb_price_pipeline/external/storage.py`
- Create: `src/herb_price_pipeline/external/runner.py`
- Create: `tests/test_external_storage.py`
- Create: `tests/test_weather_runner.py`

- [ ] **Step 1: Add failing storage tests**

Test exact raw-byte preservation, SHA-256, UTF-8 BOM daily CSV, atomic replacement, safe `area_id`, unique run reservation, and these paths:

```text
data/external/raw/weather/{YYYY-MM-DD}/{run_id}/{area_id}.json
data/external/processed/weather/{run_id}/daily_weather.csv
data/external/reports/{run_id}/quality.json
data/external/.runs/{run_id}/
```

- [ ] **Step 2: Add failing runner tests**

Create two resolved mappings sharing the same `area_id` and one unresolved mapping. Assert one network call for the shared area, zero calls for the unresolved mapping, raw evidence retained after parser failure, a nonzero exit code on any resolved-area failure, and a report containing requested/resolved/unresolved/success/failed counts.

- [ ] **Step 3: Run the new tests and confirm missing modules**

Run: `python -m pytest tests/test_external_storage.py tests/test_weather_runner.py -v`

Expected: FAIL because storage and runner modules do not exist.

- [ ] **Step 4: Implement weather storage**

Reuse `_atomic_write` and `_validate_run_id` from the existing storage module. Define `WEATHER_FIELDS` in this exact order:

```python
WEATHER_FIELDS = [
    "area_id", "weather_date", "temperature_mean_c", "temperature_max_c",
    "temperature_min_c", "precipitation_mm", "relative_humidity_pct",
    "wind_speed_m_s", "solar_radiation_kwh_m2_day", "fetched_at",
    "raw_path", "raw_sha256",
]
```

Serialize missing numbers as empty cells, dates as ISO strings, and raw paths relative to the project root.

- [ ] **Step 5: Implement `run_weather_collection`**

```python
@dataclass(frozen=True)
class WeatherRunResult:
    run_id: str
    exit_code: int
    csv_path: Path
    report_path: Path
    report: dict[str, Any]


def run_weather_collection(
    areas_path: Path,
    data_root: Path,
    start_date: date,
    end_date: date,
    client: NasaPowerClient,
    run_id: str | None = None,
) -> WeatherRunResult:
```

Deduplicate resolved areas by `area_id`, fetch each once, persist raw before parsing, compute missing days and per-field missing counts, then write a sorted daily CSV and report even when some areas fail. Sanitize error messages so response data and URLs do not enter reports.

- [ ] **Step 6: Run storage and runner tests**

Run: `python -m pytest tests/test_external_storage.py tests/test_weather_runner.py -v`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add src/herb_price_pipeline/external tests/test_external_storage.py tests/test_weather_runner.py
git commit -m "feat: persist auditable weather batches"
```

## Task 5: Expose weather collection through the CLI

**Files:**
- Modify: `src/herb_price_pipeline/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Add failing CLI parser and dispatch tests**

Assert the command shape below and monkeypatch `NasaPowerClient` plus `run_weather_collection` so the test never uses the network.

```powershell
herb-price external-weather collect --areas-config config/external/production_areas.json --data-root data/external --start-date 2020-01-01 --end-date 2026-10-15
```

Also assert that the existing `collect` command still dispatches to `ZyctdClient` unchanged and invalid ISO dates exit through argparse.

- [ ] **Step 2: Run targeted CLI tests**

Run: `python -m pytest tests/test_cli.py -v`

Expected: FAIL because `external-weather` is not recognized.

- [ ] **Step 3: Refactor parser construction and dispatch**

Add an `external-weather` parser with a required nested `collect` action. Move client creation inside command-specific branches so a weather run never creates `ZyctdClient`.

```python
def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from None
```

Print run ID, per-area status, CSV path and report path; return the runner exit code.

- [ ] **Step 4: Run existing and new CLI tests**

Run: `python -m pytest tests/test_cli.py tests/test_client.py tests/test_runner.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/herb_price_pipeline/cli.py tests/test_cli.py
git commit -m "feat: add weather collection command"
```

## Task 6: Build deterministic weekly price features

**Files:**
- Create: `src/herb_price_pipeline/features/__init__.py`
- Create: `src/herb_price_pipeline/features/prices.py`
- Create: `tests/test_weekly_prices.py`

- [ ] **Step 1: Add failing aggregation tests**

Build a two-series fixture spanning a Sunday boundary and a price change. Assert Sunday week ends, last valid weekly close, mean/min/max, series-isolated lags, rolling values, `weeks_since_last_price_change`, and targets shifted by `-1` and `-4` within the same series.

```python
weekly = build_weekly_price_features(frame)
row = weekly.query("series_id == 'a' and week_end == '2024-01-07'").iloc[0]
assert row.price_close == 12.0
assert row.price_lag_1w == 10.0
assert row.target_price_1w == 13.0
```

Add tests rejecting duplicate `(series_id, quote_date)` rows with conflicting prices and identity changes within one series.

- [ ] **Step 2: Run the test and confirm the missing module**

Run: `python -m pytest tests/test_weekly_prices.py -v`

Expected: FAIL because `features.prices` does not exist.

- [ ] **Step 3: Implement official price-batch loading**

`read_price_runs(data_root, run_ids)` reads `processed/{run_id}/prices.csv`, requires the existing price CSV columns, parses dates and numeric prices, concatenates batches, and rejects duplicate series/date rows. It does not scan every processed directory implicitly.

- [ ] **Step 4: Implement weekly aggregation**

Use pandas `W-SUN`. Preserve only weeks containing at least one valid price observation; do not synthesize rows across the 585-day gap.

```python
PRICE_LAGS = (1, 2, 4, 8, 13)
ROLLING_WINDOWS = (4, 8, 13)

grouped = daily.groupby(
    ["series_id", "herb", "market", "origin", "specification", pd.Grouper(key="quote_date", freq="W-SUN")],
    sort=True,
    observed=True,
)
weekly = grouped["price"].agg(price_close="last", price_mean="mean", price_min="min", price_max="max").reset_index()
weekly = weekly.rename(columns={"quote_date": "week_end"})
```

Within each series, derive lags, rolling mean/std, weeks since change, and future targets. Sort by `series_id, week_end` before returning.

- [ ] **Step 5: Run weekly price tests**

Run: `python -m pytest tests/test_weekly_prices.py -v`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add src/herb_price_pipeline/features tests/test_weekly_prices.py
git commit -m "feat: derive weekly price features"
```

## Task 7: Add weekly weather, as-of statistics, policy and supply features

**Files:**
- Create: `src/herb_price_pipeline/features/weather.py`
- Create: `src/herb_price_pipeline/features/slow_variables.py`
- Create: `tests/test_external_feature_joins.py`

- [ ] **Step 1: Add failing weather aggregation tests**

Assert weekly mean/max/min temperature, precipitation sum, humidity/wind/radiation mean, rain-day count, trailing dry-day count, and four-week anomalies. Assert unresolved mappings produce null weather fields plus `weather_missing=True`.

- [ ] **Step 2: Add failing as-of and policy tests**

Use a statistic with `period_end=2023-12-31`, `published_at=2024-03-01`, and `known_from=2024-03-01`. Assert it is absent on 2024-02-25 and visible on 2024-03-03. Add an `origin_level` provincial statistic and a later `representative_county_context` statistic for the same herb/origin; assert the county record appears only in a separate context column and never fills or overwrites the provincial direct column. Add policies known before their effective dates and assert they become visible only after both dates have passed. Assert `context_only` policies affect only context counts/flags and never `active_policy_count`, insurance support, or subsidy amounts.

```python
assert before.loc[0, "production_area_mu_missing"]
assert after.loc[0, "production_area_mu"] == 120000
assert not_policy_week.loc[0, "active_policy_count"] == 0
assert policy_week.loc[0, "active_policy_count"] == 1
```

- [ ] **Step 3: Add failing supply-availability tests**

For `signal_date=2026-06-03` and `known_from=2026-06-04`, assert the record appears in the week ending 2026-06-07, never in the previous week. Assert unlike units remain separate columns and are not summed.

- [ ] **Step 4: Run the join tests and confirm missing modules**

Run: `python -m pytest tests/test_external_feature_joins.py -v`

Expected: FAIL because weather and slow-variable feature modules do not exist.

- [ ] **Step 5: Implement weekly weather features**

`build_weekly_weather(daily_weather)` groups by `area_id` and `W-SUN`. `attach_weather(price_weekly, mappings, weather_weekly)` maps resolved `herb + origin` pairs to the configured area, applies weights, and keeps unresolved rows with null weather plus a missing flag. Reject multi-area weights that do not sum to one.

- [ ] **Step 6: Implement leakage-safe slow-variable joins**

Split production statistics by `feature_scope` before joining. For `origin_level`, use `merge_asof(..., direction="backward", allow_exact_matches=True)` separately per `(herb, origin, metric, unit)` and pivot only these metric/unit pairs into direct training columns:

```python
PRODUCTION_FEATURES = {
    ("planted_area", "mu"): "production_area_mu",
    ("production", "tonne"): "production_tonne",
    ("yield", "kg_per_mu"): "production_yield_kg_per_mu",
}
```

For `representative_county_context`, use the same leakage-safe join but write only separate context columns, including `context_production_area_mu` and `context_fresh_production_sales_tonne`; never use these values to fill or overwrite `production_area_mu`, `production_tonne`, or other origin-level features.

For policies, require `known_from <= week_end`, `effective_start <= week_end`, and empty `effective_end` or `week_end <= effective_end`. Compute `active_policy_count`, maximum and sum of explicit per-mu subsidies, insurance support, and weeks since latest effective start only from `applicability=origin_level`. Records with `applicability=context_only` contribute only separate `context_policy_count` and context flags; they must never enter active subsidy amounts or direct origin-level policy aggregates. Unknown monetary values remain null.

For supply, define `available_date = max(signal_date, known_from)`, assign it to `W-SUN`, aggregate only equal metric/unit groups, and create `*_missing` plus weeks-since-last-record fields.

- [ ] **Step 7: Run join tests**

Run: `python -m pytest tests/test_external_feature_joins.py -v`

Expected: PASS.

- [ ] **Step 8: Commit**

```powershell
git add src/herb_price_pipeline/features tests/test_external_feature_joins.py
git commit -m "feat: join leakage-safe external features"
```

## Task 8: Assemble feature batches, quality reports and manifests

**Files:**
- Create: `src/herb_price_pipeline/features/quality.py`
- Create: `src/herb_price_pipeline/features/builder.py`
- Create: `tests/test_feature_builder.py`

- [ ] **Step 1: Add a failing end-to-end builder test**

Create temporary price/weather/curated inputs and call `build_weekly_feature_batch` twice with different output run IDs. Assert identical `weekly_features.csv` SHA-256, exact split boundaries, input hashes in `manifest.json`, unresolved mapping warnings, per-column missing rates, and target availability counts.

```python
assert first.manifest["output_sha256"] == second.manifest["output_sha256"]
assert set(frame.loc[frame.week_end <= "2024-12-29", "split"]) == {"train"}
assert set(frame.loc[frame.week_end.between("2025-01-01", "2025-12-31"), "split"]) == {"validation"}
assert set(frame.loc[frame.week_end >= "2026-01-01", "split"]) == {"test"}
```

Add negative tests for a missing input run, mismatched raw hash, existing output directory, and any selected statistic whose `known_from > week_end`.

- [ ] **Step 2: Run the builder test and confirm missing modules**

Run: `python -m pytest tests/test_feature_builder.py -v`

Expected: FAIL because builder and feature-quality modules do not exist.

- [ ] **Step 3: Implement quality checks**

`build_feature_quality(frame, mappings, source_counts)` returns series/row/split counts, target availability, per-column missing rates, resolved/unresolved mapping counts, supply-source tier counts, and min/max dates. `assert_no_future_information(frame)` raises if any retained `*_known_from` exceeds `week_end` or any lag/target invariant fails.

- [ ] **Step 4: Implement deterministic batch assembly**

```python
@dataclass(frozen=True)
class FeatureBuildResult:
    run_id: str
    csv_path: Path
    manifest_path: Path
    quality_path: Path
    manifest: dict[str, Any]
    quality: dict[str, Any]


def build_weekly_feature_batch(
    data_root: Path,
    weather_run_id: str,
    price_run_ids: tuple[str, ...],
    areas_path: Path,
    production_stats_path: Path,
    policy_events_path: Path,
    supply_signals_path: Path,
    output_root: Path,
    run_id: str | None = None,
) -> FeatureBuildResult:
```

Write `weekly_features.csv` with UTF-8 BOM, stable column order, ISO dates and blank missing values. Write `manifest.json` and `quality.json` atomically. The manifest includes all input paths and SHA-256 values, run IDs, week definition `W-SUN`, split boundaries, feature columns, target columns, output row count, and output SHA-256. Build time is allowed to differ; the CSV hash must remain deterministic.

- [ ] **Step 5: Run builder tests**

Run: `python -m pytest tests/test_feature_builder.py -v`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add src/herb_price_pipeline/features tests/test_feature_builder.py
git commit -m "feat: build reproducible weekly training data"
```

## Task 9: Add the feature-build CLI and documentation

**Files:**
- Modify: `src/herb_price_pipeline/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `.gitignore`
- Modify: `README.md`

- [ ] **Step 1: Add failing feature-command tests**

Assert parsing and dispatch for:

```powershell
herb-price features build-weekly `
  --weather-run 20261016T120000000000Z `
  --price-runs 20261014T104104891034Z,20261015T072242518032Z,20261015T072412829149Z,20261015T072446923258Z,20261015T072522098903Z,20261015T072605547209Z `
  --areas-config config/external/production_areas.json `
  --production-stats config/external/production_statistics.csv `
  --policy-events config/external/policy_events.csv `
  --supply-signals config/external/supply_signals.csv
```

Assert empty run lists are rejected and the CLI prints CSV, manifest and quality paths.

- [ ] **Step 2: Run CLI tests and confirm failure**

Run: `python -m pytest tests/test_cli.py -v`

Expected: FAIL because `features build-weekly` is not recognized.

- [ ] **Step 3: Implement feature CLI dispatch**

Add `--data-root` defaulting to `data`, `--output-root` defaulting to `data/features`, and exact config defaults from the command above. Parse comma-separated run IDs into a nonempty tuple and pass them explicitly to `build_weekly_feature_batch`.

- [ ] **Step 4: Update ignored generated-data paths**

Add:

```text
data/external/raw/
data/external/processed/
data/external/reports/
data/external/.runs/
data/features/
```

Keep `config/external/`, the source register and offline fixtures version-controlled.

- [ ] **Step 5: Document collection, build and interpretation**

README must contain installation with pandas, both PowerShell commands, artifact layout, all six price run IDs, `W-SUN` semantics, train/validation/test boundaries, unresolved-origin behavior, `known_from` leakage protection, and the fact that the generated dataset does not itself prove an LSTM is accurate.

- [ ] **Step 6: Run CLI and documentation-adjacent tests**

Run: `python -m pytest tests/test_cli.py tests/test_external_config.py tests/test_feature_builder.py -v`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add src/herb_price_pipeline/cli.py tests/test_cli.py .gitignore README.md
git commit -m "docs: expose external feature workflow"
```

## Task 10: Verify the full implementation and collect the real weather batch

**Files:**
- Generated and ignored: `data/external/**`
- Generated and ignored: `data/features/**`

- [ ] **Step 1: Install the updated project**

Run: `.venv\Scripts\python -m pip install -e ".[dev]"`

Expected: exit code 0 with pandas installed.

- [ ] **Step 2: Run the complete automated suite**

Run: `.venv\Scripts\python -m pytest -v`

Expected: all tests PASS with zero failures.

- [ ] **Step 3: Collect the real NASA POWER batch**

Run and retain the first output line as the weather run ID:

```powershell
$weatherOutput = & .venv\Scripts\herb-price external-weather collect `
  --areas-config config/external/production_areas.json `
  --data-root data/external `
  --start-date 2020-01-01 `
  --end-date 2026-10-15
$weatherRun = $weatherOutput | Select-Object -First 1
$weatherOutput
```

Expected: exit code 0; every resolved `area_id` succeeds; unresolved mappings are reported but do not cause failure.

- [ ] **Step 4: Build the real weekly feature batch**

Use the weather run ID captured by Step 3:

```powershell
.venv\Scripts\herb-price features build-weekly `
  --weather-run $weatherRun `
  --price-runs 20261014T104104891034Z,20261015T072242518032Z,20261015T072412829149Z,20261015T072446923258Z,20261015T072522098903Z,20261015T072605547209Z `
  --areas-config config/external/production_areas.json `
  --production-stats config/external/production_statistics.csv `
  --policy-events config/external/policy_events.csv `
  --supply-signals config/external/supply_signals.csv
```

Expected: exit code 0 and printed paths for `weekly_features.csv`, `manifest.json`, and `quality.json`.

- [ ] **Step 5: Inspect objective acceptance metrics**

Verify from the generated quality files:

- 38 price series are represented;
- the train, validation and test splits are all nonempty;
- both target columns have nonzero usable rows;
- unresolved 甘草“较广” and white-atractylodes mappings have weather missing flags;
- no `known_from` date exceeds its row's `week_end`;
- resolved weather areas have no duplicate dates;
- input and output SHA-256 fields are present.

- [ ] **Step 6: Verify the working tree contains only intended source changes**

Run: `git status --short`

Expected: no generated weather or feature artifacts appear because their directories are ignored.

- [ ] **Step 7: Record final verification**

Append the real weather run ID, feature run ID, row counts, split counts, unresolved mapping count and test total to the README verification section, then commit:

```powershell
git add README.md
git commit -m "docs: record external feature verification"
```
