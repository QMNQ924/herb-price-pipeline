# 中药材天地网价格采集器设计

日期：2026-10-14  
状态：已确认设计，等待实现计划

## 1. 目标与范围

首版建立一个配置驱动的 Python 采集器，从中药材天地网已经验证的公开价格接口批量获取指定“品种、市场、产地、规格”序列，同时保存原始证据、规范化日价格和质量报告。

首轮纳入已经实际验证的三条党参序列：

1. 亳州药市／甘肃／中条；
2. 荷花池药市／甘肃／中条；
3. 荷花池药市／甘肃／小条。

安国、玉林及亳州小条等序列在确认请求参数后只需追加配置，不修改采集代码。首版不自动发现网站全部品种，不进行数据库入库、插值、预测训练、定时调度或浏览器自动化。

## 2. 已验证的接口边界

采集接口：

```text
POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice
```

请求使用 JSON 正文，核心字段为：

```json
{
  "init": 0,
  "tcmId": "132",
  "productId": 7,
  "areaId": 510199,
  "priceType": "day",
  "mId": 15101990001320200,
  "mbsId": 13202,
  "years": "2020,2021,2022,2023,2024,2025,2026"
}
```

接口已在不携带 Cookie、登录 Token 和个人认证信息时返回成功。采集器不得读取、保存或发送用户登录凭据。必要请求头只保留 `Accept`、`Content-Type`、`plat_id`、`X-Requested-With` 和来源页面 `Referer`。

成功响应必须满足：HTTP 状态为 200、业务字段 `code` 为 0、`data.ChartPriceList` 为数组。每个日价格项必须包含可解析的 `CreateDate` 和非空数值 `Price`。`data.TodayPriceInfo` 用于核对品种、市场和规格身份，但不能替代配置中的标准名称。

## 3. 项目结构

```text
herb-price-pipeline/
├─ pyproject.toml
├─ README.md
├─ config/
│  └─ series.json
├─ src/herb_price_pipeline/
│  ├─ __init__.py
│  ├─ models.py
│  ├─ client.py
│  ├─ parser.py
│  ├─ storage.py
│  ├─ quality.py
│  └─ cli.py
├─ tests/
│  ├─ fixtures/
│  │  └─ get_spec_price_sample.json
│  ├─ test_config.py
│  ├─ test_parser.py
│  ├─ test_storage.py
│  └─ test_quality.py
├─ data/
│  ├─ raw/
│  ├─ processed/
│  └─ reports/
└─ docs/superpowers/
   ├─ specs/
   └─ plans/
```

各模块职责保持单一：`client.py` 只负责低频 HTTP 请求；`parser.py` 把响应转换为规范记录；`storage.py` 原子保存原始证据和 CSV；`quality.py` 计算覆盖与缺失；`cli.py` 串联流程；`models.py` 定义配置与记录类型。

## 4. 配置模型

每条序列使用稳定的本地 `series_id`，并保存标准名称和来源参数：

```json
{
  "series_id": "zyctd-dangshen-bozhou-gansu-zhongtiao",
  "herb": "党参",
  "market": "亳州药市",
  "origin": "甘肃",
  "specification": "中条",
  "unit": null,
  "request": {
    "tcmId": "132",
    "productId": 7,
    "areaId": 341699,
    "mId": 13416990001320100,
    "mbsId": 13201
  }
}
```

年份不固化在单条序列中，由命令行参数指定；默认范围为 2020 年至运行当年。`priceType` 固定为 `day`，`init` 固定为 0。配置加载时拒绝重复 `series_id`、空名称、空请求字段和非整数 ID。

## 5. 数据流与输出

一次运行按配置顺序处理序列：

1. 构造年份字符串和请求正文；
2. 发出单个请求并检查 HTTP 与业务状态；
3. 先把完整响应保存到临时文件，计算 SHA-256 后原子改名；
4. 解析 `ChartPriceList`，验证日期和价格；
5. 按 `series_id + quote_date` 去重并按日期排序；
6. 写入本次运行的规范化 CSV；
7. 计算每条序列的质量指标并写入 JSON 报告；
8. 等待至少 3 秒后处理下一条序列。

