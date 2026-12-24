# Monthly LSTM Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox syntax for tracking.

**Goal:** 补齐8味月度单变量、多品种LSTM及关联特征消融，并完成实际训练和独立核验。

**Architecture:** 新建独立核心模块处理关联筛选、时间窗口和训练，脚本复用月度三模型脚本的冻结输入与统一计分工具，输出新批次。

**Tech Stack:** Python、pandas、NumPy、PyTorch CPU、pytest。

## Task 1 核心训练与测试

- [x] 新建 `src/herb_price_pipeline/training/monthly_lstm.py` 和 `tests/test_monthly_lstm.py`。
- [x] 先验证关联筛选只读2024年底以前数据、缺月不跨接、滚动标签上界、训练标准化、关联窗口缺失失败和消融保持3通道。
- [x] 提供 `select_peers(monthly, selected)`、`prepare_lstm_data(monthly, samples, row, peer_ids)`、`fit_predict(data, variant, params)` 接口，返回预测、诊断、可重载权重与预处理参数。
- [x] 在小型真实网络上验证未来价格扰动不改变既有预测，重载预测一致以及同种子确定性。

## Task 2 批次运行与统一结果

- [x] 新建 `scripts/run_monthly_lstm.py`、`tests/test_monthly_lstm_runner.py`。
- [x] 校验三模型manifest和共同键，固定候选后运行2025验证，冻结每步长参数，再做2026测试及相同参数消融。
- [x] 所有新模型必须覆盖完整288个验证/测试键。合并旧模型时核对身份、实际值与起点价，再调用 `evaluate_predictions`。
- [x] 保存权重、缩放、拟合时间边界、关联审计、参数、逐预测、分药材与总体表、消融表及报告。
- [x] 增加独立可选依赖组。输出拒绝覆盖，运行失败保留failed状态，完成前验证输入与代码未变化。

## Task 3 训练与审查

- [x] 运行新旧月度相关测试，使用新的临时目录且禁用pytest缓存以适配工作区权限。
- [x] 运行正式完整批次，核验每个模型共同样本和训练标签上界，独立复算指标及消融差值。验收批次为 `20261110-verified`；独立证据状态 `pass`、问题数0，3,096个指标最大复算差 `1.0800249583553523e-12`。
- [x] 从冻结源码和输入重跑完整批次，核对确定性CSV与预测。`20261110-verified-reproduction` 已完整；9份CSV、4份辅助文件、1,184个权重逐字节一致，1,728条最终预测最大差0。
- [x] 完成规范符合性和代码质量审查，处理阻塞问题，更新验收说明与本计划。

本机依赖路径为 `.venv/Lib/site-packages`、`.codex-tmp/lstm-runtime-local`、`D:/毕设/_check/monthly-models-deps`、`D:/毕设/_check/monthly-lstm-deps`。精确复现必须将冻结批次的 `code/src` 加入 `PYTHONPATH`，并调用冻结 `code/scripts/run_monthly_lstm.py`，完整命令见 `docs/data/2026-11-11-monthly-lstm.md`。当前工作区 `api/app.py` 已新增异常监测路由，与冻结源码有已知差异，不能用当前工作区源码冒充冻结复跑。

2026-11-11产物收尾核验：两批各1,361个产物、74个归档源码、89个归档输入哈希全部匹配，证据为 `data/monthly_lstm/20261110-verified-reproduction-verification.json`。`report.md` 仅批次路径不同，路径归一后相同。旧 `20261110-final` 及其 `failed` 独立审计保留；当前验收使用修复为17位有效数字CSV的 `20261110-verified`。产物审查与测试分开执行；主验收完成66项月度测试，规范及代码质量审查通过，完整说明见验收文档。
