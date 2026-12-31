"""Render the offline A4 report for the December 2026 performance experiment."""
import json
from pathlib import Path
from html import escape
import sys

folder, dest = map(Path, sys.argv[1:3])
if json.loads((folder/"metadata.json").read_text(encoding="utf8"))["start"] != "2026-12-26T23:25:41.897339+08:00":
    raise SystemExit("This narrative is specific to the 2026-12-26 run. Use summarize_local_api.py for a new run.")
data = json.loads((dest/"summary.json").read_text(encoding="utf8"))
meta = json.loads((folder/"metadata.json").read_text(encoding="utf8"))
phases, endpoints, windows = data["phases"], data["endpoints"], data["windows"]
levels, soak, recovery = phases[:4], phases[4], phases[5]
names = {"herbs":"药材目录", "dashboard":"首页总览", "trend":"价格趋势", "prices":"报价列表",
         "weekly":"周预测", "alerts":"异动报告", "lab":"研究实验室", "mining":"数据挖掘",
         "profile":"序列画像", "research":"研究数据", "summary":"价格摘要"}
labels = ["10", "20", "50", "100", "持续 100", "恢复 10"]
pages = []


def f(v, d=2):
    return "—" if v is None else f"{v:,.{d}f}"


def table(headers, rows, cls=""):
    body = "".join("<tr>"+"".join(f"<td>{v}</td>" for v in row)+"</tr>" for row in rows)
    return f'<table class="{cls}"><thead><tr>' + "".join(f"<th>{h}</th>" for h in headers.split("|")) + f"</tr></thead><tbody>{body}</tbody></table>"


def page(kicker, title, subtitle, body):
    i = len(pages)+1
    pages.append(f"""<section><header>中药材行情分析与预测平台 <span>系统测试　/　{meta['start'][:10]}</span></header>
    <div class="over">{i:02d}　{ kicker }</div><h1>{title}</h1><div class="sub">{subtitle}</div>
    {body}<footer>本机只读 API　·　性能与稳定性评价<span>{i:02d}　/　TOTAL</span></footer></section>""")


def cards(items):
    return '<div class="grid">' + "".join(f'<div><small>{name}</small><b>{value}</b><small>{desc}</small></div>'
                                           for name,value,desc in items) + '</div>'


def bars(title, values, legends, digits=2, color="#007568"):
    peak = max(values) or 1
    s = f'<div class="bars"><strong>{title}</strong>'
    for key, v in zip(legends, values):
        s += f'<div><em>{key}</em><aside><i style="width:{100*v/peak:.2f}%;background:{color}"></i></aside><b>{f(v,digits)}</b></div>'
    return s+'</div>'


def chartpair(left, right):
    return f'<div class="pair">{left}{right}</div>'


