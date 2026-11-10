# 三十种药材多来源扩量 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 药通网与康美中药网对齐天地网三十种药材，采集全部可发现且可核验的公开价格序列，交付覆盖和增量审计。

**Architecture:** 复用现有PublicClient、原始证据、解析和批次校验；新增独立扩量调度模块，官网链接驱动康美品规/市场遍历，药通公开品种页逐项核验。保留旧批次与旧训练逻辑；新采集输出独立批次，不自动送入单序列训练。

**Tech Stack:** Python、httpx、pandas、pytest；现有Anaconda运行时。当前分支codex/training-baselines含既有未提交成果，原地增量修改，不混合提交既有文件、不切换分支。

---

### Task 1：发现依据、目录及测试基线

Files: config/multisource/catalog.json；data/source_probes/thirty-herb-expansion-20261029/；本计划和已批准设计。

- [x] 核对正式30种名单及两站17种基线，保存官网目录和入口探测原始响应。
- [x] 执行原有43项多来源测试；Windows默认临时目录不可写时改用工作区独立basetemp并关闭旧cache，结果43项通过。
- [x] 从已保存官网链接或官方搜索结果发现13种药通入口，访问后核验名称。不能凭ID推测URL。
- [x] 保存目录发现来源、原始字节哈希；登录历史页停止继续探查，该入口不用于扩量。

### Task 2：支持康美官方多市场身份与链接发现（独立子任务）

Files: src/herb_price_pipeline/multisource/parsers.py；新增discovery.py；tests/test_multisource_discovery.py。

- [x] 先添加失败测试：安国页面解析为安国市场并保持不同series_id；未知市场拒绝；网页药材不匹配拒绝；发现链接只接受同站官方history/month路径，去重并排除外链、脚本及其他药材。
- [x] 运行pytest确认功能缺失，再最小实现。km_identity依据网页drug_site和可核验市场标签解析亳州、安国、玉林、普宁、廉桥、成都；月频市场保持空。
- [x] discovery.km_price_links(text,herb)返回按出现顺序去重的相对history_price_XXXX-XXXX-XX.html与month_price_XXXX-XXXX.html链接，只接受已验证该药材的页面。
- [x] 保留旧默认品规series_id与原测试；用指定basetemp运行新增和原43项测试。不得改collector、storage、merge与旧训练特征；storage会复用通用km_identity验证。

### Task 3：独立扩量调度、证据和中断恢复

Files: src/herb_price_pipeline/multisource/expansion.py；tests/test_multisource_expansion.py；scripts/collect_thirty_herb_multisource.py。

- [x] 测试先行：公开页候选去重、同市场多规格不合并、空价格不算品种成功、访问阻断保存响应并停批、输出原始引用可复验。
- [x] 接口collect_expanded(herbs,yt_pages,output_root,start_date,end_date,sources)；药通沿用公开品种页声明默认请求，康美以目录搜索定位品种后遍历实际页面链接，逐页验证变量与响应。
- [x] 用现有COLUMNS与schema_version=1写prices.csv、series.json、quality.json、manifest.json；记录候选页面的成功、重复、空、失败。每序列原始响应与身份页均保留SHA-256。旧父批次不覆盖。
- [x] 逐药材写checkpoint，异常/停批仍保存；正式结束再load_verified_batch。普通超时另批有限补采；不重试访问控制。
- [x] 每源串行至少3秒；康美月/日不混；不向已有单序列features/experiment自动传入新集合。

### Task 4：先小批验证，再完整实采

- [x] 先丹参验证多市场多规格原始回放，检查官方页字段是否可靠；不可靠候选单独隔离。
- [x] 药通补齐13种并刷新公开目录，康美扩展30种全部已发现候选。主流程持续输出进度并写入独立data/multisource扩量目录。
- [x] 在官方脚本/页面声明范围内检查历史入口，不猜日期参数。未登录历史页保留阻断证据；实际窗口缺口如实报告。
- [x] 对失败候选有限补采；对源内重叠观测分开报告相同与冲突，任何跨批修订不覆盖旧证据。

### Task 5：审查、验证与交付

Files: docs/data/2026-10-29-thirty-herb-multisource-expansion.md；对应JSON审计和覆盖CSV（data目录）。

- [x] 独立子代理先查需求符合，再查数据身份/证据和代码质量，修复确认的问题。
- [x] 已保存实采源码快照并核验两批次版本哈希后，补原单品规collector的牛膝来源名兼容红绿回归；其请求ycnam使用已核验source_herb。扩量执行器原已正确处理；正在运行的进程保持其已加载版本。兼容修复通过后，后续补采闭包与明确空提示回归完成，最终全套887项通过。
- [x] 全套pytest（独立工作区basetemp、no:cacheprovider、LOKY_MAX_CPU_COUNT=4）；全部正式原始响应、处理CSV与manifest哈希核验。
- [x] 重新统计每源药材、序列、唯一行数、频率、年份覆盖、变价次数与旧25415条基线的新增/冲突数；检查30种集合相等。
- [x] 审计完成后导出两站汇总价格视图expanded_prices.csv，保留input_batch以关联summary.inputs中的原批次路径；原raw_path仍相对于原批次，不将该视图冒充原生采集批次或训练输入。
- [x] 中文报告列出精确新增数量、实际时间窗口、未解决缺项、复现命令和制品路径。不声称新模型已训练或上线。

执行方式：用户已授权当前聊天执行，使用子任务实现与独立审查，主代理负责发现、调度、实采和最终核验。不再重复询问是否开始。



