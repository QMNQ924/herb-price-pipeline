# 8味月度 LSTM 与关联特征消融验收

本轮在已有月度三模型试验上补齐了单变量 LSTM、多品种 LSTM 和关联通道消融。验收批次为 `data/monthly_lstm/20261110-verified`，从冻结源码和输入生成的完整复跑批次为 `data/monthly_lstm/20261110-verified-reproduction`。六种模型覆盖同一组288个验证/测试键，最终保存1,728条预测。

两种步长下，三种 LSTM 的测试 MAE 均高于最近值和 ARIMA。多品种模型加入关联价格后，测试 MAE 也高于保持相同结构的零通道消融。当前结果不支持用 LSTM 替换已有 ARIMA，也不支持宣称关联输入已带来测试期误差收益。

## 固定数据与预测协议

输入继承 `data/monthly_comparison/20261110-final`，该批次的来源、序列身份、月度数据、共同样本和旧模型预测均归档在本轮 `inputs/comparison/`。固定序列如下，不能只按药材名合并其他市场、产地或规格。

| 药材 | 市场 | 产地 | 规格 | series_id |
|---|---|---|---|---|
| 川芎 | 安国药市 | 四川 | 炕统个 | `zyctd-chuanxiong-anguo-sichuan-kangtongge` |
| 泽泻 | 安国药市 | 四川 | 统个 | `zyctd-zexie-anguo-sichuan-tongge` |
| 连翘 | 安国药市 | 河南 | 青翘水煮统 | `zyctd-lianqiao-anguo-henan-qingqiaoshuizhutong` |
| 板蓝根 | 安国药市 | 较广 | 统个 | `zyctd-banlangen-anguo-jiaoguang-tongge` |
| 红花 | 亳州药市 | 新疆 | 统 | `zyctd-honghua-bozhou-xinjiang-tong` |
| 酸枣仁 | 亳州药市 | 进口 | 统 | `zyctd-suanzaoren-bozhou-jinkou-tong` |
| 砂仁 | 玉林药市 | 进口 | 壳砂统 | `zyctd-sharen-yulin-jinkou-keshatong` |
| 白术 | 亳州药市 | 安徽 | 统个 | `zyctd-baizhu-bozhou-anhui-tongge` |

来源均为 `zyctd`，`unit_status=unknown`。MAE 沿用原始报价数值，不能标注为“元/公斤”或“元/千克”。总体 MAE 受各药材价格尺度影响，应结合逐药材结果及等权 MAPE 阅读。

- 输入为含预测起点的连续12个完整日历月；起点和目标都须满足日记录完整要求，且处于同一分区。残缺月与缺月保留在月历中，不插补、不压缩，也不跨缺月拼接。2023-01残缺月穿过的监督窗口被排除，2026-11未完整月份不参加计分。
- 目标是起点后精确第1或第3个日历月的单月均价；+3并非未来三个月均价，也不是第三个有记录月份。
- 初始训练期为2020—2024，2025验证，2026年1—10月为回顾性滚动测试。验证 +1/+3 各88/72个共同键，测试各72/56个，共288个。
- 每个药材、步长和预测起点重新拟合，训练标签必须满足 `target_month <= origin_month`。测试期已结束月份可进入后续起点的训练；该协议不是2025年底一次预测整个2026年。
- 最近值、ARIMA、XGBoost预测来自归档三模型批次，重新核对身份、起点价、实际值和共同键后，六种方法使用同一 `evaluate_predictions` 计分。变价样本以 `abs(actual-origin_price)>1e-8` 定义，方向以 `1e-8` 容差分为上涨、持平和下跌。

## LSTM、关联筛选与消融

每个目标药材分别建模。单变量模型有1个价格通道，多品种模型有目标价格和2个关联价格通道。输入为对数价格，监督目标为目标月相对起点价的对数变化，最终通过起点价乘指数输出还原价格。每次拟合只用当次训练样本计算通道均值/标准差及目标标准化参数，预测窗口不参与拟合标准化参数。

关联药材只从其余7条固定序列中选择。筛选期止于2024-12，使用2020—2024相邻完整月的对数变化计算 Pearson 相关；缺月两侧的相邻收益排除。候选至少需要24个共同收益观测，按绝对相关系数降序、`series_id` 升序选2个。全部56对候选已保存，每对本次都有57个有效共同收益观测；2025和2026数据不参与关联筛选。