css = """
@page {size: A4; margin:0}
*{box-sizing:border-box}body{background:#e7efee;margin:0;color:#183543;font:14px/1.64 "Microsoft YaHei","SimSun",sans-serif;font-variant-numeric:tabular-nums}
section{width:210mm;height:296.8mm;background:white;margin:18px auto;position:relative;padding:13mm 15mm 16mm;break-after:page}
section:last-child{break-after:auto}
header,footer{font-size:12px;letter-spacing:.8px;color:#4d6773}
header{padding-bottom:11px;border-bottom:2px solid #007568;font-weight:bold}
header span,footer span{float:right}
footer{position:absolute;bottom:10mm;left:15mm;right:15mm;border-top:1px solid #cfdedd;padding-top:9px}
.over{margin:22px 0 5px;color:#007568;font-weight:bold;letter-spacing:1px;font-size:13px}
h1{margin:0 0 6px;font-size:29px;line-height:1.35;letter-spacing:.5px}
.sub{color:#486370;font-size:14px;margin-bottom:20px}h2{font-size:17px;margin:19px 0 7px}
p{margin:6px 0 10px}b,strong{font-weight:700}small,.note{color:#536e79;font-size:12px;line-height:1.6}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin:12px 0 17px}
.grid>div{padding:12px 14px;background:#eaf5f2;border-top:3px solid #168476}
.grid b{display:block;font-size:25px;color:#075f56;margin:2px 0}
table{width:100%;border-collapse:collapse;text-align:right;margin:7px 0 10px;font-size:12.6px;line-height:1.4}
th,td{padding:8px 6px;border-bottom:1px solid #dce7e8}th{background:#193f4c;color:white;font-weight:500}
tr:nth-child(even) td{background:#f4f8f8}td:first-child,th:first-child{text-align:left;padding-left:9px}
td:first-child{font-weight:bold}table.small{font-size:11.8px}.small td,.small th{padding:7px 5px}
.left td,.left th{text-align:left}article{padding:13px 16px;background:#fdf4e8;border-left:4px solid #c46a24;margin:15px 0;color:#6b391e}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:12px 0 14px}
.bars{border:1px solid #dae6e5;padding:12px 14px;font-size:12px}.bars strong{display:block;margin-bottom:10px;font-size:13px}
.bars>div{display:grid;grid-template-columns:40px 1fr 56px;align-items:center;height:24px}
aside{height:10px;background:#edf2f3}i{height:100%;display:block}em{font-style:normal}.bars b{text-align:right}
code{font:12px Consolas,monospace;overflow-wrap:anywhere}
section:is(:nth-child(3),:nth-child(4),:nth-child(6)) :is(th,td){padding:5px 5px}
section:is(:nth-child(3),:nth-child(4),:nth-child(6)) h2{margin:14px 0 6px}
section:is(:nth-child(3),:nth-child(4),:nth-child(6)) article{margin:11px 0;padding:10px 14px}
.bars>div{grid-template-columns:45px 1fr 60px}
@media print{body{background:white}section{margin:0}*{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
"""

def methods():
    page("实验设计", "如何模拟并发访问", "六个阶段在同一服务进程依次执行。四档负载使用相同接口、参数池和超时规则。", f"""
    <h2>运行环境与数据</h2>
    {table("项目|实际配置",[
        ("机器",f"{meta['cpu']}，14 核 20 线程，内存 {meta['ram']/2**30:.1f} GiB"),
        ("服务", "Windows 11 22621，Python 3.13.9，FastAPI 0.162.0，Uvicorn 0.54.0 单进程"),
        ("数据访问","SQLAlchemy 2.1.6，SQLite 只读连接，NullPool，独立工作目录"),
        ("负载工具","Python asyncio + aiohttp 3.13.2，psutil 7.0.0 每秒采样，本机回环 HTTP"),
        ("数据快照","全库 718,973 条报价，覆盖 2020-01-01 至 2026-12-26，前台目录 30 种药材"),
        ("抽样序列","安国川芎 47、亳州白术 29、安国板蓝根 63、安国泽泻 98，按轮次更换"),
    ],"left")}
    <h2>负载与判定</h2>
    <p>各虚拟用户从不同接口开始，按固定顺序循环访问十项业务，每次仅发一个请求，收到结果或超时后立即继续。共享连接池上限等于用户数。每轮原则上每项各一次，窗口切分和超时会使各项实际占比变化。</p>
    <p>四档分别预热 6 秒、计量 35 秒。随后 100 用户预热 6 秒、持续计量 180 秒，再以 10 用户预热 4 秒、观察 25 秒。每阶段停止发起后等待客户端请求结束，再间隔 5 秒。服务端仍可能处理前阶段已被客户端放弃的任务。</p>
    <p>以 HTTP 200、JSON 可解析、对应业务字段通过检查为成功。客户端总超时采用前端的 10 秒设置。耗时从发起到读完并校验或报错为止，含连接等待和客户端解析，不含浏览器渲染。超时反映等待上限，不能推算服务实际完成时间。</p>
    <h2>统计口径</h2>
    <p><b>延迟与错误率</b>　按计量期内发起的请求统计，跟踪至结束。错误率为失败数除以发起数。按耗时升序取第 ⌈p × N⌉ 项为分位数。总体延迟包含失败，成功 P95 单独计算。</p>
    <p><b>吞吐量</b>　以计量期内结束的请求数除以秒数，含跨越预热边界的请求。有效吞吐量仅计成功结束的请求。起止跨窗时，它与本期发起并最终成功的数量除以秒数可能不同。</p>
    <p class="note">开题报告提出并发性能与日常交互评价，未指定数值门槛。本报告用整体 P95 ≤ 2 秒且错误率 &lt; 1% 作为讨论用参考。前端超时设置见 web/src/api/client.ts。</p>""")