原始文件路径：

```text
data/raw/YYYY-MM-DD/<run_id>/<series_id>.json
```

规范化文件路径：

```text
data/processed/<run_id>/prices.csv
```

质量报告路径：

```text
data/reports/<run_id>/quality.json
```

CSV 每行字段如下：

| 字段 | 含义 |
| --- | --- |
| `source` | 固定为 `zyctd` |
| `series_id` | 本地稳定序列标识 |
| `herb` | 标准品种名 |
| `market` | 市场名称 |
| `origin` | 产地 |
| `specification` | 规格 |
| `quote_date` | 来源价格日期，`YYYY-MM-DD` |
| `price` | 十进制定点价格文本 |
| `unit` | 首版为空 |
| `unit_status` | 固定为 `unknown` |
| `fetched_at` | UTC 采集时间 |
| `raw_path` | 相对项目根目录的原始文件路径 |
| `raw_sha256` | 原始文件 SHA-256 |

首版每次运行生成独立目录，不覆盖过去运行。CSV 只包含本次成功解析的序列；某一序列失败不会删除或覆盖其他序列的结果。

## 6. 数据质量规则

采集器执行以下检查：

- `TodayPriceInfo` 的品种、市场和规格与配置不一致时，标记该序列失败并保留原始响应；
- 同一响应中日期重复且价格一致时只保留一条，并报告重复数；
- 同一日期出现不同价格时标记冲突，不自动选择其中一个；
- 日期缺失按首末日期之间的自然日计算，报告缺失天数和连续缺口区间；
- 价格为空、非数字或小于等于零时隔离，不写入规范 CSV；
- 日期超出请求年份范围时隔离；
- 连续日期价格相同视为来源返回的观测，不删除，但单独报告不同价格数和价格变化次数；
- 不对缺失日期插值，不把最近价格向后补齐，不推断计量单位。

质量报告至少包含：请求序列数、成功数、失败数，以及每条序列的记录数、首末日期、缺失天数、最大缺口、重复数、冲突数、隔离数、不同价格数和价格变化次数。

## 7. 命令行接口

默认运行全部配置：

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --start-year 2020 --end-year 2026
```

运行单条序列：

```powershell
python -m herb_price_pipeline.cli collect --config config/series.json --series-id zyctd-dangshen-hehuachi-gansu-xiaotiao --start-year 2020 --end-year 2026
```

命令结束时打印运行 ID、各序列状态、CSV 路径和质量报告路径。只要有一条序列失败，进程退出码为非零；成功序列的已保存结果仍保留。

## 8. 错误处理与访问约束

- 连接超时、读取超时和 5xx 最多重试 3 次，间隔为 30、120、300 秒；
- 429 优先遵守 `Retry-After`，没有该响应头时终止本次运行；
- 401、403、验证码页或登录页立即停止对应序列，不尝试自动登录；
- JSON 格式错误、字段缺失或业务 `code` 非 0 均记录简洁错误，不把响应误判为空数据；
- 默认同一时刻只发一个请求，相邻序列至少间隔 3 秒；
- 日志不得记录 Cookie、Token、完整响应正文或个人信息。

首版只针对用户已经人工确认可访问的序列，遵守低频读取原则。是否允许长期采集、论文展示或再发布，需要另行核对网站规则和数据使用权限。

## 9. 测试与验收

自动测试使用脱敏的本地响应样本，不在测试套件中访问真实网站。测试覆盖：

- 配置加载与重复 ID 拒绝；
- 成功响应解析；
- 身份字段不匹配；
- 重复日期、冲突价格、非法价格和越界日期；
- 日期缺口与价格变化统计；
- 原始 JSON 原子保存、哈希和 CSV 字段；
- 单序列失败时其他成功结果仍可保存。

实现完成后执行一次真实接口冒烟运行。首版验收条件：三条已确认序列全部完成；原始响应、规范 CSV 和质量报告可相互追溯；已知行数和缺口与人工核查一致；运行过程未使用认证信息；重复运行产生新的运行目录且不覆盖旧结果。