| 目标药材 | 关联药材1 | 关联药材2 |
|---|---|---|
| 白术 | 酸枣仁 | 板蓝根 |
| 板蓝根 | 连翘 | 砂仁 |
| 川芎 | 泽泻 | 红花 |
| 红花 | 酸枣仁 | 川芎 |
| 连翘 | 板蓝根 | 砂仁 |
| 砂仁 | 泽泻 | 连翘 |
| 酸枣仁 | 泽泻 | 红花 |
| 泽泻 | 川芎 | 酸枣仁 |

模型使用单层8隐藏单元 LSTM、线性输出、全批次 Adam、学习率0.01、CPU单线程和固定随机种子20261110。每次从同种子初始化重新训练，不热启动；相同3通道结构的多品种和消融模型具有相同初始网络参数。候选仅40/80轮，单变量和多品种分别按步长用2025逐序列等权 MAPE 选参，四组均选40轮。消融沿用多品种选定的参数。

`lstm_peer_ablation` 保持3通道网络、相同训练样本、初始化、标准化规则、训练轮数和优化器，把标准化后的两个关联通道置零后重新训练。它没有把网络缩成1通道，因此不能用单变量 LSTM 直接替代这一消融对照。

共完成1,184次拟合：640次为两种 LSTM 的两组候选验证，256次为选定单变量/多品种模型的测试，288次为验证与测试的消融。最终1,728条预测包括六种方法各288条；候选验证的全部640条预测另存。正式诊断中1,184次拟合均为 `ok`，每个权重文件均有对应诊断。每次训练仅有33—54个高度重叠的监督窗口。

## 同样本测试结果

以下数值来自验收批次 `comparison.csv`。+1测试样本数为72，+3为56；数值展示到4位小数，CSV以17位有效数字保存。

| 模型 | +1月 MAE | +3月 MAE | +1月等权 MAPE% | +3月等权 MAPE% |
|---|---:|---:|---:|---:|
| 最近值 `last_value` | 1.1884 | 3.4122 | 3.4735 | 11.0850 |
| ARIMA | 1.1038 | 3.2508 | 3.1130 | 10.0735 |
| XGBoost | 2.7783 | 5.8488 | 8.3279 | 22.2316 |
| 单变量 `lstm_univariate` | 1.3892 | 4.4943 | 4.4986 | 15.7181 |
| 多品种 `lstm_multivariate` | 1.7005 | 5.3931 | 4.9571 | 20.0827 |
| 零关联通道 `lstm_peer_ablation` | 1.5678 | 5.0623 | 5.0063 | 17.1769 |

ARIMA在这组共同样本中 MAE 最低，相对最近值降低约7.12%和4.73%。单变量 LSTM 的 MAE 则比最近值增加约16.90%和31.71%。这些结果只对应当前固定序列、候选网格、窗口和随机种子。

| 步长 | 多品种 MAE | 零通道消融 MAE | 加入关联输入后的 MAE 变化 |
|---|---:|---:|---:|
| +1月 | 1.7005 | 1.5678 | 增加8.47% |
| +3月 | 5.3931 | 5.0623 | 增加6.54% |

验证期加入关联输入曾降低 MAE 约18.70%和33.69%，测试期没有延续该收益。+1测试的等权 MAPE 和方向准确率有小幅改善，但两个步长的测试 MAE 都变差；因此结论限定为“本轮关联输入未带来测试 MAE 收益”，不能扩大为所有指标均无变化，也不能据此判断药材间不存在关联。

## 复跑与独立核验

2026-11-11对两批已完成冻结产物重新执行文件核验，证据为 `data/monthly_lstm/20261110-verified-reproduction-verification.json`，状态 `passed`：

- 两批 manifest 均为 `complete`。每批1,361个产物、74个归档源码、89个归档输入的 SHA-256 全部匹配，无未登记文件。
- 9份顶层 CSV 全部逐字节一致：`ablation.csv`、`candidate_scores.csv`、`common_samples.csv`、`comparison.csv`、`comparison_by_series.csv`、`peer_selection.csv`、`predictions.csv`、`sample_audit.csv`、`validation_predictions.csv`。
- `selected_parameters.json`、`fit_diagnostics.json`、`protocol.json`、`requirements-monthly-lstm.lock` 全部逐字节一致；1,184个权重文件的路径和字节全部一致，诊断中的权重哈希也全部匹配。
- 按模型及完整样本键比较1,728条最终预测，最大绝对差为0。1,361个归档产物中1,360个哈希相同；唯一差异 `report.md` 是复跑命令中的批次路径，替换该路径后全文一致。manifest 的创建时间相应不同。
- 冻结源码导入检查通过，本机解析的依赖版本与 manifest 完全匹配：Python 3.13.9，PyTorch 2.11.0，归档构建为 `2.11.0+cpu`。