def overview():
    low, best, mid, high = levels
    count = sum(t["n"] for t in levels)
    page("主要发现", "系统并发性能与稳定性测试报告", "中药材行情分析与预测平台　/　10、20、50、100 用户分级负载与降压恢复", f"""
    {cards([("四档累计请求",f(count,0),"仅计正式窗口内发起"),
            ("最高有效吞吐量",f(best['goodput'])+" 次/秒","出现在 20 用户档"),
            ("100 用户错误率",f(high['error_pct'])+"%","35 秒分级测试")])}
    <h2>当前配置能支撑多少并发</h2>
    <p>四档均未达到本次交互参考值（P95 ≤ 2 秒且错误率 &lt; 1%）。10 用户时半数请求约在 {f(low['p50'],0)} 毫秒内结束，但首页已有超时。20 用户时有效吞吐量最高，首页仍有 24 次超时。当前数据无法确定可稳定承载的最大用户数。</p>
    {table("用户|发起|成功|失败|错误率|平均（秒）|P95（秒）|有效次/秒",[
       [r['users'],r['n'],r['ok'],r['errors'],f(r['error_pct'])+'%',f(r['avg_ms']/1000),f(r['p95']/1000),f(r['goodput'])] for r in levels])}
    {chartpair(bars("有效吞吐量　次/秒",[r["goodput"] for r in levels],labels[:4]),
               bars("请求错误率　%",[r["error_pct"] for r in levels],labels[:4],2,"#c05d26"))}
    <article><b>50 用户是首次观察到普遍超时的档位。</b> 十类接口都出现失败，有效吞吐量较 20 用户下降 {f((1-mid['goodput']/best['goodput'])*100,1)}%。100 用户时超过一半请求等待至客户端超时。增加并发未带来相应的业务处理能力。</article>
    <h2>稳定性与适用范围</h2>
    <p>100 用户持续 3 分钟的错误率为 {f(soak['error_pct'])}%，降至 10 用户后，25 秒观察期错误率为 {f(recovery['error_pct'])}%。服务进程在各阶段保持同一 PID，业务可用性应结合成功请求数和恢复速度判断。</p>
    <p class="note">本次只测本机单进程只读 API。虚拟用户连续发起查询，无阅读停顿。结果不能直接换算成注册人数、在线人数、公网页面加载速度或生产部署容量。</p>""")


def details():
    page("响应时间与吞吐量", "从典型等待到最慢的一批请求", "单位为毫秒。P50、P95 和 P99 分别表示样本按耗时排序后的第 50、95 和 99 百分位。",f"""
    {table("用户|平均|P50|P95|P99|最大|成功 P95",[
    [key,*[f(r[k],1) for k in ['avg_ms','p50','p95','p99','max_ms','ok_p95']]] for key,r in zip(labels,phases)])}
    <p class="note">“—”表示没有成功样本。超时回调受客户端调度影响，观测耗时可略高于 10,000 毫秒。大量超时将整体高分位限制在截止线附近。</p>
    <h2>请求发起与结束的两种计数</h2>
    {table("用户|发起|超时|其他失败|窗口结束数|成功结束|总次/秒|有效次/秒",[
      [key,r['n'],r['timeouts'],r['errors']-r['timeouts'],r['finished'],r['succeeded'],f(r['rps']),f(r['goodput'])] for key,r in zip(labels,phases)],"small")}
    <article><b>为什么 100 用户的总吞吐量上升？</b> 超时也会结束一次客户端请求。100 用户档每秒结束 {f(levels[3]['rps'])} 次，其中仅 {f(levels[3]['goodput'])} 次成功。评估可用性时应优先看有效吞吐量。</article>
    <p>100 用户计量期内发起 401 次，最终成功 114 次。同期内成功结束的 191 次还包括预热阶段进入的请求，且不计窗口后才结束的请求。用发起批次的最终成功数折算，仅为 {f(114/35)} 次/秒。短窗口容易受到边界影响，应结合后续 180 秒结果解读。</p>
    <h2>如何理解延迟分布</h2>
    <p>10 用户档平均耗时 1.25 秒，中位数仅 62 毫秒。20 用户档的成功 P95 较低，但该档首页请求全部超时，被排除在成功样本之外。单看成功延迟会高估用户体验。</p>
    <p>到 50 用户，中位数升至 7.52 秒。到 100 用户，即使只看成功请求，P95 也已达到 9.88 秒，接近前端等待上限。</p>""")

