# Web MVP 公开接口说明

## 1. 通用约定

- 基础路径：`/api/v1`；
- 日期：`YYYY-MM-DD`；日期时间为 ISO 8601；
- 价格字段为四位小数字符串，例如 `"86.0000"`，避免 JSON 浮点误差；
- 百分比字段为两位小数字符串，例如 `"2.40"`，正数不带 `+`；
- 价格类响应按各自模型返回 `currency: "CNY"`、`display_unit: "元"`，或只返回行级 `display_unit: "元"`；用户页面只展示“元”，不返回、不展示也不推断重量单位；
- `null` 表示缺少足够数据，不能当作 `0`；
- 所有标识符示例只用于说明结构，实际值以目标数据库为准。

统一公开错误结构：

```json
{
  "error": {
    "code": "INVALID_DATE_RANGE",
    "message": "开始日期不能晚于结束日期",
    "details": {
      "start_date": "2026-10-02",
      "end_date": "2026-10-01"
    }
  }
}
```

常见状态：无记录返回 `200` 和空数组或空字段；不存在的公开药材/序列返回 `404`；参数或日期范围错误返回 `422`；数据库不可用返回 `503`；未知错误返回不含堆栈、SQL 和服务器路径的 `500`。

## 2. 健康检查

### `GET /api/v1/health`

无需参数。仅证明 FastAPI 请求链可以响应；不代替真实数据完整性验收。

```json
{
  "status": "ok",
  "message": "服务运行正常"
}
```

## 3. 药材目录与筛选项

### `GET /api/v1/herbs`

返回公开展示的药材，并按首页展示顺序排序。生产验收应恰好得到六种药材。

```json
[
  {
    "id": 1,
    "code": "dangshen",
    "name": "党参",
    "primary_series_id": 101
  }
]
```

### `GET /api/v1/herbs/{herb_id}/filters`

路径参数：

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `herb_id` | 整数 | `/herbs` 返回的公开药材标识符 |

响应只包含数据库中真实存在、已启用的组合。前端必须从 `combinations` 选择，不能把各选项做笛卡尔积。

```json
{
  "markets": [
    {"id": 11, "code": "anguo", "name": "安国药市"}
  ],
  "origins": [
    {"id": 21, "code": "gansu", "name": "甘肃"}
  ],
  "specifications": [
    {"id": 31, "name": "中条"}
  ],
  "combinations": [
    {
      "series_id": 101,
      "market_id": 11,
      "market_code": "anguo",
      "market_name": "安国药市",
      "origin_id": 21,
      "origin_code": "gansu",
      "origin_name": "甘肃",
      "specification_id": 31,
      "specification_name": "中条"
    }
  ]
}
```

## 4. 价格摘要、趋势与明细

这三个接口都要求 `series_id` 唯一指向一条公开价格序列。`start_date` 和 `end_date` 均可省略，且开始日期不得晚于结束日期。

### `GET /api/v1/prices/summary`

查询参数：

| 参数 | 必填 | 类型 | 说明 |
| --- | --- | --- | --- |
| `series_id` | 是 | 整数 | 价格序列标识符 |
| `start_date` | 否 | 日期 | 区间起点，含当日 |
| `end_date` | 否 | 日期 | 区间终点，含当日 |

```json
{
  "latest_price": "86.0000",
  "latest_date": "2026-10-15",
  "highest_price": "92.0000",
  "lowest_price": "78.0000",
  "average_price": "84.2500",
  "range_change_percent": "2.38",
  "change_7d_percent": "2.38",
  "change_7d_baseline_date": "2026-10-08",
  "change_30d_percent": "-1.15",
  "change_30d_baseline_date": "2026-09-15",
  "currency": "CNY",
  "display_unit": "元"
}
```

当前区间没有记录时，十个价格、日期和涨跌业务字段均为 `null`，单位元数据仍返回。

### `GET /api/v1/prices/trend`

除公共时间参数外还有：

| 参数 | 必填 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `granularity` | 否 | `day` 或 `month` | `day` | 日度原始值或自然月均值 |

日度响应：

```json
{
  "points": [
    {"date": "2026-10-14", "price": "84.0000", "label": "价格"},
    {"date": "2026-10-15", "price": "86.0000", "label": "价格"}
  ],
  "currency": "CNY",
  "display_unit": "元"
}
```

月度响应把日期固定为该月 1 日，并使用“月均价格”标签：

```json
{
  "points": [
    {"date": "2026-10-01", "price": "85.0000", "label": "月均价格"}
  ],
  "currency": "CNY",
  "display_unit": "元"
}
```

### `GET /api/v1/prices`

查询参数：

