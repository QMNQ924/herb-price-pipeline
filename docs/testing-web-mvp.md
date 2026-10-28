# Web MVP 测试与验收

## 1. 证据边界

本文把证据分为两类：

- “本机已证明”以对应日期、源码提交和实际结果为限；自动化命令的退出码与业务检查结果分别记录；
- “目标服务器待证明”必须在装有 Docker、连接真实 MySQL 的目标服务器重新执行，不能由静态检查或模拟数据推断。

2026-10-21 的历史本机验证覆盖代码提交 `55dadf7`。该提交已经包含公开目录一致性、停用药材访问边界、真实导入药材代码与公开目录的兼容处理、重复导入时的目录身份保持、用户端两位价格格式、生产依赖锁及其 Docker 缓存层优化、当时的 `master` 合并结果和此前全部 MVP 功能。第 2 节保留该次六药验收原始数量；九药、十二药与十七药段落保留各批历史事实，最新三十药结果单列。部署时仍须把实际 `git rev-parse HEAD` 记录到第 7 节模板中。

### 2026-10-29 最新三十药验收

公开目录源码提交为 `0db4a4350888af951f8b33b5724816dddf608004`。原十七项逐字段保持，按白芷、牛膝、山药、山茱萸、泽泻、牡丹皮、玄参、天麻、砂仁、酸枣仁、枸杞子、红花、杜仲追加至第 18–30 项，代表序列按安国、亳州、荷花池、玉林优先级及序列 ID 选择。来源仍为中药材天地网行情页对应的 `POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice`。身份与缺口见[本批覆盖记录](data/2026-10-29-thirty-herb-coverage.json)，正式 run、CSV 与质量报告 SHA-256 见[运行台账](data/2026-10-29-thirty-herb-runs.json)，自动化、导入、API 和浏览器结果见[三十药验证 JSON](data/2026-10-29-thirty-herb-local-verification.json)。

本批十三药合计 51 个系列、122,932 行；牡丹皮为 3 系列，其余每味 4 系列。48 个系列有 `2020-01-01` 至 `2026-10-29` 的 2,493 个实际报价日，均缺 `2023-01-04`；山茱萸荷花池另缺 `2023-03-10` 至 `2023-03-12`，共 2,490 行。牛膝安国仅从 `2025-08-29` 起 427 行、亳州仅从 `2025-11-13` 起 351 行，均无内部缺日；安国变价 8 次，亳州零变价。请求范围 2020–2026 不代表这两条系列实际取得完整历史。缺失原样保留，禁止将 CSV 行数或同价平台直接当作预测就绪证据。逐系列变价、最长同价平台与缺口明细保留在本地[正式审计](../.superpowers/thirty-herb/formal-audit.json)。

牡丹皮荷花池没有取得可用规格，未配置；砂仁和酸枣仁本轮均为进口规格。山药、山茱萸安国代表系列各自没有同产地同规格跨市场组合，显示真实空态；牛膝、牡丹皮、天麻各为两市，枸杞子三市，其余新增药材四市。未混用不同产地、规格凑成比较。来源未声明重量单位，采集配置 `unit: null`、数据库 `unit_status=unknown`，公开 API、页面与 CSV 仅显示“元”。正式采集采用本地被忽略的 `.superpowers/thirty-herb/run_formal.py`、`run_all_formal.py` 与严格停止包装器，首次 429、401/403、登录或验证码即停；这是本地包装，不能据此称生产客户端的重试策略已更改。本轮收尾未重复请求源站。

目录测试先记录预期的 `17 != 30` 失败；补配置后目录测试 13 项、首页 Vitest 15 项通过。完整自动化针对上述源码提交执行：Python 360 项通过，仅一条上游 `StarletteDeprecationWarning`；Vitest 13 文件、114 项通过；应用、Node 配置、测试三项类型检查退出码均为 0；Vite 构建转换 732 模块；Playwright E2E 全部 4 项通过，含杜仲 30→板蓝根 13→白芍 10→麦冬 8→黄芪 2 切换与首页三十卡片顺序断言。全部依赖、生产依赖两次 npm audit 均为 0 漏洞。使用主仓库 `.venv`、`PYTHONPATH=src`、全新唯一 C 盘 pytest 临时目录以及显式 Node/npm CLI。每条实际命令、退出码、时间与日志路径保存在[命令清单](../.superpowers/thirty-herb/automation/commands.json)，各日志及哈希摘要写入验证 JSON；其中一次误用不存在的聚焦测试文件名而返回退出码 4，随后已按真实测试路径重跑，原失败记录保留。

全新本地 SQLite 通过正式 `import_collection_run` 导入全部三十味已核验批次：30 药、132 系列、315,637 条报价、0 修订。新增十三药在配置前后各重导一次，均新增 0、修订 0，未变行数与各自台账完全一致；再次应用公开配置后代码稳定。真实 TestClient 核验目录顺序、筛选组合、正价格趋势、首页、预测与单位；本批代表系列 2026 年趋势均为 302 点。预测状态为 `preparing`、未启用且 0 个预测点。

实际 Chrome `156.0.8078.75` 无 API mock 连接本地 SQLite/FastAPI/Vite，完成新增十三药 × 五路由 × 1440×1000/375×800 两视口共 130 组业务检查、118 次直接 API/CSV 校验、442 条浏览器 API 响应及 26 次 CSV 下载。页面异常、失败 API 与页面级横向溢出均为 0；所有 CSV 下载字节有 UTF-8 BOM、七列公开中文表头、对应药名和“元”，每份 302 行。26 条附件导航 `net::ERR_ABORTED` 与下载成功并存，下载内容已经单独校验。首轮仅完成 12 组首页检查，杜仲切换后的加载状态晚于固定等待；原始报告、截图、当时脚本和服务日志保留在[首轮制品目录](../.superpowers/thirty-herb/browser-evidence/attempt1/)。仅验证脚本改为等待所选药材文案后重跑，生产源码未改。