def resources():
    page("CPU 与内存", "服务占用与整机压力", "每秒采样。CPU 均按整机 20 个逻辑处理器归一，单个逻辑处理器持续满载约占 5%。", f"""
    <h2>服务进程</h2>
    {table("用户|CPU 均值|CPU 峰值|RSS 均值|RSS 峰值|私有峰值|线程峰值|句柄峰值",[
        [label,f(r['cpu'])+'%',f(r['cpu_max'])+'%',f(r['rss'],1),f(r['rss_max'],1),
         f(r['private_max'],1),int(r['threads_max']),int(r['handles_max'])] for label,r in zip(labels,phases)],'small')}
    <p class="note">所有内存量均为 MiB。RSS 是进程当时驻留在内存中的工作集，私有内存是该进程独占的提交量。峰值是秒级采样的最大值，短于采样周期的尖峰可能漏记。</p>
    {chartpair(bars("服务平均 CPU　%",[r["cpu"] for r in levels],labels[:4]),
               bars("服务工作集峰值　MiB",[r["rss_max"] for r in levels],labels[:4],1,"#366985"))}
    <h2>同机压测程序和系统</h2>
    {table("用户|压测 CPU 均值|压测 RSS 峰值|整机 CPU 均值|整机 CPU 峰值|内存占用峰值|最低可用",[
       [label,f(r['client_cpu'])+'%',f(r['client_rss_max'],1),f(r['host_cpu'],1)+'%',f(r['host_cpu_max'],1)+'%',
        f(r['host_memory_max'],1)+'%',f(r['available_min'],1)] for label,r in zip(labels,phases)],"small")}
    <article>整机可用内存最低为 {f(min(r['available_min'] for r in phases),1)} MiB。后台应用与压测程序共用硬件，缓存回收和分页可能影响响应。整机内存占用包含其他进程，不能全归到 API。</article>
    <p>低 CPU 占比与请求超时同时出现。需要进一步记录请求排队、数据库执行、对象构造与线程等待时间，才能判断各环节的影响。当前采样不足以认定 CPU、内存或数据库中的某一项是唯一瓶颈。</p>""")


def businesses():
    group = {(r["phase"],r["endpoint"]):r for r in endpoints}
    def cell(r):
        return f"{r['errors']} / {r['n']}"
    page("业务定位", "超时首先集中在首页总览", "各档单元格为失败数 / 发起数。最后一列为 100 用户分级测试的成功请求 P95，单位为毫秒。",f"""
    {table("业务|10 用户|20 用户|50 用户|100 用户|成功 P95",[
         [names[k],*[cell(group[r["phase"],k]) for r in levels],f(group["load100",k]["ok_p95"],0)] for k in meta['routes']])}
    <h2>故障范围如何扩大</h2>
    <p>10 用户时首页的 30 次请求中有 11 次超时，其余 256 次查询全部通过。20 用户时首页 24 次均超时，其他 332 次全部通过。到 50 用户时，价格趋势也有 30 / 47 次超时，报价列表有 19 / 43 次超时。</p>
    <p>100 用户时，十类接口中有九类仍返回过成功结果，但所有类别均有明显超时。周预测查询读取已有预测，异动报告根据历史报价计算风险与后续表现，未触发模型重训或新一轮行情采集。</p>
    <h2>代码中值得优先测量的部分</h2>
    <p>首页调用 <code>get_dashboard</code>，读取摘要和趋势后，通过 <code>_load_primary_histories</code> 提取多条主序列的历史报价，再组装市场比较、排名、总览和预测。历史查询按序列与日期排序，未按首页展示区间裁剪。</p>
    <article>建议先给上述步骤分别计时，记录每次读取的行数。若历史汇总耗时占比高，可在数据更新后预计算总览与排名，并按数据版本缓存。上线前要核对最新日期、缺失日期基准、市场与规格是否保持一致。</article>
    <p class="note">代码位置为 src/herb_price_pipeline/api/dashboard.py。首页使用药材 ID，其余按序列查询的接口使用序列 ID，见实验设计页。</p>""")

