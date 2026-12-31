# 本草行情系统功能黑盒测试

2026-12-27 批次 BB-20261227-01 对应本机工作区基点 1716033，包含工作区尚未提交的改动。计划 160 条，实际执行 129 条接口用例和 30 条浏览器用例，均通过。DAT-10 即真实日更写入未执行。请勿将该结论直接用于其他日期、版本或公网部署。

## 证据复核

解压证据包后打开 `index.html`。用例表与报告中使用的编号可定位截图、接口记录和导出样本。`evidence/api.json` 与 `evidence/ui.json` 按实际操作顺序记录，浏览器时间为 UTC，用例表已换算为北京时间。接口的 digest 是原始响应 SHA-256，公开 JSON 样本另行排版，字节摘要可能不同。界面 digest 对应原始截图。解压后可按 `SHA256SUMS.txt` 核对归档。

`cases.json` 是正式用例表的数据源。为方便阅读，个别响应摘要改为中文描述，ACC-04 的用户名含空格归为异常输入，原执行记录按一组注册限制统一标为边界。额外的导出和问答核对详见 `evidence/reconciliation.json`。首轮 UI-25 提示词误判的截图及记录在 `pilot`，不重复计数。账号、口令、会话和工作台原始响应不随包保存。

## 按本批次复测

脚本按这次固定数据设计，包含特定日期、品规编号、预期数值和角色状态。沿用本机项目环境、Chrome、web 依赖、本地 Qwen2.5:3b 和已安装 openpyxl 的 Python。请在项目根目录运行。将证据包解压到项目的 `.codex-tmp/blackbox-kit` 下，使 input.json 位于该目录根部。以下命令使用 Windows PowerShell。

1. 准备全新目录。默认校验项目中的 98 个文件。如已更新，可在 snapshot.py 后传入保存旧输入文件的根目录，本机原始受测副本位于 `.codex-tmp/functional-1227`。前端仍使用当前工作树构建，应核对前端哈希是否相同。

```powershell
.\.venv\Scripts\python.exe -B .codex-tmp/blackbox-kit/scripts/snapshot.py
Push-Location web
npm run build -- --outDir ../.codex-tmp/blackbox-retest/web/dist
Pop-Location
```

2. 在两个独立终端分别启动以下服务。各自只监听本机随机端口，分别写出 ai.port 和 offline.port。两项都就绪后再执行测试。服务会在约 30 分钟后退出。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 .codex-tmp/blackbox-retest/serve_test.py ai
.\.venv\Scripts\python.exe -B -X utf8 .codex-tmp/blackbox-retest/serve_test.py offline
```

3. 在第三个终端按顺序执行。仓库中的 `scripts/blackbox_acceptance.py` 和 `web/scripts/blackbox-live.cjs` 亦随包提供。浏览器脚本应由 web 目录内的路径执行以加载项目 Playwright。不要把登录与权限测试指向已有业务工作台。第一次初始化管理员仅用于隔离账号准备。浏览器用例依赖前序注册与角色变更，不能打乱执行顺序。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts/blackbox_acceptance.py .codex-tmp/blackbox-retest
.\.venv\Scripts\python.exe -B -X utf8 .codex-tmp/blackbox-kit/scripts/map_routes.py
node web/scripts/blackbox-live.cjs .codex-tmp/blackbox-retest
python -B -X utf8 .codex-tmp/blackbox-retest/prepare.py
```

4. 以新目录 evidence 内的逐条 status 和失败日志判定结果。prepare.py 只用于核对本批次全通过的快照，遇到失败将停止，不能拿旧结果替代。复测完成或中断后关闭两套服务。

```powershell
New-Item -ItemType File .codex-tmp/blackbox-retest/ai.stop,.codex-tmp/blackbox-retest/offline.stop
```

## 尚需验证的场景

真实采集入库需要允许执行日更的默认环境。DAT-08、DAT-09 只验证隔离库禁用和队列状态。预警功能测试未使用真实人工标签。预测用例验证接口、显示和已发布指标，不能据此评价新目标日的准确度。
