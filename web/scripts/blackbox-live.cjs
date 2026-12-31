// Run from the repository root against a disposable acceptance workspace.
const { chromium } = require('playwright')
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto')
const assert = require('node:assert/strict')
const root = path.resolve(process.argv[2] || '.codex-tmp/functional-1227')
assert.equal(path.basename(path.dirname(root)), '.codex-tmp')
const dest = path.join(root,'evidence/')
const port = Number(fs.readFileSync(path.join(root,'ai.port'),'utf8'))
const base = 'http://127.0.0.1:'+port
const rows = [], errors = []
const save = (file, data) => fs.writeFileSync(dest+file, JSON.stringify(data,null,2))
const M='行情查询', V='可视化分析', P='价格预测', A='异动预警', D='数据挖掘', W='登录注册', L='权限控制', G='数据管理', I='AI问答'
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try {
 const p=await browser.newPage({viewport:{width:1440,height:1000},locale:'zh-CN',acceptDownloads:true})
 p.setDefaultTimeout(7500)
 p.on('pageerror',e=>errors.push([rows.length+1,e.message]))
 const go=route=>p.goto(base+'/'+route,{waitUntil:'networkidle'})
 const button=name=>p.getByRole('button',{name,exact:true})
 const link=name=>p.getByRole('link',{name,exact:true})
 const body=async()=> (await p.locator('body').innerText()).replace(/\s+/g,' ')
 async function has(...texts){
   for(const t of texts) assert.ok((await body()).includes(t),'页面缺少 '+t)
   return texts.join('，')
 }
 async function wait(t,timeout=7500){
   await p.getByText(t,{exact:false}).first().waitFor({timeout})
 }
 async function chart(){
   await p.waitForFunction(()=>[...document.querySelectorAll('canvas')].some(c=>c.clientWidth>150&&c.clientHeight>60&&c.toDataURL().length>6000))
   return '图表已绘制'
 }
 async function run(module,title,step,want,fn,role='访客',kind='正常',level='P0'){
   const id='UI-'+String(rows.length+1).padStart(2,'0')
   const row={id,module,title,step,want,role,kind,level,channel:'浏览器',pre:rows.length?'同一浏览器，按 UI 编号顺序操作':'全新 Chrome 会话，1440 × 1000',at:new Date().toISOString()}
   const start=Date.now(),n=errors.length
   try {
     row.actual=await fn()
     assert.equal(n,errors.length,'页面脚本异常')
     row.status='通过'
   }catch(e){
     row.status='失败'
     row.actual=e.message.split('\n')[0].slice(0,110)
     console.log(id,title,row.actual,(await body()).slice(-230))
   }
   row.ms=Date.now()-start
   row.request=p.url().replace(base,'')
   await p.waitForTimeout(220)
   const shot=await p.screenshot({path:dest+id+'.jpg',quality:81,mask:[p.locator('input[type=password]')]})
   row.digest=crypto.createHash('sha256').update(shot).digest('hex')
   rows.push(row)
   save('ui.json',rows)
   save('chrome.json',{version:browser.version(),errors})
 }
 const price='prices?herb=9&series=47'
 await run(V,'首页涨幅榜','打开首页并查看近 30 日涨幅榜','天麻 75 元，涨幅 7.14%，图表可见',async()=>{
   await go('');await chart();await p.getByText('近30日涨幅榜').first().scrollIntoViewIfNeeded()
   return has('近30日涨幅榜','天麻 75.00 元 +7.14%')
 })
 await run(M,'按品规直达','打开川芎 47 号序列的历史价格','最近报价为 12 月 26 日 13.50 元',async()=>{
   await go(price);await chart()
   return has('实际报价日期 2026年12月26日','13.50 元')
 })
 await run(V,'日月切换','点月度，检查选中状态和重绘','切换至月度并显示趋势图',async()=>{
   await button('月度').click();await p.waitForLoadState('networkidle');await p.waitForTimeout(550)
   assert.equal(await button('月度').getAttribute('aria-pressed'),'true')
   return '月度已选，'+await chart()
 })
 await run(V,'市场比较图','打开川芎四川炕统个的市场对比','同日四市 13.50、13.50、13、14，价差 1 元',async()=>{
   await go('comparison?herb=9&origin=8&specification=23');await chart()
   return has('安国药市 13.50','亳州药市 13.50','荷花池药市 13.00','玉林药市 14.00','共同日期 2026年12月26日','价差 1.00')
 })
 const data='data?herb=9&series=47'
 await run(M,'明细下载','在川芎明细点击导出电子表格','浏览器下载非空 XLSX 文件',async()=>{
   await go(data)
   const [d]=await Promise.all([p.waitForEvent('download'),link('导出电子表格').click()])
   const buf=fs.readFileSync(await d.path());assert.equal(buf.slice(0,2).toString(),'PK');assert.ok(buf.length>1000)
   await d.saveAs(dest+'UI-05.xlsx')
   return '下载工作簿 '+buf.length+' 字节'
 })
 const date=async (i,value)=>{await p.locator('[type=date]').nth(i).fill(value);await p.locator('[type=date]').nth(i).blur()}
 await run(M,'倒置日期拦截','结束日期设为 12 月 2 日，开始日期设为次日','提示日期倒置且不显示下载链接',async()=>{
   await date(1,'2026-12-02');await date(0,'2026-12-03');await wait('开始日期不能晚于结束日期')
   assert.equal(await link('导出电子表格').count(),0);return '已隐藏下载入口，'+await has('开始日期不能晚于结束日期')
 },'访客','异常')
 const source=s=>p.getByLabel('数据来源',{exact:true}).selectOption(s)
 await run(M,'康美月度原报','重新进入明细，选择康美中药网及月度原报','显示月度报价并注明未指定市场',async()=>{
   await go(data);await source('kmzyw');await p.getByLabel('报价频率').selectOption('monthly')
   await wait('来源月度原报');return has('康美中药网 ·','来源月度原报 · 未指定市场','区间末次报价')
 })
 await run(M,'药通来源切换','切换至药通网','展示药通报价，移除康美月度提示',async()=>{
   await source('yt1998');await wait('药通网 ·');await wait('区间末次报价')
   assert.ok(!(await body()).includes('来源月度原报'));return has('药通网 ·','区间末次报价')
 })
 await run(P,'周度预测及风险提示','进入川芎周度预测','目标日 12 月 27 日，预测 13.50，提示误差高于基线',async()=>{
   await go('prediction?herb=9');await chart()
   return has('2026-12-27','13.50 元','6645','模型误差高于最近值基线')
 })
 await run(P,'两阶段月预测','打开月度研究默认品规','白芍第 2、3 个月待验证，列出两阶段依据',async()=>{
   await go('research');return has('白芍 · 月均价','2027-01','2027-02','待验证','变价分数','采用 LSTM')
 })
 await run(V,'行业指数时间轴','进入行业指数，切换全部月份，展开月报','82 期，2020-09 标缺报，列示发布日期',async()=>{
   await link('行业指数').click();await p.getByLabel('指数区间').selectOption('0');await chart()
   await p.locator('summary').filter({hasText:'逐月查看'}).click()
   assert.equal(await p.locator('tbody tr').count(),83);return has('82 期月报','发布日期','2020-09 缺报')
 })
 for(const [name,keys] of [['特征重要性',['随机森林','扩展产区因素']],['模型对比',['不同预测步长','同样本对比']],['经典回测',['发布后跟踪','波动特征分析']]]){
   await run(P,name,'选择月度研究中的'+name,'显示'+keys.join('和'),async()=>{
     await link(name).click();await wait(keys[0]);return has(...keys)
   })
 }
 await run(A,'异动图与事件联动','进入天麻 109 号序列，选择 12 月 8 日事件','图上有标记，表中选中涨 7.14% 的 IQR 事件',async()=>{
   await go('anomalies?herb=25&series=109');await p.locator('button[data-event="2026-12-08"]').click()
   assert.ok(await p.locator('svg[aria-label*="真实日价格"] circle').count()>0)
   const t=(await p.locator('tr.selected').innerText()).replace(/\s+/g,' ')
   assert.match(t,/12-08.*70.*75.*7.14%.*IQR/);return t
 })
 await run(A,'导出异动明细','点击效果评价的明细 CSV','下载文件包含 12 月 8 日、7.14 和 IQR',async()=>{
   const [d]=await Promise.all([p.waitForEvent('download'),button('明细 CSV').click()])
   await d.saveAs(dest+'UI-16.csv');const t=fs.readFileSync(dest+'UI-16.csv','utf8')
   for(const v of ['2026-12-08','7.14','IQR'])assert.ok(t.includes(v),'缺 '+v)
   return '已下载，包含 2026-12-08、7.14、IQR'
 })
 await run(A,'盲审材料入口','展开人工标注实验，下载 A 表','获得独立盲审 HTML，保留 B 表与 F1 入口',async()=>{
   await p.getByText('人工标注实验与预警指标').click()
   const [d]=await Promise.all([p.waitForEvent('download'),link('下载盲审 A').click()])
   assert.ok(fs.statSync(await d.path()).size>1500);assert.match(d.suggestedFilename(),/盲审A.html/)
   return d.suggestedFilename()+'，'+await has('下载盲审 B','计算 F1')
 })
 await run(D,'相关系数翻页','进入关联分析，点击下一页','发现期 57 个月，检查期 23 个月，进入第 2 页',async()=>{
   await go('mining');await button('下一页').click();return has('57 个共同月份','23 个共同月份','第 2 / 13 页')
 })
 await run(D,'限定单味药材','选择川芎并检查相关系数分页','仅有 27 对，不再分页，行内均含川芎',async()=>{
   await p.getByLabel('筛选药材').selectOption({label:'川芎'})
   const items=await p.locator('table:visible').last().locator('tbody tr').allInnerTexts()
   assert.equal(items.length,27);assert.ok(items.every(x=>x.includes('川芎')))
   assert.equal(await button('下一页').count(),0);return '27 行均含川芎，无下一页'
 })
 await run(I,'输入问题查看排行','在问答页提交“近30天涨幅前五名”','显示天麻、7.14% 及可见图表',async()=>{
   await go('assistant');await p.getByLabel('行情问题').fill('近30天涨幅前五名');await button('提问').click()
   await wait('7.14',50000);await chart();return has('天麻','7.14%','2026-12-26')
 })
 const suffix=crypto.randomBytes(4).toString('hex'),name='用户'+suffix,admin='管理'+suffix
 const password=crypto.randomBytes(12).toString('hex')
 async function sign(who,pwd=password,register=false){
   await go('workspace')
   if(register)await button('注册新账号').click()
   await p.locator('input[autocomplete=username]').fill(who)
   await p.locator('input[type=password]').first().fill(pwd)
   await button(register?'注册并登录':'登录').click()
 }
 async function out(){await button('退出').click();await wait('登录本草行情')}
 await run(W,'注册后进入工作台','切换注册，输入新账号及随机 24 位密码','进入普通用户工作台',async()=>{
   await sign(name,password,true);await wait('我的关注');return has('普通用户','我的关注','退出')
 })
 await run(L,'普通账号操作范围','检查普通账号可用操作','有保存关注，无角色分配、字典编辑和简报生成',async()=>{
   for(const s of ['账号与权限','保存字典备注','生成简报预览'])assert.ok(!(await body()).includes(s))
   return '已隐藏三项管理操作，'+await has('保存关注')
 },'普通用户')
 await run(A,'保存关注及持久化','选择天麻 109，设为 7%，保存并刷新页面','重新载入后保留 1 项关注和 7% 阈值',async()=>{
   await p.locator('form select').first().selectOption('109');await p.locator('input[type=number]').fill('7')
   await button('保存关注').click();await wait('取消关注');await p.reload({waitUntil:'networkidle'})
   return has('我的关注 · 1','7%')
 },'普通用户')
 await run(W,'退出后重载','点击退出后重新加载','显示登录页，隐藏私人关注清单',async()=>{
   await out();await go('workspace');assert.ok(!(await body()).includes('我的关注'));return has('登录本草行情','注册新账号')
 },'普通用户')
 await run(W,'错误密码提示','使用新账号和错误密码尝试登录','显示错误消息，仍处于登录页',async()=>{
   await sign(name,password+'x')
   await wait('账号或密码有误')
   return has('账号或密码有误','登录本草行情')
 },'访客','异常')
 await run(W,'再次登录','使用正确密码登录','恢复原有个人关注',async()=>{
   await sign(name);await wait('我的关注');return has('我的关注 · 1','7%')
 })
 const grant=async role=>{
   const row=p.locator('.line').filter({has:p.getByText(name,{exact:true})}).first()
   await row.getByLabel('分配角色').selectOption(role)
   const r=p.waitForResponse(r=>r.url().includes('/workspace/users/'))
   await row.getByText('保存权限').click();assert.equal((await r).status(),200)
   await p.reload({waitUntil:'networkidle'});assert.equal(await row.getByLabel('分配角色').inputValue(),role)
 }
 await run(L,'管理账号分配角色','退出，以隔离管理员进入账号与权限，将测试用户改为数据管理员并重载','保存后角色为 data，可查操作记录',async()=>{
   await out();await sign(admin,password,true);await wait('我的关注')
   require('node:child_process').execFileSync(path.resolve('.venv/Scripts/python.exe'),['-B','-X','utf8','scripts/serve_live_api.py','--workspace',path.join(root,'data/isolated_ai'),'--grant-admin',admin],{cwd:root,windowsHide:true})
   await sign(admin);await wait('账号与权限');await grant('data')
   await p.locator('summary').filter({hasText:'最近操作记录'}).click()
   return '重载后角色 data，'+await has('账号与权限','最近操作记录')
 },'系统管理员')
 await run(G,'质量面板和品规维护','用已授权账号登录，查看质量统计及字典入口','显示数据质量和字典维护，隐藏账号授权和采集',async()=>{
   await out();await sign(name);await wait('数据质量');assert.ok(!/账号与权限|执行每日更新/.test(await body()))
   return has('数据质量','品规字典与关注','保存字典备注','上次采集')
 },'数据管理员')
 await run(L,'分析人员权限生效','管理员将同一账号改为分析人员，重新登录并展开首条复核','显示复核表单及简报预览入口，不再有字典权限',async()=>{
   await out();await sign(admin);await grant('analyst');await out();await sign(name)
   await button('复核').first().click()
   assert.ok(!(await body()).includes('保存字典备注'));return has('分析人员','公开复核意见','生成简报预览')
 },'分析人员')
 await run(V,'窄屏趋势图','退出，设置 390 × 844，访问川芎价格页','价格与图表可见，页面整体无横向溢出',async()=>{
   await out();await p.setViewportSize({width:390,height:844});await go(price);await chart()
   const width=await p.evaluate(()=>document.documentElement.scrollWidth)
   assert.equal(width,390);return '宽度 '+width+'，图表已绘制，'+await has('13.50 元')
 },'访客','边界','P1')
 console.log(browser.version(), rows.length,'failed',rows.filter(r=>r.status!=='通过').map(r=>r.id),errors)
 if(rows.some(r=>r.status==='失败'))process.exitCode=1
 }finally{await browser.close()}
})()