def stability():
    before, after = [[r for r in json.loads((folder/(key+".json")).read_text())] for key in ("before","after")]
    assert [r[6] for r in after] == ["timeout"]*10+["ok","timeout"]+["ok"]*28
    assert meta["inputs_unchanged"] and len({s["pid"] for s in meta["phases"].values()}) == 1
    page("持续负载与恢复", "持续 100 用户时，服务能否保持可用", "每行覆盖连续 30 秒。失败率按发起批次计算，吞吐量按该区间内结束的成功请求计算。", f"""
    {table("秒数|发起|失败|错误率|有效次/秒|CPU 均值|RSS 均值|句柄峰值",[
       [str(t["start"])+"–"+str(t["end"]),t["n"],t["errors"],f(t["error_pct"])+"%",f(t["goodput"]),
        f(t['cpu'])+'%',f(t["rss"],1),int(t["handles_max"])] for t in windows],"small")}
    {chartpair(bars("服务工作集均值　MiB",[r['rss'] for r in windows],[str(r["end"])+" s" for r in windows],1),
          bars("服务私有内存均值　MiB",[r['private'] for r in windows],[str(r["end"])+" s" for r in windows],1,"#366985"))}
    <p>服务工作集均值由首段的 {f(windows[0]['rss'],1)} MiB 变为末段的 {f(windows[-1]['rss'],1)} MiB。超时后仍在运行的操作、待处理任务和内存分配器保留都可能影响曲线。当前没有对象分配跟踪和长时间空闲观测，无法判定内存泄漏。</p>
    <h2>降回 10 用户后</h2>
    {table("阶段|成功 / 发起|错误率|成功 P95（毫秒）|有效次/秒|RSS 均值",[
         [k,f"{r['ok']} / {r['n']}",f(r['error_pct'])+"%",f(r['ok_p95'],1),f(r['goodput']),f(r['rss'],1)] for k,r in zip(["初始 10 用户","持续 100 用户","恢复 10 用户"], [levels[0],soak,recovery])])}
    <article><b>同一进程内观察到延迟恢复。</b> 降压期仍全部超时。客户端并发请求结束 5 秒后开始串行复查，前 10 次都超时，约 {f(after[10][3]-after[0][2],1)} 秒首次成功返回药材目录。下一次首页仍超时，之后 28 次连续成功。首次成功时间不能等同于全面恢复时间。</article>
    <p class="note">测试前后使用相同参数顺序逐个复查 40 次，分别成功 {sum(r[6]=="ok" for r in before)} 和 {sum(r[6]=="ok" for r in after)} 次。串行复查与并发测试的负载不同。本次仅观察短时过载与恢复，尚未覆盖数小时的稳定运行。</p>""")

