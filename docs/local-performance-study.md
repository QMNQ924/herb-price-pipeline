# 中药材行情平台本机并发性能复测

本轮使用 Windows 上的单进程 FastAPI 服务。服务与客户端共享主机，仅读取本地数据。压测不连接线上地址，不执行采集、写入业务数据或模型训练。运行期间应留有内存余量，避开日更任务与其他高负载程序。

以下命令使用[本机开发版快照](https://github.com/QMNQ924/herb-price-pipeline/tree/5ae69fb4b464d5323a70f6e73d460d98742b632b)的工作台、画像和研究接口及其压测脚本。主分支保留独立的汇总和报告工具，不提供这组混合负载所需的全部接口。

## 运行

项目根目录下的 .venv 需能运行 scripts/serve_live_api.py。独立压测端使用 Python 3.13.9、aiohttp 3.13.2 与 psutil 7.0.0。汇总脚本仅用标准库。输出目录须为新路径。

~~~powershell
python -B -X utf8 scripts/benchmark_local_api.py --output .codex-tmp/study
python -B -X utf8 scripts/summarize_local_api.py .codex-tmp/study .codex-tmp/result
python -B -X utf8 scripts/benchmark_dashboard_pair.py .codex-tmp/control
python -B -X utf8 scripts/summarize_local_api.py .codex-tmp/control/without_dashboard .codex-tmp/result/without_dashboard
python -B -X utf8 scripts/summarize_local_api.py .codex-tmp/control/mixed .codex-tmp/result/mixed
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_local_benchmark_summary.py
~~~

脚本配合 2026-12-26 的业务快照。更换数据时先核对 SERIES、ROUTES 和 valid 的范围、目录数与字段约束。预检不通过应排查数据差异。每次启动只绑定 127.0.0.1 的随机端口，使用独立工作区，在测试结束时清理自己的进程。试验开始前和结束后记录数据库、主要分析文件和服务源码的 SHA-256。

主试验依次模拟 10、20、50、100 用户，各预热 6 秒、计量 35 秒。100 用户持续阶段预热 6 秒、计量 180 秒。回到 10 用户预热 4 秒、计量 25 秒。各阶段等最后一个客户端请求结束后间隔 5 秒。首尾执行单用户串行检查。对照试验以独立新进程分别测试九项与十项业务。

## 核对数据

- metadata.json 记录本机时间、接口、参数、环境、受测文件摘要与实际阶段起止。before.json、after.json 依次记录接口名、序列参数、相对探测原点的起止秒数、毫秒耗时、HTTP 状态、结果和响应字节数。全局查询不使用序列参数。首页使用与序列对应的药材 ID。
- 各阶段 requests.csv 记录客户端完整请求。start_s、end_s 以计量期起点为零。负值代表预热。未收到响应头时 HTTP 记为 0。超时计失败，10 秒为名义超时时间，调度可能使实测值偏高。
- 各阶段 resources.csv 每秒记录一次。second 大于零对应正式区间。cpu 为服务进程消耗的 CPU 时间增量除以采样间隔和逻辑处理器数再乘 100。rss、private、available、commit_free 均为 MiB。client 前缀为压测程序，host 前缀为整机。lag_ms 是采样调度延迟。active 是当时正在等待结果的虚拟用户数。
- 正式压测阶段若可用物理内存低于 200 MiB 连续 3 秒、系统提交余量低于 3072 MiB 或服务进程私有内存超过 1536 MiB，脚本会中止。首次试跑单独使用 350 MiB 的物理内存限值。所有中断的运行都排除在汇总之外。
- phases.csv 按阶段汇总，endpoints.csv 按阶段和接口拆分，soak_30s.csv 将持续阶段分为 6 段。n、ok、errors 统计窗口内发起的请求及其最终状态，finished、succeeded 统计窗口内结束的请求。rps 与 goodput 分别是后两项除以区间时长。分位数使用最近秩法，成功样本为空时成功耗时留空。
- 同进程递增加压可观察积压效应。各档不独立，短窗口及无停顿闭环负载不能推算真实用户容量。不要把超时当成服务器已终止计算，也不要将试验结果外推到公网。