第二轮保存 107 张截图，含[三十药桌面首页](../.superpowers/thirty-herb/browser-evidence/thirty-herb-home-desktop.png)、[三十药手机首页](../.superpowers/thirty-herb/browser-evidence/thirty-herb-home-mobile.png)、[山药手机空态](../.superpowers/thirty-herb/browser-evidence/shanyao-comparison-mobile.png)，主代理已目视复核这三张；手机全页图在查看工具中缩得很窄，细小文字同时依靠桌面图和 DOM 断言核对。严格脚本最终仍为退出码 1，[原始浏览器报告](../.superpowers/thirty-herb/browser-evidence/browser-results.json)的 `status=failed` 保留：唯一控制台错误为 Vite `/favicon.ico` 404，触发完成 130 组业务后的零控制台错误断言，不能称整个脚本通过；本轮未扩大范围修复 favicon。

自有 API/Vite 服务使用隐藏窗口启动，进程与日志保存在[生命周期记录](../.superpowers/thirty-herb/automation/service-lifecycle.json)。原 `Get-NetTCPConnection` 被系统拒绝访问，初始与末尾空数组不可作为端口证据，前置查询记为不可用；服务随后成功绑定且 HTTP 返回 200。结束时自有 API 启动器 PID 24508 与 Vite PID 9104 均已退出。另以[独立关闭记录](../.superpowers/thirty-herb/automation/shutdown-verification.json)确认 `netstat` 退出 0、8000/5173 无监听，两端五秒 socket 检查均返回 10061（连接被拒绝）；首轮两秒超时的 10035 结果保留且未当作关闭证据。主代理也独立复核了相同关闭结果。

SQLite、原始响应、正式审计、自动化日志与截图均保留在 Git 忽略目录，Git 仅跟踪覆盖记录、台账与验证 JSON。以上证据限于本机 SQLite、FastAPI、Vite 和 Chrome，未验证 Docker、MySQL、Nginx、线上部署或服务器性能。

### 2026-10-28 前批十七药验收

公开目录源码提交为 `93893a0be7b02e6229ed77437d45a33d0284a1e8`：原十二项逐字段保持，按板蓝根、连翘、黄芩、桔梗、苍术追加至第 13–17 项，代表序列按安国、亳州、荷花池、玉林优先级及序列 ID 选择。来源仍为中药材天地网行情页对应的 `POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice`，身份与覆盖见[本批覆盖记录](data/2026-10-28-next-five-herb-coverage.json)，正式 run、CSV 和质量报告哈希见[运行台账](data/2026-10-28-next-five-herb-runs.json)，导入与浏览器结果见[十七药验证 JSON](data/2026-10-28-next-five-herb-local-verification.json)。来源未声明重量单位，采集配置保留 `unit: null`，公开 API、页面和 CSV 显示“元”，不推断“元/公斤”。

| 药材 | 正式 run_id | 系列 / 价格行 | 逐系列变价次数 | 最长连续同价平台 |
| --- | --- | --- | --- | --- |
| 板蓝根 | `20261028T080220855821Z` | 4 / 9,968 | 38–78 | 295 天 |
| 连翘 | `20261028T080239027089Z` | 4 / 9,968 | 63–107 | 221 天 |
| 黄芩 | `20261028T080256777441Z` | 4 / 9,968 | 36–41 | 472 天 |
| 桔梗 | `20261028T080317445440Z` | 3 / 7,476 | 12–34 | 563 天 |
| 苍术 | `20261028T080331209427Z` | 4 / 9,968 | 23–37 | 457 天 |

合计 19 个系列、47,348 行。每系列有 `2020-01-01` 至 `2026-10-28` 的 2,492 个实际报价日，均缺 `2023-01-04`，没有插值。变价和同价平台来自本地[正式审计](../.superpowers/next-five/formal-audit.json)，长平台意味着这些行数不能直接当作预测就绪证据。桔梗荷花池未取得规格身份一致的系列；安国内蒙去皮统个、亳州安徽带皮统个、玉林安徽去皮统个互不构成同口径跨市场组合。苍术仅安国、荷花池、玉林的内蒙光统个三市可比，亳州“较广”不混入；板蓝根、连翘、黄芩各有四市可比。正式采集使用本地被忽略的 `.superpowers/next-five/run_formal_next.py` 与严格停止包装器，首次 429、401/403、登录或验证码即停；这是本地包装，不代表生产客户端的重试行为已改变。此次收尾未向源站重复请求。

自动化针对上述源码提交执行：目录测试先出现预期的 12≠17 失败，补配置后聚焦后端 37 项、首页 Vitest 15 项、Playwright E2E 4 项通过。全量 Python 测试退出码 0，另以 `--collect-only` 确认 358 项；仅一条上游 `StarletteDeprecationWarning`。Vitest 13 文件、114 项通过；应用、Node 配置、测试三项类型检查退出码均为 0；Vite 构建转换 732 模块；全部依赖和生产依赖两次 npm 审计各为 0 漏洞。实际使用主仓库 `.venv`、`PYTHONPATH=src`、C 盘全新 pytest 临时目录和显式 Node/npm CLI 入口；D 盘临时目录使两项跨盘测试失败，改用 C 盘后全套通过。命令结果来自本任务实际工具输出，未保留独立自动化命令日志，不能当作另有可重放的日志文件。