def paired():
    a,b = [json.loads((dest/k/"summary.json").read_text()) for k in ("mixed","without_dashboard")]
    x,y = a["phases"][0],b["phases"][0]
    from summarize_local_api import read, stats
    common = []
    for key in ("mixed","without_dashboard"):
        rows = read(folder.parent/"perf_pair2"/key/"load20/requests.csv")
        common.append(stats([r for r in rows if r["endpoint"]!="dashboard"],0,35))
    page("补充对照", "首页请求对其余查询的影响", "两个新实例依次承接 20 个虚拟用户。先轮询首页以外的九项业务，再测含首页的十项业务。",f"""
    <h2>两次运行的整体表现</h2>
    {table("请求组合|发起|超时|错误率|总体 P95（毫秒）|有效次/秒|RSS 峰值",[
    [l,r["n"],r["timeouts"],f(r["error_pct"])+"%",f(r["p95"],1),f(r["goodput"]),f(r["rss_max"],1)]
    for l,r in zip(["含首页","去掉首页"],[x,y])])}
    <h2>仅比较两组共有的九类查询</h2>
    {table("所在组|发起|失败|平均（毫秒）|P95（毫秒）|有效次/秒",[
    [l,r["n"],r["errors"],f(r["avg_ms"],1),f(r["p95"],1),f(r["goodput"])] for l,r in zip(["含首页","去掉首页"],common)])}
    {chartpair(bars("九类查询的 P95　毫秒",[r["p95"] for r in common],["含首页","无首页"],1),
               bars("九类查询的有效吞吐量　次/秒",[r['goodput'] for r in common],["含首页","无首页"],2,"#366985"))}
    <article><b>含首页组的 25 次失败全部来自首页。</b> 去掉首页后，其余九项的 P95 从 4.95 秒降至 2.90 秒，有效吞吐量约为含首页时的 {f(common[1]["goodput"]/common[0]["goodput"])} 倍。序列画像和研究数据的 P95 仍达 3.53 秒和 3.13 秒，值得与首页一并排查。</article>
    <h2>如何解释这组对照</h2>
    <p>两个实例均使用相同数据库与代码，分别预检后预热 6 秒、计量 35 秒。第一组从访问顺序中移除首页，用户继续访问其他接口，故其他接口的请求频率也随之改变。该对照只用于定位进一步排查的方向。</p>
    <p>正式分级测试在同一进程上递增压力。这里使用新进程，减少了前一档积压的影响。两组各执行一次，顺序固定，主机后台负载及系统缓存仍有影响。不能将组间差值解释为某段 SQL 的耗时，或当作优化后的验收成绩。</p>
    <p class="note">“去掉首页”只改变了压测端的请求组合，平台功能和生产配置均未修改。两组原始数据及按接口汇总单独归档，不计入主测试。</p>""")


def appendix():
    page("复核与改进", "复现实验与后续验收", "本轮为单机、短期、固定顺序的容量摸底。改善性能后需在相同业务组合上重新测量。",f"""
    <h2>业务请求清单</h2>
    {table("业务|GET 路径（统一前缀 /api/v1/）|主要校验项",
     [[names[k],"<code>"+escape(v)+"</code>",test] for (k,v),test in zip(meta["routes"].items(),
      ["30 种药材","药材 ID 与趋势","至少 300 个点","50 条记录","预测点及历史","序列与评估天数","序列与对比项","关联规则","序列及月度记录","月度数据与映射"])],"small left")}
    <h2>复核材料与实验边界</h2>
    <p>证据包保留逐请求记录、秒级资源、探测结果、日志、输入文件摘要和统计脚本。正式运行开始于 {meta['start'][11:19]}，结束于 {meta['end'][11:19]}（北京时间）。各阶段计量期每秒采样的在途用户数均等于设定并发数。输入文件前后摘要一致。</p>
    <p>主测试首次试跑和补充对照首次尝试分别因可用内存连续 3 秒低于 350 和 200 MiB 中断，均单独归档，未并入正式结果。正式运行监测物理内存、提交余量及进程私有内存，保护条件见证据包。</p>
    <h2>按优先级复测</h2>
    <p><b>1　先处理过载恢复。</b> 记录服务端等待时长、并发执行数和客户端断开后仍运行的任务。验证限制高成本请求并发、合并重复计算及快速拒绝过载请求的效果，拒绝仍计失败。</p>
    <p><b>2　再确定容量。</b> 在空闲专机上增加 1、2、5 用户档，按原四档各重复至少 3 次，并用带阅读停顿的访问场景和长时负载验证稳定性。继续记录超时与降压后恢复时间。</p>
    <p><b>3　补足页面体验。</b> 在目标部署环境单独测登录、工作台写入、浏览器首屏渲染与异步解读，另行组织用户试用。本报告未覆盖这些场景。</p>""")


overview()
methods()
details()
resources()
businesses()
stability()
paired()
appendix()
html = ("<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>系统并发性能与稳定性测试报告</title>"
        "<style>"+css+"</style><body>"+''.join(pages).replace("TOTAL", f"{len(pages):02d}")+"</body></html>")
(dest/"系统并发性能与稳定性测试报告.html").write_text(html,encoding="utf8")