独立复算证据为 `data/monthly_lstm/20261110-verified-independent-verification.json`，状态 `pass`、问题数0，其来源 manifest 哈希与当前验收批次一致。该审计直接读取 CSV/JSON，不复用项目的评价或关联选择函数：重建288组训练样本，核对训练标签上界与标准化、288组匹配消融、56对关联筛选和8组候选分数；复算24行总体指标及192行逐序列指标，共3,096个指标值，最大绝对差为 `1.0800249583553523e-12`，低于 `1e-8` 容差。标准化参数最大差0，关联系数最大差 `3.3306690738754696e-16`。

本次文件核验读取并校验了上述独立复算证据，没有重复执行其数值审计或重新训练。1,184个权重本次做了哈希和字节比较，没有重新加载推理；原完整训练流程曾逐个从保存文件重载，诊断记载的最大重载预测差为0。

当前工作区在冻结之后为异常监测新增了 API 路由，因此 `src/herb_price_pipeline/api/app.py` 与归档版本不同；manifest记录的其余73个源码文件仍匹配。验收结论基于冻结 `code/` 的完整复跑，不声称当前工作区整棵源码与实验批次相同。精确复现须使用下列冻结脚本与 `code/src`。

旧 `20261110-final` 和 `20261110-reproduction` 原样保留。旧独立审计 `20261110-independent-verification.json` 为 `failed`：较低 CSV 保存精度使两项独立复算差异超出 `1e-8`，最大为 `1.5791101759532467e-8`。CSV 输出改为 `%.17g` 后生成了新的 `20261110-verified` 和完整复跑，两批通过当前核验。旧失败证据没有被覆盖，旧批次不作为本次验收结果。

2026-11-11主验收已运行全部5个月度测试文件，共66项通过（61项核心/运行器测试与5项三模型运行器测试分两次执行），包含CSV双精度保存回归、磁盘权重重载和实际网络未来扰动检查。规范与代码质量审查已完成，精度问题已在验收批次中修复。拟合次数、预测数和产物核验数不作为测试用例数量。

## 本机完整复现命令

以下命令使用已核验的本机四处依赖目录、验收批次的冻结包源码和冻结脚本。它会重新执行完整训练，输出到新的时间戳目录；脚本拒绝覆盖已有目录。`PYTHONDONTWRITEBYTECODE` 避免向冻结源码写入运行缓存。

```powershell
$lstmProject = 'D:\毕设\herb-price-pipeline'
$lstmBatch = Join-Path $lstmProject 'data\monthly_lstm\20261110-verified'
$lstmReplay = Join-Path $lstmProject ('data\monthly_lstm\verified-replay-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = @(
    (Join-Path $lstmProject '.venv\Lib\site-packages')
    (Join-Path $lstmProject '.codex-tmp\lstm-runtime-local')
    'D:\毕设\_check\monthly-models-deps'
    'D:\毕设\_check\monthly-lstm-deps'
    (Join-Path $lstmBatch 'code\src')
) -join ';'

& (Join-Path $lstmProject '.venv\Scripts\python.exe') -X utf8 `
    (Join-Path $lstmBatch 'code\scripts\run_monthly_lstm.py') `
    --comparison-dir (Join-Path $lstmBatch 'inputs\comparison') `
    --verify-manifest (Join-Path $lstmBatch 'manifest.json') `
    --output $lstmReplay
```

另一台机器需先按 manifest 使用相同 Python、平台及 PyTorch 构建，并在独立环境中安装 `requirements-monthly-lstm.lock`，再把 `PYTHONPATH` 指向冻结 `code/src`、调用冻结脚本。`--verify-manifest` 会核对输入、源码、候选网格、依赖版本、PyTorch构建和平台；任一不一致均拒绝作为精确复现。仅重新计算指标不能替代完整复跑。

## 结论适用范围

这些结果属于**当前修订快照的回顾性日历回测**，不是当年真实历史信息可用条件下的前瞻表现。数据包含来源后续修订；历史真实发布时间及逐条 `known_from` 尚未得到保障，即使标签满足日历上界，也不能据此证明该值当时已公开可得。报价重量单位未核实。

2026结果在此前研究中已被查看，本轮属于后续探索性扩展，不能称为从未触碰的独立测试集。当前仅固定一个随机种子，每次拟合样本少且窗口高度重叠，没有跨种子稳定性或统计显著性结论。关联筛选反映筛选期共同变化，不构成因果关系或投资判断。

本次交付范围为离线模型、冻结产物、复跑证据与验收文档；未提交、合并或部署，也未将 LSTM 接入线上预测。