全新本地 SQLite 通过正式 `import_collection_run` 导入十七药已核验批次，`configure-display` 后为 17 药、81 系列、192,705 条报价、0 条修订。新五药在配置前后各重导一次，均新增 0、修订 0、未变 9,968/9,968/9,968/7,476/9,968，公开代码稳定。真实 TestClient 返回原十二药顺序加新五药；新五药筛选组合为 4/4/4/3/4，各代表序列的 2026 年趋势均 301 点，首页与预测响应核验为“元”、`preparing`、未启用且 0 个预测点。

实际 Chrome `155.0.8059.85` 无 API mock 连接本地 SQLite/FastAPI/Vite。五路由 × 新五药 × 1440×1000/375×800 视口共 50 组业务检查、36 次直接 API 检查、10 次 CSV 点击、174 条浏览器 API 响应；页面异常、失败 API 与页面级横向溢出均为 0。十份 CSV 字节核对均有 UTF-8 BOM、七列公开中文表头、301 行及对应药名和“元”；附件导航被浏览器另记为十条 `net::ERR_ABORTED`，但下载文件校验成功。桔梗两视口显示“暂无同规格跨市场数据”空态；苍术显示三市。浏览器保存 43 张截图，包括[十七药手机首页](../.superpowers/next-five/browser-evidence/seventeen-herb-home-mobile.png)、[桔梗手机空态](../.superpowers/next-five/browser-evidence/jiegeng-comparison-mobile.png)和[苍术手机对比](../.superpowers/next-five/browser-evidence/cangzhu-comparison-mobile.png)，前两张已目视复核。

严格浏览器脚本最终退出码为 1，原始[浏览器报告](../.superpowers/next-five/browser-evidence/browser-results.json)的 `status=failed` 保留：Vite `/favicon.ico` 404 是唯一控制台错误，触发末尾零控制台错误断言；不能称整个脚本通过。本地 8000/5173 端口复核时均未接受连接，SQLite、原始响应、报告与截图仍保留在 Git 忽略目录，仅该验证 JSON 随 Git 保存。这是本地联调证据，未验证 Docker、MySQL、Nginx、线上部署或服务器性能。

### 2026-10-28 前批十二药验收

本批源码提交为 `0c54b77df77c1bfce8143fb8d54b087de9715ede`，新增白芍、黄连、金银花公开目录配置并更新相应测试，原九药展示顺序不变。证据见[四市场覆盖记录](data/2026-10-28-next-three-herb-coverage.json)、[正式运行台账](data/2026-10-28-next-three-herb-runs.json)及[十二药本地验证 JSON](data/2026-10-28-next-three-herb-local-verification.json)。以下 `.superpowers/next-three/` 日志、脚本、SQLite 和截图被 Git 忽略，仅在保留制品的本机可复核；Git 跟踪台账与验证 JSON。

