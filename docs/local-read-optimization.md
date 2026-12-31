# 本机公开行情接口的并发控制与复测

以下为[本机开发版快照](https://github.com/QMNQ924/herb-price-pipeline/tree/5ae69fb4b464d5323a70f6e73d460d98742b632b)的实验说明。主分支的本地服务复用行情读取优化。研究和挖掘需添加 `--local-research`。工作台、画像、AI 以及下文涉及这些功能的复测仅适用于开发版。

## 生效入口

使用 scripts/serve_live_api.py 启动本地服务时，公开 GET 查询会经过 LiveReads。由 scripts/run_local_ai.py 调用该入口时同样生效。单独运行通用的 create_app 不会得到本机专用缓存。线上部署需另行验证。已有进程只有在重新加载代码后才会采用新配置。

## 计算与缓存边界

- 首页与排名使用数据库已有的序列和日期索引。按每个主序列自己的最新报价日期回退 7 或 30 天，再查不晚于目标日期的最近报价。没有报价或基准日以前没有历史时仍按缺失处理。完整趋势、全期价格摘要和市场可比性判断沿用原逻辑。
- 画像只读取一次公开映射，沿用映射一致才展示月度预测的条件。研究数据只为公开主序列提取最新日、前一日、30 天前的精确报价。此处不会用临近日期补缺。
- 匿名 GET 可复用首页、排名、品规画像、研究、药材目录与筛选项、价格明细、摘要、走势、跨市场比较、异动列表、周预测状态和单品规周预测。指定研究和挖掘文件路径时，另包括 research/lab 和 mining。只允许列表内的公开接口。带 Cookie、Authorization 或明确 no-cache、no-store 的请求绕过共享响应缓存。
- 数据版本包含数据库文件元数据和北京时间日期。按路由另查关联的月度发布、周预测、研究或挖掘文件。发现 WAL 或回滚日志时禁用复用。请求前后版本相同才写入。文件版本按文件标识、长度和最后修改时间识别，元数据不变的原位更新可能最多延迟 30 秒生效。仅缓存普通的完整 JSON 成功响应。单项不超过 256 KiB，每进程最多 128 项。
- 工作台和异动报告继续返回 no-store。工作台只复用一份公开品规目录和统计事件，每次请求重新鉴权，逐条复制事件后再加载订阅、反馈、审核及角色数据。写入时按实时行情校验。匿名异动报告另按品规和日期区间复用最多 64 份统计结果，每次请求重新判断本地模型开关。两者均检查行情库版本，最长复用 30 秒，no-cache 和 no-store 请求绕过复用。AI 问答与单品规解读不共享响应。
- 本机服务按进程限制公开查询，同时最多计算 2 个请求，含等待者最多接纳 128 个请求，排队预算 2 秒。命中缓存的请求不占计算名额。相同缓存键合并等待，共用这个预算。超限返回 503、SERVICE_BUSY 和 Retry-After 响应头。前端安全展示“查询繁忙，请稍后重试”。不会自动循环重试。
- 排队超过 10 毫秒的请求在计算前检查是否已断开。释放槽位和唤醒等待者使用 finally。该机制不会强制中断已经进入工作线程的 SQL。超时、拒绝、校验失败均计入错误。

## 实验复测

[第三轮复测](data/2026-12-31-forecast-review.md)记录研究和关联分析接口的解析复用、原始响应等价性核验，以及连续 100 并发测量。绕过响应和统计缓存的测试仍允许复用逐字节一致的文件解析结果。

[第二轮复测](data/2026-12-30-accuracy.md)记录了分组汇总、最新可比日查询和并发限制调整后的数据，包含连续正常负载对照和绕过缓存的结果。

2026 年 12 月 30 日的[复测记录](data/2026-12-30-performance.md)包括两种访问模式、工作台、完整周预测计算与月度训练。使用 check_live_responses.py 的 --repeat 7 参数会增加重复读、绕过缓存及独立工作台校验。请使用新的输出文件名，脚本会在输出目录创建对应的测试工作台。

主测试按 docs/local-performance-study.md 执行。每个版本都应从相同的只读数据副本启动。将服务的 src、scripts/serve_live_api.py、scripts/benchmark_local_api.py 以及五个输入文件按项目布局保存为快照。五个输入文件分别为 config/research_lab.json、data/live/market.sqlite3、data/insights/current.json、data/mining/current.json 和 data/forecasts/current.json。

~~~powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts/check_live_responses.py . .codex-tmp/check_live.json
python -B -X utf8 scripts/benchmark_local_api.py --output .codex-tmp/control-bypass --cache-check bypass
python -B -X utf8 scripts/benchmark_local_api.py --output .codex-tmp/control-normal --cache-check normal
python -B -X utf8 scripts/summarize_local_api.py .codex-tmp/control-bypass .codex-tmp/result-bypass
python -B -X utf8 scripts/summarize_local_api.py .codex-tmp/control-normal .codex-tmp/result-normal
~~~

额外对照分别在两个新进程上只测 100 用户。bypass 在预热与计量时发送 Cache-Control 请求头以绕过响应缓存与请求合并，normal 使用正常访问。各自预检和末尾复查仍为标准访问。不要把这个开关解释为关闭 SQLite 页缓存、系统文件缓存或预测文件解析缓存。

逐 URL 核验使用独立的 FastAPI 测试客户端，比较规范化响应摘要和状态码。默认范围以 2026-12-26 数据快照为准。该脚本不启动网络服务，不修改业务库。注意同一目录下的每次压测输出需要使用新的路径。

~~~powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/api tests/test_local_benchmark_summary.py
Set-Location web
npm run test -- run tests/api-client.spec.ts
~~~
