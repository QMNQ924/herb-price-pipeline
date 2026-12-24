# 月度价格聚类与同期关联分析

依据已确认的第二步开发方向及用户“继续”，本轮交付离线挖掘、可复跑产物和网站只读展示。人工标注的异动准确率与影响因素因果分析仍需独立证据，本轮不生成这些结论。

## 数据

冻结当前SQLite及30味网站主序列映射。始终保留source/herb/market/origin/specification/unit/unit_status、字符串series_id与数据库api_series_id。沿用已有aggregate_monthly，从2020-01到as_of所在月份保留完整月历，仅已结束且每天有报价的月可参与月收益。收益为100*(本月均价/上月均价-1)，仅允许相邻日历月均完整。

发现期2020-01—2024-12。按发现期有效收益数至少48选择系列，不使用后续价格筛选。当前预检有28味主序列满足要求，甘草和牛膝的当前主序列历史不足，保留排除说明，不更换品规补齐。其余28味共同发现期收益月份57个；2023-01缺日报价造成2023-01和02收益被排除。后续检查期2025-01—2026-10，允许2025-01使用2024-12报价计算收益，预计22个共同月。两期分别只使用入选序列共有有效月份，空交易月份计入规则分母。

## 聚类

每条入选序列提取三个特征：月收益均值mean_return_pct、月收益总体标准差volatility_pct、绝对月涨跌达到5%的月份比例large_change_fraction。特征来自发现期共同月份，跨序列标准化，零方差scale置1。KMeans使用k=2,3,4,5、n_init=20、random_state=20261112、algorithm=lloyd。在完整有效簇且每簇至少2个成员的候选中，按发现期轮廓系数最大选k，同分取小k。无合格候选时返回insufficient状态，不能强行生成分类。

簇编号按原始特征中心的volatility、mean、large_change_fraction升序重新编号1..k，保存scaler与标准化中心和候选评估。用原scaler和中心分配后续期特征（后续共同月不足12时不分配），报告成员分组变化比例。该比例是跨时期描述稳定性，不是预测准确率。保留所有品规身份，不使用原始价格水平混合聚类。

## 同期关联

每个共同月份是一笔交易，某序列涨幅>=5%生成up项，跌幅<=-5%生成down项，其他变化不生成项。采用mlxtend的FP-Growth，min_support=0.10、use_colnames=True、max_len=2，保留频繁单项和二项，剔除同序列组合。生成单项到单项规则，发现期support>=0.10、confidence>=0.60、lift>=1.20才保留，阈值本轮固定。保存频繁项集及所有保留规则和真实计数。

support=joint_n/n，confidence=joint_n/antecedent_n，lift=confidence/(consequent_n/n)。原规则原样在后续期重算，分母为0时null，不新选规则、不修改阈值。later_meets_thresholds按同一三个阈值判定。展示同期共现含义、支持度对应样本数、条件频率及提升度。没有规则也输出空结果。另输出每对序列的同期Pearson相关及有效月数，常数序列相关为null。所有结果均属于当前修订快照的探索性描述，缺乏历史known_from保障且后续年份此前已查看，不能称为未接触测试集、因果或领先预测。

## 产物及接口

核心模块analysis/price_mining.py提供analyze_monthly(monthly,selected)，返回tables、bundle、model字典。selected包含完整IDENTITY加api_series_id和herb_id。

bundle字段固定为schema_version=price-mining-v1、discovery_period={start,end,common_months}、later_period同结构、method、coverage、clusters、rules、correlations、notices。coverage每项为完整身份、api_series_id、herb_id、discovery_n、later_n、included、reason。clusters含status、selected_k、silhouette、stability_fraction、candidates、profiles、members；members每项完整身份加cluster、later_cluster、discovery和later，特征对象为n和上述三个特征。rules含antecedent和consequent（各series_id、herb、direction）、discovery和later（各n、antecedent_n、consequent_n、joint_n、support、confidence、lift）、later_meets_thresholds。correlations含left_series_id、right_series_id、discovery_r、later_r、discovery_n、later_n。runner补batch_id、as_of、data_as_of。

离线runner从只读SQLite备份开始，输出daily_prices.csv、selected_series.csv、monthly_prices.csv、核心tables、model.json、analysis.json、protocol.json、requirements-mining.lock、归档code和manifest，CSV以17位有效数字保存。运行失败留下failed清单；目录拒绝覆盖。记录源码、输入和产物哈希以及运行依赖。完整复跑使用冻结源码/SQLite并比较确定性产物。通过核验后复制analysis.json到data/mining/current.json供本地展示。

GET /api/v1/mining从HERB_MINING_BUNDLE读取已生成结果，无环境设置时preparing。启动本地只读服务时默认指向data/mining/current.json。使用有限大小、严格结构和有限数值校验，拒绝损坏/不完整包。读取时核对公开可见序列身份和主序列映射，不向浏览器暴露文件路径。返回{status:ready,analysis:bundle}或{status:preparing|unavailable,message}。

Vue新增/mining“关联分析”页面，展示快照日期、区间、排除说明、分组卡片和成员特征/后续分组、规则列表（可按药材筛选）及发现/后续对照。规则排序沿用发现期结果。显示支持/计数/条件频率/提升度，解释“同月”，关联明细与品规可查。空规则、未就绪、损坏、请求失败均有明确状态。页面只读，不在请求时重新训练。复用站点样式，保持小屏局部表格滚动与无页面级横溢。

## 依据与验收

KMeans/轮廓系数口径参照scikit-learn官方文档：https://scikit-learn.org/stable/auto_examples/cluster/plot_kmeans_silhouette_analysis 。FP-Growth参数及实现参照mlxtend官方文档：https://rasbt.github.io/mlxtend/user_guide/frequent_patterns/fpgrowth/ 。项目只实现本轮明确的二项规则范围。

测试包括缺月不跨接、后续扰动不改变发现期特征/scaler/分组/规则、标签稳定、单项剪枝、空交易分母、零分母、常数相关、身份和损坏包、页面筛选与状态。正式运行后独立SQL/公式核对月收益、规则计数和簇距离归属，完整复跑比较CSV/JSON，并完成真实API与生产构建的桌面/移动浏览器验收。