唯一价格来源仍为[中药材天地网 ZYCTD](https://www.zyctd.com/)的[行情页](https://www.zyctd.com/data/price.html)对应 `POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice`。本批 12 个系列逐一核对药材、市场、产地、规格和来源 ID；来源未声明重量单位，配置 `unit: null`，用户端仅显示“元”。

| 药材 | 已验收正式 run_id | 系列 / 价格行 | 各系列实际变价次数 | 最长连续同价平台 |
| --- | --- | --- | --- | --- |
| 白芍 | `20261028T064158609393Z` | 4 / 9,968 | 24–60 | 588 天 |
| 黄连 | `20261028T064245747096Z` | 4 / 9,968 | 57–79 | 252 天 |
| 金银花 | `20261028T064339145450Z` | 4 / 9,968 | 30–49 | 323 天 |

合计 12 个系列、29,904 行。每系列有 `2020-01-01` 至 `2026-10-28` 的 2,492 个报价日，均缺 `2023-01-04`，没有填补。逐系列变价与平台证据见本地[正式审计](../.superpowers/next-three/formal-audit.json)；连续同价平台较长，行数不能代替预测可用性评估。正式运行用主仓库 `.venv` Python、`PYTHONPATH=src` 和被忽略的 `.superpowers/next-three/run_formal_next.py` 调用 `.superpowers/collect_strict.py`，按白芍、黄连、金银花顺序串行采集、批次和系列间留至少 3 秒；首次 429、401/403、登录或验证码响应即停止。此临时包装器没有改变生产客户端，生产客户端仍可能按 `Retry-After` 重试；复采时须明确应用等价停止保护。三药正常 CLI 命令模板见 [README](../README.md#数据采集与入库)。

本批自动化结果均有退出码 0：后端 356 项通过、无失败或跳过（1 条上游 `StarletteDeprecationWarning`）；Vitest 13 个文件、114 项通过；应用、Node 配置和测试三项类型检查通过；Vite 构建转换 732 个模块；Playwright E2E 4 项通过；全部依赖及生产依赖两次 npm 审计均为 0 漏洞。原始记录分别见本地 [`backend-checks.json`](../.superpowers/next-three/backend-checks.json)、[`frontend-checks.json`](../.superpowers/next-three/frontend-checks.json)、[`e2e-checks.json`](../.superpowers/next-three/e2e-checks.json)、[`audit-checks.json`](../.superpowers/next-three/audit-checks.json)。实际后端借主仓库 `.venv` 并设置 `PYTHONPATH=src`，pytest 临时目录在 C 盘；前端用本地 Node 入口及 `C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js`，因全局 npm 包装不可用。未声称安装新依赖或使用正常 npm 包装命令。

全新本地 SQLite 正式导入旧六药、前批三药和本批三药的已核验制品，结果为 12 药、62 系列、145,357 条历史价格、0 条修订。新三药每药首次导入 9,968 条；公开配置前后分别重导，均新增 0、修订 0、未变 9,968，公开代码保持稳定。正式 `configure-display` 使 `config/display.json` 的十二项 `HerbDisplayConfig.public_visible` 生效。真实 TestClient 返回十二项目录；本批每药有 4 个筛选组合、2026 年趋势 301 点、正确首页摘要和“元”单位，预测均为禁用、`preparing`、0 点。

实际 Chrome `155.0.8059.85` 直连本地 SQLite/FastAPI/Vite，无 API mock。`/`、`/prices`、`/comparison`、`/data`、`/prediction` 五路由 × 本批三药 × 1440×1000/375×800 两种视口，30 组业务检查完成，28 次直接 API 检查、106 条浏览器 API 响应，页面异常、API 失败和横向溢出均为 0。对比仅纳入同产地同规格且同日有报价的市场：白芍“安徽/三四级”为安国、亳州两市；黄连“重庆/鸡爪统”为四市；金银花“山东/一级白花”为安国、亳州、玉林三市，荷花池“色青花”不混入。六次实际 CSV 点击下载均核对 UTF-8 BOM、七列公开中文表头、每份 301 行及对应药名和“元”。浏览器将附件导航另记为六条 `net::ERR_ABORTED`，已下载文件的字节校验成功。

严格浏览器脚本最终退出码为 1：Vite 的 `/favicon.ico` 返回 404，产生唯一控制台错误，触发“控制台零错误”断言；原始报告 `status=failed` 如实保留，不能称整个脚本通过。其余业务断言在此之前完成。报告见本地[浏览器明细](../.superpowers/next-three/browser-evidence/browser-results.json)；截图包括[十二药桌面首页](../.superpowers/next-three/browser-evidence/twelve-herb-home-desktop.png)、[十二药手机首页](../.superpowers/next-three/browser-evidence/twelve-herb-home-mobile.png)、[白芍手机趋势](../.superpowers/next-three/browser-evidence/baishao-prices-mobile.png)、[黄连手机数据](../.superpowers/next-three/browser-evidence/huanglian-data-mobile.png)、[金银花手机对比](../.superpowers/next-three/browser-evidence/jinyinhua-comparison-mobile.png)及[金银花手机预测状态](../.superpowers/next-three/browser-evidence/jinyinhua-prediction-mobile.png)。自有 API/Vite 进程已停止，8000/5173 端口无监听；本地 SQLite 保留。此证据尚不能证明 Docker、MySQL、Nginx、线上部署或 2 核 2GB 性能。

### 2026-10-28 前批九药验收

本轮全量源码提交为 `efbd4a2e06872a7343ecdad95f8ffc1f268460c6`，后续提交仅更新文档；文档收尾以 `git diff efbd4a2 -- src web config tests` 核对源码范围未变，不重复执行全套测试。结果依据本地 [Task 6 自动化记录](../.superpowers/task6-validation.json)、[三药正式运行台账](data/2026-10-24-three-herb-runs.json)和[最终本地验证 JSON](data/2026-10-24-three-herb-local-verification.json)。`.superpowers/` 下的日志、脚本与截图被 Git 忽略，只在保留这些制品的本机可用；`docs/data/` 中的台账和验证 JSON 随 Git 保存。

#### 采集来源、批次与数据边界

唯一来源为[中药材天地网 ZYCTD](https://www.zyctd.com/)，不是药通网；[行情页](https://www.zyctd.com/data/price.html)对应实际 `POST https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice`。身份和单系列探测证据见[三药覆盖记录](data/2026-10-24-three-herb-coverage.json)。12 个系列分别核对药材、市场、产地、规格及来源 ID；来源未声明重量单位，配置保留 `unit: null`，API、页面和 CSV 仅显示“元”。

| 药材 | 已验收正式 run_id | 系列数 / 记录数 | 各系列实际变价次数范围 | 最长连续同价平台 |
| --- | --- | --- | --- | --- |
| 丹参 | `20261027T104434994163Z` | 4 / 9,964 | 19–27 | 425 天 |
| 麦冬 | `20261027T104541223360Z` | 4 / 9,964 | 48–99 | 297 天 |
| 川芎 | `20261027T104803727372Z` | 4 / 9,964 | 55–100 | 256 天 |

合计 12 个系列、29,892 条，日期均为 `2020-01-01` 至 `2026-10-27`，每个系列 2,491 条。12 个系列均缺少 `2023-01-04`，保留缺失，不填补。文件名中的 `2026-10-24` 是约定命名，正式采集发生于 2026-10-27，复核发生于 2026-10-28。变价与平台统计来自本地 [Task 4 制品审计](../.superpowers/task4-audit.json)；行数和同价平台不能直接证明预测模型就绪。

正式台账保存完整 `csv_sha256`、`quality_sha256`，本轮复核值如下（每项先 CSV、后质量报告）：

```text
丹参 ca07d64ece26372d452b992ec1ef7fb29ba32e88fc9f070d9277fb7c58d5c9a6
     9e50ff9307bee2b61e58fcd7423f5d1ca1dd5db0cc187c29065adc54a4f3d41e
麦冬 81a2dd5d4f436ba10ca0e4e03d4c1452aa56431a42a4c1a5d1acbb33e12a2954
     46bef5729f5a0dd7548148199315337a76d1efa03c117c7c48b2781707b6fdc6
川芎 7a80dd095ce87f52264150f292a558b4f9bf8b879362ee5836ec68b261a255d1
     38243a09ebb3a17ae56b7227329246bdc9f966dcaa3a78d16f7f24d1251672e9
```

川芎早先批次 `20261027T104619107122Z` 因超时不完整，不予验收；上表为重试后验收批次。原始响应、CSV、质量报告和探测制品继续保留在被忽略的 `data/` 中用于哈希审计；Git 保存台账和哈希，不保存这些原始价格制品。

本轮实际通过被忽略的本地 `.superpowers/collect_strict.py` 包装正式 CLI，串行执行、系列间至少间隔 3 秒；首次 HTTP 429、401/403 或登录、验证码响应即停止，网络传输失败也停止。复现入口示例为主仓库 `.venv` Python 配合 `PYTHONPATH=src` 执行：

```powershell
$env:PYTHONPATH = 'src'
& '..\..\.venv\Scripts\python.exe' .superpowers/collect_strict.py collect --config config/herbs/danshen.json --start-year 2020 --end-year 2026
```

此包装脚本未入 Git，不能视为生产采集器行为已经改变。原生客户端仍可能按 `Retry-After` 重试；后续复采须先确保具备等价的首次受限响应停止规则，README 中的正常 CLI 模板本身不提供该额外保证。

#### 自动化结果与可复现命令

Task 6 实际结果：后端 354 项通过、失败与跳过均为 0；Vitest 13 个文件、114 项通过；应用、Node 配置、测试三项类型检查通过；Vite 转换 732 个模块并构建成功；全部依赖和生产依赖的两次 npm 审计均报告 0 漏洞。后端仅 1 条上游 `StarletteDeprecationWarning`。Playwright 4 项通过引用 Task 5 在同一源码提交的结果，Task 6 未独立重跑，不能计作新一轮 E2E 通过。

本机全局 npm 启动包装损坏，实际直接调用本地 Node 入口；后端借用主仓库 `.venv`，通过 `PYTHONPATH=src` 加载当前工作树，并为跨盘测试使用 `LOCALAPPDATA` 下全新 C 盘临时目录。以下在当前工作树根目录执行，对应实际工具入口；不表示创建了新的虚拟环境或执行了 `npm ci`：

```powershell
$env:PYTHONPATH = 'src'
$baseTemp = Join-Path $env:LOCALAPPDATA ('Temp\herb-task6-pytest-{0}' -f [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $baseTemp | Out-Null
& '..\..\.venv\Scripts\python.exe' -m pytest -q --basetemp $baseTemp
Push-Location web
node node_modules/vitest/vitest.mjs --run
node node_modules/vue-tsc/bin/vue-tsc.js -p tsconfig.json --noEmit
node node_modules/typescript/bin/tsc -p tsconfig.node.json --noEmit
node node_modules/vue-tsc/bin/vue-tsc.js -p tsconfig.test.json --noEmit
node node_modules/vite/bin/vite.js build
# Task 5 使用的 E2E 入口；Task 6 未重跑。
node node_modules/@playwright/test/cli.js test
node 'C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js' audit --audit-level=high
node 'C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js' audit --omit=dev --audit-level=high
Pop-Location
```

#### 真实九药 SQLite、API 与浏览器

正式导入器读取旧六药主仓库 `D:\毕设\herb-price-pipeline`（JSON 标记 `base_checkout`）与新三药当前工作树（`current_worktree`）中的制品，按各输入根目录核验原始文件路径和哈希。SQLite 合计 9 味药、50 个系列、115,453 条价格、0 条修订。新三药首次各新增 9,964 条；公开配置前后各一轮重复导入，每药每轮均 `inserted=0`、`revised=0`、`unchanged=9964`，重新应用展示配置后公开代码保持稳定。

`/api/v1/herbs` 按配置顺序返回党参、黄芪、当归、甘草、白术、茯苓、丹参、麦冬、川芎。新三药各有 4 个真实筛选组合、2026 年趋势各 300 个点；首页返回真实摘要和最新价格（丹参 13.00 元、麦冬 60.00 元、川芎 14.00 元，报价日均为 2026-10-27）。`config/display.json` 九项配置经正式 `configure-display` 应用后通过 `HerbDisplayConfig.public_visible` 公开，已有网页自动显示新药。预测仍为禁用、`preparing`、0 个点，页面显示“预测模型正在准备中”。

实际 Google Chrome `155.0.8059.85` 连接真实 SQLite/FastAPI/Vite，无 API mock；`/`、`/prices`、`/comparison`、`/data`、`/prediction` 五路由 × 三药 × 1440×1000 与 375×800 两种视口，共 30 组业务检查通过。另有 28 次 API 校验、110 条浏览器 API 响应，API 失败、页面异常、页面横向溢出均为 0。丹参同山东产地、统个规格可比较安国、亳州、玉林三市；荷花池产地为“较广”，不混入该比较。麦冬、川芎各可比较四市。六次实际 CSV 下载均为 UTF-8 BOM、七列公开中文表头、每份 300 行，药名和“元”正确；附件导航产生的 `net::ERR_ABORTED` 不影响已完成并核对字节的下载事件。

业务检查通过并附一项非业务资源告警：`/favicon.ico` 返回 404，产生 1 条控制台错误，导致严格冒烟脚本最终“控制台零错误”断言失败，退出码为 1。因此不能称所有脚本成功。原始失败报告与复核结论均保留在[最终验证 JSON](data/2026-10-24-three-herb-local-verification.json)及本地[浏览器明细](../.superpowers/browser-evidence/browser-results.json)。可用截图包括[九药桌面首页](../.superpowers/browser-evidence/nine-herb-home-desktop.png)、[九药手机首页](../.superpowers/browser-evidence/nine-herb-home-mobile.png)、[丹参手机趋势](../.superpowers/browser-evidence/danshen-prices-mobile.png)、[麦冬手机对比](../.superpowers/browser-evidence/maidong-comparison-mobile.png)、[川芎手机预测状态](../.superpowers/browser-evidence/chuanxiong-prediction-mobile.png)。

验收后 API 8000 与 Vite 5173 均已停止，端口无剩余监听，忽略目录内 SQLite 保留待最终复核。这些证据限于本机 SQLite 和开发服务，不能推断 Docker 镜像、真实 MySQL、Nginx、线上部署或 2 核 2GB 性能已经验收；目标服务器仍须执行第 4–7 节。

## 2. 2026-10-21 本机历史验收（六药）

### Python 全量测试

为避免 Windows 跨盘临时目录干扰，每次运行都在本机 `LOCALAPPDATA` 下生成一个新的 `--basetemp`。当前机器该目录位于 C 盘，GUID 后缀使命令可以重复执行而不复用旧目录：

```powershell
$baseTemp = Join-Path $env:LOCALAPPDATA (
  'Temp\herb-price-mvp-{0}' -f [guid]::NewGuid().ToString('N')
)
New-Item -ItemType Directory -Path $baseTemp | Out-Null
$env:PYTHONPATH = 'src'
python -m pytest --basetemp $baseTemp
```

最终一轮使用全新虚拟环境 `C:\Users\Administrator\AppData\Local\Temp\codex-herb-lock-venv-20261021`，先以 `requirements.lock` 约束安装 `.[dev]`，再执行 `pip check` 和全量测试。`pip check` 报告 `No broken requirements found`；测试退出码为 0，共 351 项通过，仅出现一条上游 Starlette/httpx 弃用警告。测试临时文件位于 `LOCALAPPDATA` 下的独立目录，并通过 `PYTHONPATH=src` 明确加载当前工作树源码，不受 Windows 中文路径、已安装旧副本或跨盘临时目录影响。

另外使用 pip 的 Linux 平台参数实际下载并校验了 Python 3.13 对应的 `uvloop==0.23.0` 与 `cryptography==46.0.7` manylinux 轮子。该证据证明锁定版本存在兼容制品，但仍不等于 Docker 镜像已经实际构建。

### 前端组件测试

```powershell
cd web
npm run test -- --run
```

结果：退出码 0，13 个测试文件、114 项测试通过。

### 类型检查与生产构建

```powershell
npm run build
```

结果：退出码 0，TypeScript/Vue 类型检查通过，Vite 成功转换 732 个模块并生成 `dist/`。

### 浏览器流程

```powershell
npm run test:e2e
```

结果：退出码 0，4 项 Playwright 流程通过，覆盖：

1. 切换药材、查看月均价格、进入同条件明细、翻页，并验证分页请求保留日期筛选；同一流程还验证 CSV 真实下载、文件名、UTF-8 BOM、七列公开表头和当前筛选参数；
2. 仅一个同产地同规格市场时不请求伪多市场趋势；
3. 无共同日期时展示真实空态，预测未启用时不显示虚假结果；
4. 375 像素宽度下依次访问行情总览、历史价格、市场对比、数据明细和价格预测五个公开页面，全部没有页面级横向溢出。

### 依赖审计

```powershell
npm audit --audit-level=high
npm audit --omit=dev --audit-level=high
```

结果：两条命令均退出码 0，分别报告 `found 0 vulnerabilities`。

### 六种药材真实批次本地联调

为验证测试夹具之外的真实链路，本机只读使用现有六种药材已核验采集批次，通过正式 `import_collection_run` 导入临时 SQLite 数据库，再执行正式 `config/display.json`、启动实际 FastAPI 与 Vue 开发服务。六个批次合计导入 85,561 条历史价格、38 个价格序列；临时数据库与服务在验收后删除，不修改正式 MySQL。

真实联调发现并修复了此前分层测试未覆盖的目录身份问题：入库器生成的哈希型内部药材代码与首页配置使用的公开代码不一致。现在配置过程只会把能够通过名称哈希校验、且主序列编码与目标公开药材编码一致的自动生成代码转换为公开代码；普通缺失代码、跨药材代表序列和公开代码互换均会在同一事务中拒绝并回滚。公开代码生效后再次导入同一价格序列会按原有序列维度名称复用药材，不会生成重复药材；若药材、市场、产地或规格身份实际变化，导入仍会拒绝。

修复后验证结果：

- `/api/v1/herbs` 按配置顺序返回党参、黄芪、当归、甘草、白术、茯苓六项，公开代码分别为 `dangshen`、`huangqi`、`danggui`、`gancao`、`baizhu`、`fuling`；
- 六种药材的代表序列均返回真实最新日期、价格、筛选组合与近月趋势，其中近月趋势各有 30 或 31 个点；
- 价格单位统一为“元”，用户端统一显示两位小数，接口与 CSV 仍保留四位精度；
- 预测状态返回“预测模型正在准备中”，没有生成预测数值；
- CSV 返回 `text/csv`、下载文件名、UTF-8 BOM 和“日期、药材、市场、产地、规格、价格、价格单位”七列中文表头；
- 实际浏览器逐页检查 `/`、`/prices`、`/comparison`、`/prediction`、`/data`，导航与用户可见内容均为中文，首页预测主卡醒目，首页只有趋势卡内一组时间筛选。

该联调证明当前代码能读取现有真实采集制品并贯通导入、API 和浏览器页面，但数据库使用的是临时 SQLite，仍不能替代目标服务器上的 MySQL 8.4、Docker Compose 和资源验收。

### 部署配置单元测试

```powershell
cd ..
$env:PYTHONPATH = 'src'
python -m pytest tests/test_compose_config.py -q
```

结果：退出码 0，13 项测试通过。测试静态验证：

- MySQL 版本固定、3306 仅回环绑定、持久卷和健康检查存在；
- 密码只能来自环境变量；
- API 不映射宿主机端口，Nginx 是唯一公开 HTTP 入口；
- API 等待 MySQL 健康，Nginx 等待 API 健康；
- Nginx 保留 `/api` 路径、支持单页回退、压缩、静态缓存、API 不缓存和限流；
- `UVICORN_WORKERS` 默认值与覆盖项存在；
- 运行时镜像使用精确版本，`.dockerignore` 排除 `.env` 变体；
- Docker 先按 `requirements.lock` 安装完整生产依赖，再以无依赖解析方式安装项目，使业务源码变更不会使依赖层缓存失效；锁文件测试会解析并校验完整依赖集合、精确版本、平台条件和 PyMySQL 的 RSA 认证支持。

这些测试验证的是配置文本约束，不等于 Docker 实际解析或容器实际启动。

## 3. 本机未证明

2026-10-21 历史环境检查结果为（最新三十药联调同样未执行 Docker/MySQL/Nginx 部署验收）：

```text
DOCKER_COMMAND=missing
DOT_ENV_EXISTS=False
MYSQL_3306_LISTENERS=0
```

因此以下事项尚未在本机证明：

- `docker compose --env-file .env config --quiet`；
- API/Nginx 镜像实际构建；
- 容器内 `nginx -t`；
- MySQL、API、Nginx 三个服务的真实健康状态；
- Alembic 和 `configure-display` 对真实 MySQL 的执行结果；
- `/api/v1/herbs` 从真实服务器数据库返回三十种药材；
- 页面通过 Nginx 读取真实价格；
- 容器重启后的数据持久性；
- 真实 CSV 在常用表格软件中的中文显示；
- 2 核 2GB 服务器上的内存、吞吐、响应时间和最终 worker 数。

不得把上述事项写成“已通过”。

## 4. 目标服务器自动化命令

以下命令在完成[部署手册](deployment-web-mvp.md)的备份、迁移和配置步骤后执行。

### 4.1 配置、构建与语法

```bash
docker compose --env-file .env config --quiet
COMPOSE_PARALLEL_LIMIT=1 docker compose --env-file .env build app api nginx
docker compose --env-file .env run --rm --no-deps nginx nginx -t
```

三条命令都必须退出码为 0。`nginx -t` 必须明确报告配置语法有效。

### 4.2 服务健康与真实三十药材

```bash
docker compose --env-file .env up -d mysql api nginx
docker compose --env-file .env ps
curl -fsS http://127.0.0.1/healthz
curl -fsS http://127.0.0.1/api/v1/health
curl -fsS http://127.0.0.1/api/v1/herbs -o /tmp/herbs.json
jq -e '
  length == 30 and
  ([.[].name] == ["党参","黄芪","当归","甘草","白术","茯苓","丹参","麦冬","川芎","白芍","黄连","金银花","板蓝根","连翘","黄芩","桔梗","苍术","白芷","牛膝","山药","山茱萸","泽泻","牡丹皮","玄参","天麻","砂仁","酸枣仁","枸杞子","红花","杜仲"])
' /tmp/herbs.json
```

`docker compose ps` 中 `mysql`、`api`、`nginx` 必须均为 `healthy`，`app` 不常驻。

继续为三十个返回项逐个调用筛选接口，并从每种药材的 `primary_series_id` 调用摘要与趋势接口。至少确认每种药材有真实报价日期和价格；不能只检查数组长度。

### 4.3 单页路由刷新与 API 代理

```bash
for path in / /prices /comparison /data /prediction; do
  code="$(curl -sS -o /tmp/page.html -w '%{http_code}' "http://127.0.0.1${path}")"
  test "$code" = "200" || exit 1
  grep -q '<div id="app"></div>' /tmp/page.html || exit 1
done

curl -fsS http://127.0.0.1/api/v1/health | grep -q '服务运行正常'
```

这证明 Nginx 能回退到 Vue 入口并保留 `/api/v1` 路径。

### 4.4 响应头与缓存策略

API 不得缓存：

```bash
curl -sS -D - -o /dev/null http://127.0.0.1/api/v1/health
```

响应头应包含 `Cache-Control: no-store`。

HTML 不得长期缓存：

```bash
curl -sS -D - -o /dev/null http://127.0.0.1/index.html
```

应包含 `Cache-Control: no-store, no-cache, must-revalidate`。

抽取一个实际构建的静态资源并验证长期不可变缓存：

```bash
asset="$(curl -fsS http://127.0.0.1/ | sed -n 's/.*src="\([^"]*\.js\)".*/\1/p' | head -n 1)"
test -n "$asset"
curl -sS -D - -o /dev/null "http://127.0.0.1${asset}"
```

应包含 `Cache-Control: public, immutable` 和长期 `Expires`。

### 4.5 基础限流

限流检查会制造瞬时并发，只在维护窗口或隔离验收环境执行：

```bash
seq 1 80 | xargs -P 40 -I{} \
  curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/api/v1/health \
  | sort | uniq -c
```

应同时观察到正常响应和 `429`；随后确认正常单次请求可以恢复。若反向代理前还有 CDN 或负载均衡，应记录实际客户端 IP 传递策略再解释结果。

### 4.6 CSV

从 `/api/v1/herbs` 选择一条真实 `primary_series_id` 替换 `<series_id>`：

```bash
curl -fsS -D /tmp/prices.headers \
  -o /tmp/prices.csv \
  'http://127.0.0.1/api/v1/exports/prices.csv?series_id=<series_id>'
grep -i '^content-type: text/csv' /tmp/prices.headers
grep -i '^content-disposition: attachment;' /tmp/prices.headers
test "$(xxd -p -l 3 /tmp/prices.csv)" = "efbbbf"
head -n 2 /tmp/prices.csv
```

在实际答辩使用的表格软件中打开文件，确认中文、列顺序和“元”显示正常。还要用日期范围导出并与明细页当前筛选逐行抽查。

### 4.7 数据持久性

在允许短暂停机的验收窗口记录一条药材摘要，重启 MySQL 后再次读取：

```bash
curl -fsS 'http://127.0.0.1/api/v1/prices/summary?series_id=<series_id>' \
  -o /tmp/summary.before.json
docker compose --env-file .env restart mysql
docker compose --env-file .env ps
curl --retry 12 --retry-all-errors --retry-delay 5 -fsS \
  'http://127.0.0.1/api/v1/prices/summary?series_id=<series_id>' \
  -o /tmp/summary.after.json
cmp /tmp/summary.before.json /tmp/summary.after.json
```

重启期间 API 可能短暂返回 503；最终三个常驻服务必须恢复健康，摘要内容必须一致。

### 4.8 目标机完整测试

源代码级测试应在装有 Python 3.11+、Node.js 22 和开发依赖的构建机或 CI 执行：

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
cd web
npm ci
npx playwright install --with-deps chromium
npm run test -- --run
npm run build
npm run test:e2e
```

干净 Linux/CI 必须先安装 Playwright Chromium 及系统依赖，除非基础镜像已经明确预装并记录版本。`playwright.config.ts` 在当前 Windows 本机可回退使用固定路径的系统 Chrome；该行为不是 Linux/CI 的浏览器前提，也不能替代上述安装。生产 `app` 镜像不包含测试文件或开发依赖，不能把它当作 Python 测试镜像。无论使用目标机还是 CI，都必须记录提交 SHA、锁文件和命令输出，不能用别的提交结果替代。

## 5. 2 核 2GB 资源验收

默认以 `UVICORN_WORKERS=2` 启动，先记录空闲和常用操作后的资源：

```bash
free -h
docker stats --no-stream
docker compose --env-file .env logs --since=10m api mysql nginx
```

连续执行首页切换、趋势、市场比较、分页和 CSV 导出后再次记录。重点检查：

- API、MySQL 是否出现 OOM、重启或连接失败；
- Swap 是否持续大量换入换出；
- 常用查询是否出现明显等待；
- 磁盘与日志是否异常增长。

若内存持续紧张，将 `UVICORN_WORKERS=1` 后重建 API 容器，重做相同验收并比较。最终结论应写入服务器验收记录，本文不预设结果。后续论文性能结论应使用 JMeter 或等价工具记录并发量、响应时间、错误率和测试持续时间。

## 6. 人工业务验收清单

每项记录“通过/不通过、时间、浏览器、药材/筛选条件、截图或响应证据”。

1. 三十种药材均按公开配置顺序展示并可切换，原十七味及新增白芷、牛膝、山药、山茱萸、泽泻、牡丹皮、玄参、天麻、砂仁、酸枣仁、枸杞子、红花、杜仲能从真实数据库显示对应的报价日期和价格；
2. 药材、市场、产地、规格、日期筛选只允许真实组合，日度与月度结果可切换；
3. 最高价、最低价、均价、区间涨跌、7 日和 30 日涨跌符合接口口径，缺少基准时显示“暂无足够历史数据”而不是 0%；
4. 市场对比只包含同药材、同产地、同规格和共同报价日期，不混用不同规格或不同日期；
5. 用户端不出现记录数、序列数、采集状态、质量状态、批次、路径、哈希或内部主键；
6. 所有用户可见导航、按钮、标题、图例、提示和空状态使用中文，不出现英文标签；
7. 价格只显示“元”，不出现“元/公斤”等重量单位；
8. 首页只有趋势图内的 1 月、3 月、1 年、全部时间选择，它不改变固定 7 日、30 日指标；
9. CSV 与当前筛选和日期范围一致，只有日期、药材、市场、产地、规格、价格、价格单位七列，中文显示正常；
10. 首页价格预测卡在首屏醒目，未启用时显示“预测模型正在准备中”，页面不出现伪造预测值、曲线或区间；
11. 桌面与手机宽度的五个页面均可操作、无页面级横向溢出，直接刷新 `/prices`、`/comparison`、`/data`、`/prediction` 不返回 404。

## 7. 目标服务器证据记录模板

```text
日期与时区：
提交 SHA：
Docker / Compose 版本：
docker compose config：
镜像构建：
nginx -t：
Alembic 版本：
configure-display：
mysql/api/nginx 健康状态：
三十种药材及每种真实报价证据（含白芷至杜仲新增十三味）：
页面路由刷新：
响应头：
限流：
CSV/BOM/表格软件：
持久性重启：
2 核 2GB 资源快照：
UVICORN_WORKERS 最终值与理由：
人工验收 1–11：
遗留问题与负责人：
```