| 参数 | 必填 | 类型 | 默认值 | 约束 |
| --- | --- | --- | --- | --- |
| `series_id` | 是 | 整数 | 无 | 公开价格序列 |
| `start_date` | 否 | 日期 | 无 | 含当日 |
| `end_date` | 否 | 日期 | 无 | 含当日 |
| `page` | 否 | 整数 | `1` | 最小 1 |
| `page_size` | 否 | 整数 | `50` | 1 至 200 |

明细按日期倒序，只返回公开字段：

```json
{
  "items": [
    {
      "date": "2026-10-15",
      "herb": "党参",
      "market": "安国药市",
      "origin": "甘肃",
      "specification": "中条",
      "price": "86.0000",
      "display_unit": "元"
    }
  ],
  "page": 1,
  "page_size": 50,
  "has_previous": false,
  "has_next": true
}
```

响应不包含内部主键、来源参数、原始文件路径、哈希、采集批次、来源单位或质量字段。

## 5. 市场比较

### `GET /api/v1/prices/market-comparison`

| 参数 | 必填 | 类型 | 说明 |
| --- | --- | --- | --- |
| `herb_id` | 是 | 整数 | 药材标识符 |
| `origin_id` | 是 | 整数 | 产地标识符 |
| `specification_id` | 是 | 整数 | 规格标识符 |
| `start_date` | 否 | 日期 | 可比日期范围起点，含当日 |
| `end_date` | 否 | 日期 | 可比日期范围终点，含当日 |

接口只比较相同药材、相同产地和相同规格。它在范围内选择最近一个至少有两个不同候选市场同时报价的日期，只返回该日期实际有报价的市场，不拿不同日期的“各自最新价”拼接比较。

```json
{
  "comparison_date": "2026-10-15",
  "markets": [
    {
      "market_id": 11,
      "market_code": "anguo",
      "market_name": "安国药市",
      "series_id": 101,
      "price": "86.0000"
    },
    {
      "market_id": 12,
      "market_code": "bozhou",
      "market_name": "亳州药市",
      "series_id": 102,
      "price": "83.0000"
    }
  ],
  "highest_price": "86.0000",
  "lowest_price": "83.0000",
  "spread": "3.0000",
  "reason": null,
  "currency": "CNY",
  "display_unit": "元"
}
```

不足两个市场或范围内没有共同报价日时返回 `200`：

```json
{
  "comparison_date": null,
  "markets": [],
  "highest_price": null,
  "lowest_price": null,
  "spread": null,
  "reason": "暂无同规格跨市场数据",
  "currency": "CNY",
  "display_unit": "元"
}
```

## 6. 涨跌排行

### `GET /api/v1/rankings`

| 参数 | 必填 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `period` | 否 | `7d` 或 `30d` | `30d` | 代表序列涨跌周期 |

```json
{
  "period": "30d",
  "items": [
    {
      "herb_id": 1,
      "herb_code": "dangshen",
      "herb_name": "党参",
      "series_id": 101,
      "latest_price": "86.0000",
      "latest_date": "2026-10-15",
      "baseline_date": "2026-09-15",
      "change_percent": "2.38",
      "currency": "CNY",
      "display_unit": "元"
    }
  ],
  "missing_count": 0,
  "currency": "CNY",
  "display_unit": "元"
}
```

排行只使用 `herb_display_config` 中每种公开药材的代表序列。缺少当前值或基准值的药材不进入 `items`，数量计入 `missing_count`。

## 7. 首页聚合

### `GET /api/v1/dashboard`

| 参数 | 必填 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `herb_id` | 是 | 整数 | 无 | 当前公开药材 |
| `trend_range` | 否 | `1m`、`3m`、`1y`、`all` | `1y` | 只控制首页趋势图 |

响应把目录项、价格摘要、日度趋势、同规格市场比较、30 日排行、六药速览、预测状态和行情截止日期合并，减少首页请求次数。下面是字段齐全的精简结构示例：

