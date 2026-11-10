# Monthly Model Comparison Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox syntax for tracking.

**Goal:** 为冻结8味月度试验补ARIMA和XGBoost，输出统一样本、统一步长且可审计的比较结果。

**Architecture:** 独立核心模块负责样本、滚动拟合和通用指标，脚本负责冻结输入校验、验证选参、测试执行、结果和复现。保持原月度基线文件及输出不变。

**Tech Stack:** Python、pandas、NumPy、statsmodels ARIMA、XGBoost、pytest。

## Task 1: 核心协议与模型

- [x] 新建 `tests/test_monthly_models.py`，先验证12月窗口缺月排除、目标<=起点的训练标签边界、通用方向/变价指标、共同键一致性，运行 `.venv/Scripts/python.exe -m pytest tests/test_monthly_models.py` 确认缺少实现的失败。
- [x] 新建 `src/herb_price_pipeline/training/monthly_models.py`：`prepare_samples(monthly, pairs, selected)` 输出完整候选和12个lag；`predict_one(monthly, samples, row, model, params)` 返回prediction及训练/警告诊断；`evaluate_predictions(predictions)` 输出汇总与逐序列指标。每个样本保留series_id、split、origin_month、target_month、horizon_months和origin_price。
- [x] 以人工小数据验证非平价预测的方向分母、恒定目标R²、缺月日历偏移和对未来价格扰动不敏感；再对真实模型做小型烟测。

## Task 2: 批次与复现

- [x] 新建 `tests/test_monthly_comparison_runner.py`，先覆盖输入哈希拒绝、候选覆盖不完整不得参选、拒绝覆盖已有输出。
- [x] 新建 `scripts/run_monthly_comparison.py`，读取既有冻结CSV并验证manifest；逐候选生成验证预测，以每步长等权MAPE选参，再生成测试预测。写入共同样本、参数、预测、比较表、诊断和中文报告。
- [x] 在 `pyproject.toml` 增加独立monthly-training可选依赖，批次保存精确依赖版本和核心源码，提供 `--verify-manifest` 复现检查。

## Task 3: 验收

- [x] 运行新旧月度及training相关测试，审查需求符合性后审查代码质量，修复实质问题。
- [x] 运行 `.venv/Scripts/python.exe -X utf8 scripts/run_monthly_comparison.py --output data/monthly_comparison/20261110-final`。
- [x] 独立复算逐样本键、步长、训练标签上界、指标和原基线一致性，复跑到新目录并比较确定性CSV哈希。
- [x] 更新计划完成状态与报告，交付表格和复现命令，不对实际模型胜负预作承诺。

## 完成记录

2026-11-10完成。69项相关测试通过；正式与独立源码重跑批次的9份CSV逐字节一致。独立审查确认88个产物哈希、72个源码哈希、4个输入哈希及864条预测共同键正确，1376条拟合诊断无失败。逐项指标复算在1e-8舍入容差内。结果和本机依赖调用方式见 `docs/data/2026-11-10-monthly-model-comparison.md`。

