# 17 种药材重训记录（2026-10-28）

按上一轮方案重新运行最近值、4/8/13 周均值和三个 HistGradientBoosting 特征组。目标为下一周价格，seed=42，参数与时间切分保持一致；2026 年测试集未评估。

- 输入：192,705 条日价格，17 种药材，81 条序列。新增 11 个采集批次来自 `.worktrees/three-herb-expansion` 的三份正式运行登记。
- 特征批次：`data/features/20261028T155450481147Z`，27,608 行。
- 训练批次：`data/models/20261028T155931566751Z`。
- 有效训练标签：19,971；有效验证标签：3,991；测试使用：0。
- 新增批次 CSV、质量报告与 43 个原始响应核验后按原字节复制；采集工作目录未修改，已有批次未覆盖。
- 新增品种尚无经核验的产区天气映射，生成独立的 unresolved 映射输入，保存于 `data/models/inputs-20261028-17herbs/production_areas.json`。本轮未新增采集外生变量。
- 全部周特征中，核心天气完整行占 32.15%；缺失值如实保留，不填充为零。

| 模型 | 验证 MAE（元） | 价格变动样本 MAE（元） |
|---|---:|---:|
| 最近值 | 1.081809 | 7.655142 |
| 4周均值 | 2.487931 | 9.171498 |
| 8周均值 | 4.103484 | 10.978945 |
| 13周均值 | 5.788046 | 12.845162 |
| 仅价格树 | 1.959165 | 8.118404 |
| 价格＋天气树 | 2.004240 | 7.969317 |
| 全部特征树 | 1.944099 | 7.938470 |

价格变动验证样本为 564 条。在原六种药材相同的 1,798 条验证样本上，全部特征树 MAE 由 2.151742 降至 1.815926，改善约 15.6%；最近值仍为 1.092325。扩充后的总体指标受药材组成、价格尺度影响，不能直接拿两个总体 MAE 的差异当作模型提升。

运行中通过输入及原始证据校验、6 个训练产物哈希、源码哈希和三个模型重载预测对照；完成后再次核验特征批次共 111 个输入/证据/输出哈希。

详细结果与来源选择见训练目录中的 `expanded_validation_review.md`、`expansion_audit.json`、`metrics.json`、`predictions.csv`、`manifest.json`。三个模型文件为 `hgb_price.pkl`、`hgb_price_weather.pkl` 和 `hgb_all.pkl`。

复跑本次固定批次（PowerShell，使用本机现有 Anaconda）：

```powershell
cd D:\毕设\herb-price-pipeline
$env:PYTHONPATH = (Resolve-Path .\src).Path
$env:LOKY_MAX_CPU_COUNT = '1'
$env:OMP_NUM_THREADS = '1'
& D:\anaconda\python.exe -m herb_price_pipeline.cli train --features data/features/20261028T155450481147Z/weekly_features.csv --target target_price_1w --model all
```

需要从已核验采集登记重新构建特征并训练时，可运行 `scripts/retrain_17_herbs_20261028.py`；它会生成新的独立批次，保留已有结果。
