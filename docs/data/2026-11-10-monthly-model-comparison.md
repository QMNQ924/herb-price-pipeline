# 8味月度 ARIMA / XGBoost 开发与验收

已为 `data/monthly_baseline/20261109-final` 的8味月度试验接入ARIMA与XGBoost，冻结结果为 `data/monthly_comparison/20261110-final`。最近值、ARIMA、XGBoost使用完全相同的验证/测试键、目标月、实际值和起点价。

## 本轮结果

2025验证集按逐序列等权MAPE选参，选定两种步长均使用ARIMA(1,1,0)和XGBoost(max_depth=3, n_estimators=100)。未用2026测试集选参。

| 步长 | 模型 | 测试样本 | MAE | RMSE | 等权MAPE% | 相对最近值MAE改善% |
|---|---|---|---|---|---|---|
| 1月 | 最近值 | 72 | 1.1884 | 2.6413 | 3.4735 | 0 |
| 1月 | ARIMA | 72 | 1.1038 | 2.4342 | 3.1130 | 7.1196 |
| 1月 | XGBoost | 72 | 2.7783 | 4.5887 | 8.3279 | -133.7745 |
| 3月 | 最近值 | 56 | 3.4122 | 6.0359 | 11.0850 | 0 |
| 3月 | ARIMA | 56 | 3.2508 | 6.0070 | 10.0735 | 4.7315 |
| 3月 | XGBoost | 56 | 5.8488 | 8.0025 | 22.2316 | -71.4090 |

ARIMA在1月步长有7/8条序列MAE低于最近值，3月步长有5/8条。XGBoost分别为0/8和1/8。这是固定候选网格下的小规模月度实验，不能据此推断全部药材或所有ARIMA/XGBoost方案的效果，也没有进行显著性检验。

## 统一协议

- 训练初始期2020—2024，验证2025，测试2026年1—10月；精确预测起点后第1/第3个日历月的单月均价。
- 每个样本要求起点和目标完整且同分区，并有含起点的12个连续完整月。2023-01残缺月保留，所有经过它的监督输入窗口排除。
- ARIMA按序列使用截至起点的扩展月历，残缺观测置NaN。XGBoost按序列和步长使用12个月滞后，直接预测目标价格。
- 所有模型逐月重新拟合；监督训练标签必须满足target_month <= 当前origin_month。因此测试期已经发生的月份可进入后续拟合。这是滚动回测，不是2025年底一次预测整个2026年。
- 候选验证覆盖必须完整，预测失败不会替换为最近值；最终测试失败则批次终止。此次14个模型/步长候选组合全部覆盖完整，1376次模型调用无失败。
- 变价样本固定由actual-origin_price定义，方向采用1e-8容差三分类；R²仅逐序列报告。
- 原重量单位及历史发布时间未核实，输入为带修订的当前快照，结论属于回顾性日历回测。

## 代码与产物

- `src/herb_price_pipeline/training/monthly_models.py`：样本协议、模型、统一计分。
- `scripts/run_monthly_comparison.py`：冻结输入校验、验证选参、测试、报告和复现。
- `tests/test_monthly_models.py`、`tests/test_monthly_comparison_runner.py`：输入、标签时间界限、未来扰动、共同样本、失败与复现保护。
- `pyproject.toml` 新增 `monthly-training` 可选依赖。
- 结果目录的 `comparison.csv`、`comparison_by_series.csv`、`predictions.csv`、`common_samples.csv` 分别为总体、逐序列、逐样本预测及后续模型共同样本合同。
- `report.md` 详细解释方法；候选分数、已选参数、拟合诊断、完整源码及输入副本、精确版本和哈希均已保存。

## 验证与复现

本次69项相关测试通过（旧周度代码的NumPy弃用警告在最终测试显示中被过滤；较早完整日志确认其为DeprecationWarning）。其中包括1月和3月步长真实模型的未来数据扰动测试。ARIMA运行日志的608条警告均为NumPy 2.5数组shape弃用提示，无拟合不收敛或预测失败。

使用正式批次 `code/` 的完整包源码和 `inputs/` 独立重跑至 `data/monthly_comparison/20261110-reproduction`。9份CSV（样本、排除、候选、诊断、预测、汇总及逐序列指标）与正式批次逐字节一致。

独立审查另核验88个产物、72个源码、4个输入哈希全部一致；864条最终预测与1376条拟合诊断的样本身份、日历步长、训练计数及标签上界均通过。1120条候选预测均属于2025验证期。独立复算1786个指标值的最大绝对差为8.70e-9；共同样本最近值与原冻结批次指标最大差4.70e-9，均在CSV舍入容差1e-8以内。

通用安装与运行（独立环境）：

```powershell
python -m pip install -e ".[monthly-training]"
python -X utf8 scripts/run_monthly_comparison.py --output data/monthly_comparison/new-run
```

精确复现时先安装正式批次 `requirements-monthly.lock`，使用manifest指定的Python版本，再 `python -m pip install -e . --no-deps`，执行正式报告中的 `--verify-manifest` 命令。源码、依赖版本或冻结输入不一致将拒绝复现；运行期间源码变化也会拒绝标记完成。

本机 `.venv` 为指向 `D:\CodexVenvs\herb-price-external-features-test` 的junction，新增包放在工作区独立目录，实际运行方式如下：

```powershell
$env:PYTHONPATH='D:\毕设\herb-price-pipeline\.venv\Lib\site-packages;D:\毕设\_check\monthly-models-deps;D:\毕设\herb-price-pipeline\src'
.venv\Scripts\python.exe -X utf8 scripts/run_monthly_comparison.py --baseline-dir data/monthly_comparison/20261110-final/inputs --verify-manifest data/monthly_comparison/20261110-final/manifest.json --output data/monthly_comparison/new-verified-run
```

后续两类LSTM应使用 `common_samples.csv` 的相同起点/目标与滚动标签边界，通过同一计分入口评估；外生特征仍需保留known_from可用性约束。修改输入窗口或共同样本时，三个现有模型也应同步重新计分。

本次成果保留在当前 `codex/training-baselines` 工作区，未提交、合并或部署；没有把工作区其他既有改动打包。
