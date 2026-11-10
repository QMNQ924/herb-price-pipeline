# 网站预测模型接入

本地网站通过 `GET /api/v1/predictions/{series_id}` 展示已保存 LSTM 权重的实际推理结果。首页的 `prediction` 使用同一提供器。网页查询不执行训练，也不加载 PyTorch。

## 当前模型与覆盖

- 权重批次 `data/models/20261104T080245193771Z`，模型 `lstm_price_weather`，价格加天气的 16 通道 LSTM。
- 特征批次 `data/features/20261104T073631888000Z`，连续 12 周输入，预测下一周一个价格点。
- 发布文件 `data/forecasts/20261106-lstm-price-weather.json`，实际生成时间记录在 `generated_at`。
- 136 条序列全部成功导出。98 条特征截至 2026-11-01，目标 2026-11-08；38 条特征截至 2026-10-18，目标 2026-10-25，属于基于旧数据的过期推算。
- 当前网站数据库公开 30 种药材，主序列均能严格匹配。24 种目标为 11 月 8 日，党参、黄芪、当归、甘草、白术、茯苓的主序列已过期。

`data_as_of` 是特征周截止日，不是成交或采集时间。发布文件与历史回测 `predictions.csv` 分开；未提供校准区间的模型返回 `lower_price=null`、`upper_price=null`，不绘制区间带。价格展示为“元”，未推断重量单位。

验证集是 2025 年全部同口径窗口，共 6,645 个样本。LSTM MAE 为 1.685502 元，最近值基线为 1.638450 元；网页保留比较，明确模型整体误差高于基线。这不是某一药材的精度保证。

## 导出与更新

从项目根目录执行。当前本机已有独立 PyTorch 运行库；网站 API 的 Python 环境不需要安装它。

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = 'D:\毕设\herb-price-pipeline\.codex-tmp\lstm-runtime-local;D:\毕设\herb-price-pipeline\src'
& .venv/Scripts/python.exe scripts/export_weekly_forecast.py `
  --model-dir data/models/20261104T080245193771Z `
  --output data/forecasts/20261106-lstm-price-weather.json
```

上述文件已存在，重跑会拒绝覆盖。新发布使用新的输出文件名。用 `--features <新特征批次/weekly_features.csv>` 指定后续经过治理的新周特征，仍复用固定权重与训练标准化参数。新增序列或身份变化会被拒绝，需要先建立匹配的训练版本。导出器核验原训练特征、模型权重、验证指标与价格输入证据的 SHA-256，并排除不足 12 周或时间不连续的最新窗口。

API 启动环境显式设置发布文件的绝对路径。

```powershell
$env:HERB_PREDICTION_BUNDLE = 'D:\毕设\herb-price-pipeline\data\forecasts\20261106-lstm-price-weather.json'
```

未设置时保留原有数据库 `published` 预测行为。配置文件损坏或不可读时，预测接口返回 `503 / PREDICTION_UNAVAILABLE`；首页返回正常历史行情与 `prediction: null`。只有稳定序列代码、来源、药材、市场、产地、规格及单位状态全部匹配公开数据库序列时才返回预测。

当前本地预览启动器 `.superpowers/ui-preview-20261104/serve-api.py` 已配置这份文件。部署其他环境时需单独提供发布文件和环境变量，本次未更改服务器。

## 检查命令

```powershell
& .venv/Scripts/python.exe -m pytest tests/test_forecast_export.py tests/api --basetemp .codex-tmp/prediction-check-new-run
cd web
node ./node_modules/vitest/vitest.mjs run
node ./node_modules/@playwright/test/cli.js test
node 'C:/Program Files/nodejs/node_modules/npm/bin/npm-cli.js' run build
```

运行测试的终端不要继承用于本地预览的 `HERB_PREDICTION_BUNDLE`；接口测试自行设置隔离配置。`--basetemp` 使用新的目录名，避免复用其他任务的临时目录。

## 本次验证结果

- 后端 API、导出与窗口相关测试 174 项通过；前端 Vitest 123 项通过；Playwright 9 项通过；类型检查与生产构建通过。
- 重载权重，在 136 条序列各取一个已有测试窗口复算，与原模型保存值的最大绝对差为 `4.55e-13`，确认输入变换与网络输出一致。
- 经 5174 网页代理请求全部 30 个公开药材主序列，身份全部匹配，24 个未过期、6 个已过期；每条返回 12 周历史、1 个预测点，区间均为 null。
- 真实浏览器已查看丹参预测页、切换党参过期结果，并验证历史价格链接保持市场/产地/规格。自动化测试覆盖 320、375、768、1440 像素宽度及预测图表、药材切换、错误与空态。
