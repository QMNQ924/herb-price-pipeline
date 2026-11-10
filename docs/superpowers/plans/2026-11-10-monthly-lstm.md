# Monthly LSTM Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox syntax for tracking.

**Goal:** 补齐8味月度单变量、多品种LSTM及关联特征消融，并完成实际训练和独立核验。

**Architecture:** 新建独立核心模块处理关联筛选、时间窗口和训练，脚本复用月度三模型脚本的冻结输入与统一计分工具，输出新批次。

**Tech Stack:** Python、pandas、NumPy、PyTorch CPU、pytest。

## Task 1 核心训练与测试

- [ ] 新建 `src/herb_price_pipeline/training/monthly_lstm.py` 和 `tests/test_monthly_lstm.py`。
- [ ] 先验证关联筛选只读2024年底以前数据、缺月不跨接、滚动标签上界、训练标准化、关联窗口缺失失败和消融保持3通道。
- [ ] 提供 `select_peers(monthly, selected)`、`prepare_lstm_data(monthly, samples, row, peer_ids)`、`fit_predict(data, variant, params)` 接口，返回预测、诊断、可重载权重与预处理参数。
- [ ] 在小型真实网络上验证未来价格扰动不改变既有预测，重载预测一致以及同种子确定性。

## Task 2 批次运行与统一结果

- [ ] 新建 `scripts/run_monthly_lstm.py`、`tests/test_monthly_lstm_runner.py`。
- [ ] 校验三模型manifest和共同键，固定候选后运行2025验证，冻结每步长参数，再做2026测试及相同参数消融。
- [ ] 所有新模型必须覆盖完整288个验证/测试键。合并旧模型时核对身份、实际值与起点价，再调用 `evaluate_predictions`。
- [ ] 保存权重、缩放、拟合时间边界、关联审计、参数、逐预测、分药材与总体表、消融表及报告。
- [ ] 增加独立可选依赖组。输出拒绝覆盖，运行失败保留failed状态，完成前验证输入与代码未变化。

## Task 3 训练与审查

- [ ] 运行新旧月度相关测试，使用新的临时目录且禁用pytest缓存以适配工作区权限。
- [ ] 运行正式完整批次，核验每个模型共同样本和训练标签上界，独立复算指标及消融差值。
- [ ] 从冻结源码和输入重跑完整批次，核对确定性CSV与预测。
- [ ] 完成规范符合性和代码质量审查，处理阻塞问题，更新验收说明与本计划。

本机命令前缀为 `PYTHONPATH` 包含 `.venv/Lib/site-packages`、`.codex-tmp/lstm-runtime-local`、`D:/毕设/_check/monthly-models-deps`、`src`。运行入口为 `.venv/Scripts/python.exe -X utf8 scripts/run_monthly_lstm.py --output data/monthly_lstm/<新批次>`。