```json
{
  "herb": {"id": 1, "code": "dangshen", "name": "党参", "primary_series_id": 101},
  "summary": {
    "latest_price": "86.0000",
    "latest_date": "2026-10-15",
    "highest_price": "92.0000",
    "lowest_price": "78.0000",
    "average_price": "84.2500",
    "range_change_percent": "2.38",
    "change_7d_percent": "2.38",
    "change_7d_baseline_date": "2026-10-08",
    "change_30d_percent": "-1.15",
    "change_30d_baseline_date": "2026-09-15",
    "currency": "CNY",
    "display_unit": "元"
  },
  "trend": {
    "range": "1y",
    "points": [{"date": "2026-10-15", "price": "86.0000", "label": "价格"}],
    "currency": "CNY",
    "display_unit": "元"
  },
  "market_comparison": {
    "comparison_date": null,
    "markets": [],
    "highest_price": null,
    "lowest_price": null,
    "spread": null,
    "reason": "暂无同规格跨市场数据",
    "currency": "CNY",
    "display_unit": "元"
  },
  "ranking": {
    "period": "30d",
    "items": [
      {
        "herb_id": 1,
        "herb_code": "dangshen",
        "herb_name": "党参",
        "series_id": 101,
        "latest_price": "86.0000",
        "latest_date": "2026-10-15",
        "baseline_date": "2026-09-15",
        "change_percent": "2.38",
        "currency": "CNY",
        "display_unit": "元"
      }
    ],
    "missing_count": 0,
    "currency": "CNY",
    "display_unit": "元"
  },
  "herb_overview": [
    {
      "herb_id": 1,
      "herb_code": "dangshen",
      "herb_name": "党参",
      "series_id": 101,
      "latest_price": "86.0000",
      "latest_date": "2026-10-15",
      "change_30d_percent": "-1.15",
      "change_30d_baseline_date": "2026-09-15",
      "currency": "CNY",
      "display_unit": "元"
    }
  ],
  "prediction": {
    "enabled": false,
    "status": "preparing",
    "message": "预测模型正在准备中",
    "points": []
  },
  "data_as_of": "2026-10-15"
}
```

`trend_range` 不改变固定 7 日、30 日指标；页面只应在趋势图区域提供这组时间选择。

## 8. CSV 导出

### `GET /api/v1/exports/prices.csv`

查询参数与 `/prices/summary` 相同：必填 `series_id`，可选 `start_date`、`end_date`。响应使用 `text/csv; charset=utf-8` 和下载型 `Content-Disposition`，文件名包含药材名称和导出日期。

CSV 以 UTF-8 BOM 开头，列顺序固定为：

```text
日期,药材,市场,产地,规格,价格,价格单位
```

示例：

```csv
日期,药材,市场,产地,规格,价格,价格单位
2026-10-15,党参,安国药市,甘肃,中条,86.0000,元
```

导出使用与明细相同的日期范围并按日期倒序。以 `=`、`+`、`-`、`@` 开头的文本单元格会加单引号，防止表格软件公式注入。CSV 不包含 `series_id`、来源参数、原始路径、哈希、批次或质量状态。

## 9. 预测状态与结果

### `GET /api/v1/predictions/status`

没有任何“已发布且至少含一条预测”的运行时：

```json
{
  "enabled": false,
  "status": "preparing",
  "message": "预测模型正在准备中"
}
```

存在可用发布运行时：

```json
{
  "enabled": true,
  "status": "ready",
  "model_name": "<model-name>",
  "model_version": "<model-version>",
  "trained_at": "2026-10-18T08:00:00",
  "generated_at": "2026-10-18T09:00:00"
}
```

`trained_at` 可以为 `null`。该接口反映全局最新可用发布运行，不保证每条价格序列都有结果。

### `GET /api/v1/predictions/{series_id}`

路径参数 `series_id` 必须为正整数，并指向公开价格序列。没有已发布结果，或最新发布运行没有该序列结果时：

```json
{
  "enabled": false,
  "status": "preparing",
  "message": "预测模型正在准备中",
  "points": []
}
```

有结果时：

```json
{
  "enabled": true,
  "status": "ready",
  "model_name": "<model-name>",
  "model_version": "<model-version>",
  "trained_at": "2026-10-18T08:00:00",
  "generated_at": "2026-10-18T09:00:00",
  "points": [
    {
      "target_date": "2026-10-19",
      "predicted_price": "86.5000",
      "lower_price": "82.0000",
      "upper_price": "91.0000"
    }
  ],
  "currency": "CNY",
  "display_unit": "元"
}
```

前端只能按返回状态展示数据，不得在 `preparing` 时绘制演示预测曲线或伪造可信区间。

## 10. 统计口径

### 近期涨跌

```text
(最新价格 - 基准价格) / 基准价格 × 100%
```

7 日或 30 日基准取“最新报价日期减去对应天数”当日或之前最近的有效观测。若基准不存在或基准为 0，涨跌幅返回 `null`。基准查询可以落在当前展示区间之前，因此 `change_7d_baseline_date`、`change_30d_baseline_date` 必须随响应一起解释实际使用日期。

### 区间统计

- `highest_price`、`lowest_price`、`average_price`：当前唯一序列、当前时间范围内的有效观测；
- `range_change_percent`：区间第一条到最后一条有效观测的涨跌；少于两条时为 `null`；
- 最新价：区间内按日期排序后的最后一条有效观测。

### 月均价格

按自然月对该月有效日度观测做算术平均，结果日期使用当月 1 日，标签为“月均价格”。没有观测的月份不插值，也不会生成虚假点；响应只包含实际有观测的月份。

### 共同可比日期

市场比较先严格固定药材、产地和规格，再选择范围内最近一个至少有两个不同候选市场同时报价的日期。只有该日期的报价进入最高、最低和价差计算；不存在可比日期时返回空结果和原因。
