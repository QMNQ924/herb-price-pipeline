# 多来源历史价格接入 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 正式采集两家新平台并扩展至既有 17 药材，在原目标不变的前提下运行可审计的辅助特征训练对照。

**Architecture:** 新增独立 multisource 包与模块 CLI。发现、HTTP、解析、存储、辅助特征、训练实验分别负责一项边界；原始响应与派生制品分离。保留当前工作区原有未提交训练改动，所有本轮生产代码放入新增包。

**Tech Stack:** Python 3.11+, httpx, pandas, pytest, scikit-learn；重用现有 training.models 与 training.metrics。

## 数据契约

CSV 列固定为 source,series_id,herb,market,origin,specification,frequency,quote_date,price,unit,unit_status,quote_type,availability_status,known_from,fetched_at,raw_path,raw_sha256。known_from 未知为空，availability_status=unknown。series_id 是来源前缀加完整身份 SHA-256 的前 20 位。raw_path 相对于批次目录。

manifest schema=herb-price-multisource/schema_version=1，包含 run_id、series、requests、artifacts 字典（相对路径到 SHA-256）、output_file=prices.csv。storage.load_verified_batch(directory) -> (DataFrame, manifest)，核验路径、哈希、CSV 行引用与身份；读取所有字符串，数值和日期由消费者严格解析。

## Task 1: 独立采集与验证

Files: src/herb_price_pipeline/multisource/{__init__,client,parsers,storage,collector,__main__}.py; tests/test_multisource_collection.py。

- [x] 先写失败测试：调用 parse_yt(payload, identity, start_date, end_date) 检查身份、同日重复/冲突；parse_km 检查时区、frequency；load_verified_batch 检查篡改及路径越界；HTTP 401/403/429 停批。
- [x] 运行 `$env:PYTHONPATH='src'; D:\anaconda\python.exe -m pytest tests/test_multisource_collection.py` 确认因功能缺失失败。
- [x] 实现两个公开站点适配器：药通从品种页内 getHistoryPrice 请求读取身份；康美从 data.jsp 检索 ID，再从 history_price_<id>.html 的 drug_* 变量核验身份。仅使用已在试采证明的公开 endpoint；月接口 double encodeURI，日接口 single encodeURI。
- [x] 先运行三品种 collect，审核 quality.json；无阻断再将 17 品种目录逐项发现并采集。目录来自原特征 manifest 引用的价格批次。保存 source config 与每个 raw hash。
- [x] 所有输出在 data/multisource/<run_id>；不提交大型原始文件，不包含账号或 Cookie。

## Task 2: 时间对齐与辅助特征

Files: src/herb_price_pipeline/multisource/features.py; tests/test_multisource_features.py。

- [x] 失败测试覆盖 strict 对未知 known_from 全排除、显式回溯 next-day 假设、同周未来报价不可见、月频排除、不同品规不相减、不对缺口无限填充。
- [x] 实现 enrich_features(base_frame, quotes, availability_mode='strict') -> (frame, numeric_feature_names, audit)。每源每药材最多一条日序列。生成来源内 1/4 周变化与报价年龄、缺失标记；max quote age=7 days。
- [x] 不写真实 known_from；生成单独时间假设审计。原 frame 的 target/split/identity 不变。
- [x] 使用 pytest 单独验证，确保未来来源记录改变不影响较早特征。

## Task 3: 训练对照与最终审计

Files: src/herb_price_pipeline/multisource/experiment.py; tests/test_multisource_experiment.py; docs/data/2026-10-29-multisource-collection.md。

- [x] 失败测试确保只拟合 train，只评估 validation，输出原与增强模型相同样本；来源、基表、模型、预测有哈希记录。
- [x] 实现 run_experiment(features_path, collection_dir, output_root, availability_mode='strict')，默认不触碰测试；从原 load_dataset 读取并验证基表，使用既有 fit_tree/predict_tree/score 生成 naive、hgb_original、hgb_multisource。
- [x] 在全验证、相关药材覆盖验证和变价样本上输出指标；剔除训练整列为空的新增数值字段。记录回溯可用性假设、未知单位及真实发布时点缺口。
- [x] 先跑 strict 审计，再显式 retrospective_next_day 实验，不据 2026 测试结果调参。
- [x] 完整 pytest 通过，独立 reviewer 做需求符合与代码质量审查；修复后复核必要测试、实跑产物哈希和模型重载预测。
- [x] 核实公开早年数据源，记录尚未覆盖年份；最终中文报告区分采集覆盖、模型结果与上线可用性。

## 执行结果

已完成采集与验证，见 docs/data/2026-10-29-multisource-collection.md。2020—2022 年新增跨平台数据仍未取得，不作为已补齐事项。针对单项 ReadTimeout 增加 merge.py 与回归测试，父批次不覆盖。43 项新增相关测试、全套 789 项通过。当前分支有先前用户训练改动，本轮未混合提交或合并。
