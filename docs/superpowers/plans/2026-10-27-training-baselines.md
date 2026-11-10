# 周价格基线训练实施计划

**Goal:** 实现已选 A 方案，提供可执行 CLI 和可复核的验证集结果。

**Architecture:** dataset 验证输入；models 负责最近值、均值和训练集拟合的树模型；metrics 负责同样本评估；runner 编排并原子保存产物；cli 延迟导入可选依赖。

**Tech Stack:** Python、pandas、numpy、可选 scikit-learn、pytest。

## 执行顺序

- [x] 先编写 `tests/test_training.py`：真实特征生成器构造小数据；手算指标、基线、数据契约、时间隔离、产物和 CLI。
- [x] 运行 `.venv\Scripts\python -m pytest tests/test_training.py -v` 确认尚未实现的入口失败。
- [x] 增加 `training/dataset.py`、`models.py`、`metrics.py`、`runner.py` 和 `__init__.py`，逐项通过测试。
- [x] 增加 `cli.py` 的 train 子命令、可选 training 依赖和 README 操作说明。
- [x] 验证树模型训练/保存/重载；依赖安装审批不可用，使用本机已预装 scikit-learn 的 Anaconda 完成树模型测试和实跑。
- [x] 全量 pytest、git diff --check、真实验证集运行，核对模型结果文件与 manifest 哈希。
- [x] 记录实际验证结果和剩余限制，不将历史测试数或未运行树模型写作通过。

## 命令契约

`herb-price train --features <weekly_features.csv> --target target_price_1w --model baseline|hist-gradient-boosting|all --feature-set price|price_weather|all --output-root data/models [--evaluate-test]`

默认 model=all、feature-set=all、target=target_price_1w；all 模式强制执行三组特征消融。baseline 不导入 scikit-learn。输入验证和依赖检查先于产物目录创建。

## 2026-10-27 验证记录

- 代码分支：`codex/training-baselines`。未合并、未发布预测。
- `.venv` 全量测试：742 项，740 passed、2 skipped、0 failed。跳过的 2 项为缺少 training extra 的树模型测试；现有依赖版本产生弃用警告。
- Anaconda 训练专项：28 passed、0 skipped、0 failed，包含上述两项树模型测试。scikit-learn=1.9.1、pandas=2.3.3、numpy=2.3.5、Python=3.13.9。
- pytest 临时目录明确放入 `.codex-tmp/`。修正 `tests/test_runner.py` 两项旧用例的固定 D 盘假设，使其始终以临时目录的另一个盘符测试跨盘拒绝；采集生产代码未改。
- 正式训练批次：`20261027T051651787085Z`；输入批次：`20261026T162849776462Z`。训练标签 8,791 条，验证标签 1,798 条；测试使用 0 条。
- 七组验证 MAE：naive=1.092325；ma_4w=2.545027；ma_8w=4.347228；ma_13w=6.301689；hgb_price=2.174407；hgb_price_weather=2.222566；hgb_all=2.151742。
- 变动样本 266 条。naive 变动 MAE=7.383459；hgb_all=7.621382。首版树模型未超过最近值基线。
- all 组训练期 12 个数值候选列全空，被排除；其中有补贴金额、供需量等，不能把本轮结果解释为完整检验这些变量的价值。
- 复核 6 个产物哈希、2 个输入哈希和当前源码哈希；3 个模型重载后的预测与保存结果一致。两次实跑的 predictions.csv 字节一致。未评估测试集。
- 安装操作因自动审批服务额度限制未执行。使用现有 Anaconda 完成验证，没有修改该环境或绕过安装审批。
