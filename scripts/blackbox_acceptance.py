"""Functional acceptance against the isolated copy only. Run with project Python."""
from pathlib import Path
import csv, io, json, hashlib, os, secrets, subprocess, sys, time, zipfile
from datetime import datetime, timedelta, date
from collections import Counter
from xml.etree import ElementTree as ET
import httpx

root=Path(sys.argv[1]).resolve()
assert root.parent.name=='.codex-tmp' and (root/'input.json').exists()
evidence=root/'evidence'
evidence.mkdir(exist_ok=True)
def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')
def client(mode='ai',header=True):
    port=int((root/(mode+'.port')).read_text())
    return httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1/', trust_env=False,
                        headers={'X-Herb-Client':'web'} if header else {},timeout=70)
public=client()
plain=client(header=False)
offline=client('offline')
password=secrets.token_urlsafe(16)
suffix=secrets.token_hex(3)
actors={r:client() for r in ('普通用户','另一用户','分析人员','数据管理员','系统管理员')}
creds={k:{'name':'验'+str(i)+suffix,'password':password} for i,k in enumerate(actors)}
role='访客'
cases=[]
def save():
    (evidence/'api.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2),encoding='utf8')
def check(title,path,want,test=lambda j:True,detail=None,*,body=None,code=200,user=None,pre=None,priority='P1',kind=None,step=None):
    person=user or role
    c=actors.get(person,public) if isinstance(person,str) else person
    who=person if isinstance(person,str) else '访客'
    id=prefix+'-'+f'{1+sum(t["module"]==module for t in cases):02d}'
    method='GET' if body is None else 'POST'
    req=method+' /api/v1/'+path
    row=dict(id=id,module=module,level=priority,kind=kind or ('异常' if code>=400 else '正常'),channel='接口',
             role=who,title=title,pre=pre or ('公开服务可访问' if who=='访客' else who+'已登录'),
             step=step or req,want=f'HTTP {code}，'+want,at=now(),request=req)
    rec={}
    t=time.monotonic()
    j={}
    try:
        resp=c.request(method,path,**({'json':body} if body is not None else {}))
        row['ms']=round((time.monotonic()-t)*1000)
        row['code']=resp.status_code
        row['digest']=hashlib.sha256(resp.content).hexdigest()
        j=resp.json() if 'json' in resp.headers.get('content-type','') else resp.content
        passed=resp.status_code==code and bool(test(j))
        if resp.status_code>=400:
            note=j.get('detail') or j.get('error',{}).get('message')
        elif detail: note=detail(j)
        elif isinstance(j,dict) and j.get("ok"): note="操作成功，ok=true"
        else: note=str(j)[:90]
        row['actual']=f'{resp.status_code}，{str(note)[:116]}'
        row['status']='通过' if passed else '失败'
        if isinstance(j,(dict,list)) and not path.startswith("workspace") and resp.status_code==200:
            (evidence/(id+'.json')).write_text(json.dumps(j,ensure_ascii=False),encoding='utf8')
        elif isinstance(j,bytes):
            (evidence/(id+Path(path.split('?')[0]).suffix)).write_bytes(j)
    except Exception as exc:
        row.update(status='失败',actual=f"{row.get('code','未响应')}，{type(exc).__name__} "+str(exc)[:80])
    cases.append(row)
    if row['status']!='通过':print(id,title,row['actual'],flush=True)
    save()
    return j

def section(p,m,who='访客'):
    global prefix,module,role
    prefix,module,role=p,m,who
    print(now(),m,flush=True)
def error(title,path,status,expected,**kw):
    return check(title,path,expected,lambda j: isinstance(j,dict) and ('error' in j or 'detail' in j),code=status,**kw)
def ws(title,action,body,step,*,code=200,expected='保存成功',**opts):
    path='workspace/'+action
    return (error(title,path,code,expected,body=body,step=step,**opts) if code!=200 else
            check(title,path,expected,lambda j:j.get('ok')==True,body=body,step=step,**opts))
def read(title,want,fn,detail,**kw):
    return check(title,'workspace',want,fn,detail,step='刷新工作台，'+title,**kw)

section('ACC','登录注册')
error('未登录访问工作台','workspace',401,'要求登录',priority='P0')
for field,value,desc in [('name','甲','单字用户名'),('name','甲'*33,'33 字用户名'),('name','测试 空格','用户名含空格'),('password','123456789','9 位密码'),('password','p'*129,'129 位密码')]:
    ws(desc,'register',{**creds['普通用户'],field:value},'注册时填写'+desc+'，其他字段有效',code=422,expected='拒绝超出输入限制的注册',kind='边界')
ws('合法注册','register',creds['普通用户'],'提交全新用户名与随机合规密码',user=actors['普通用户'],priority='P0',expected='自动登录')
read('核对新账号默认角色','当前账号为普通用户且无管理字段',lambda j:j['user']['role']=='reader' and not {'users','audit','quality'}&j.keys(),lambda j:j['user']['role'],user='普通用户',priority='P0')
ws('重复用户名','register',creds['普通用户'],'再次注册已使用的用户名',code=409,expected='提示用户名已被使用')
ws('密码错误','login',{**creds['普通用户'],'password':secrets.token_urlsafe(16)},'输入已注册用户名和错误密码',code=401,expected='拒绝登录')
ws('退出工作台','logout',{},'点击退出登录',user='普通用户',expected='退出成功')
error('登出后查看个人数据','workspace',401,'会话不可用',user=actors['普通用户'],pre='账号刚退出')
ws('合法登录','login',creds['普通用户'],'用注册时的正确密码登录',user=actors['普通用户'],priority='P0',expected='建立登录会话')
pw2=secrets.token_urlsafe(18)
ws('修改密码时原密码错误','password',{'old':'bad','new':pw2},'输入错误旧密码与合规新密码',user='普通用户',code=400,expected='拒绝并指出原密码错误')
ws('修改登录密码','password',{'old':password,'new':pw2},'提交正确原密码与合规新密码',user='普通用户')
error('改密使原会话失效','workspace',401,'重新登录后才可读取',user=actors['普通用户'],pre='刚完成密码修改')
ws('原密码失效','login',creds['普通用户'],'使用旧密码登录',code=401,expected='拒绝旧密码',pre='已改密')
creds['普通用户']['password']=pw2
ws('新密码登录','login',creds['普通用户'],'使用新密码登录',user=actors['普通用户'],expected='允许登录',pre='已改密')
for k in list(actors)[1:]:
    assert actors[k].post('workspace/register',json=creds[k]).status_code==200
subprocess.run([sys.executable,'-B','-X','utf8','scripts/serve_live_api.py','--workspace',str(root/'data/isolated_ai'),'--grant-admin',creds['系统管理员']['name']],cwd=root,check=True)
admin=actors['系统管理员']
assert admin.post('workspace/login',json=creds['系统管理员']).status_code==200
section('ACL','权限控制','系统管理员')
ad=read('账号与审计清单','列出测试用户及审计记录，不返回密码摘要',lambda j:len(j['users'])>=5 and j['audit'] and all(set(r)=={'id','name','role','enabled'} for r in j['users']),lambda j:f"{len(j['users'])} 个账号，{len(j['audit'])} 条审计",priority='P0')
uids={k:next(r['id'] for r in ad['users'] if r['name']==v['name']) for k,v in creds.items()}
def assign(target,new,enabled=True,**kw):
    return ws('设置'+target+'为'+new if enabled else '停用'+target,'users/'+str(uids[target]),dict(role=new,enabled=enabled),'在账号列表将'+target+'设置为 '+new+(' 并启用' if enabled else ' 并停用'),priority='P0',**kw)
assign('系统管理员','reader',code=409,expected='不允许管理员更改自身角色')
assign('分析人员','analyst')
assign('数据管理员','data')
error('角色更新后旧会话失效','workspace',401,'需要重新登录',user=actors['分析人员'],pre='管理员刚改变该账号角色')
for k in ['分析人员','数据管理员']:
    assert actors[k].post('workspace/login',json=creds[k]).status_code==200
assign('另一用户','reader',False)
ws('停用账号登录','login',creds['另一用户'],'使用已停用账号正确凭据登录',user=actors['另一用户'],code=401,expected='拒绝登录',pre='账号已停用')
assign('另一用户','reader')
ws('恢复账号后登录','login',creds['另一用户'],'重新启用后使用原凭据登录',user=actors['另一用户'],pre='账号重新启用',expected='登录成功')
for user in ['普通用户','分析人员','数据管理员']:
    assign('另一用户','analyst',code=403,expected='只有系统管理员能分配角色',user=user)
read('被拒操作不改变目标角色','仍为 reader',lambda j:j['user']['role']=='reader',lambda j:j['user']['role'],user='另一用户')
entry=dict(series_id=47,category='行情测试',note='隔离校验')
for user in ['普通用户','分析人员','系统管理员']:
    ws('限制品规维护','dictionary',entry,'尝试为 47 号品规提交分类与备注',user=user,code=403,expected='只允许数据管理员写入',priority='P0')
for user in ['普通用户','数据管理员','系统管理员']:
    ws('限制简报预览','brief/preview',{},'请求生成简报草稿',user=user,code=403,expected='只允许分析人员生成')
ws('普通用户不能执行采集','collect',{},'尝试启动每日更新',user='普通用户',code=403,expected='拒绝执行')
ws('缺少工作台提交标识','login',creds['普通用户'],'未带 X-Herb-Client 提交正确登录信息',user=plain,code=403,expected='拒绝非工作台请求',pre='未登录')
section('DAT','数据管理','数据管理员')
dbview=read('质量概览','报价总数 718973、重复记录 0，含更新任务栏',lambda j:j['quality']['observations']==718973 and j['quality']['duplicates']==0 and 'jobs' in j,lambda j:f"{j['quality']['observations']} 条，重复 {j['quality']['duplicates']} 条",priority='P0')
read('日更状态','有采集日期和状态，不开放隔离库执行',lambda j:j['pipeline'] and j['pipeline']['day'] and not j['allow_collection'],lambda j:str(j['pipeline'])[:87])
ws('新增品规备注','dictionary',entry,'将 47 号品规分入行情测试，备注为隔离校验')
ws('更新品规备注','dictionary',{**entry,'note':'第二版'},'将同一品规的备注改为第二版')
read('验证更新不重复','同一品规只保留一条第二版记录',lambda j:[x['note'] for x in j['dictionary'] if x['category']=='行情测试']==['第二版'],lambda j:str(j['dictionary'][:1]))
ws('空白分类','dictionary',{**entry,'category':''},'提交空字符串分类',code=422,expected='分类不能为空')
ws('不存在的品规','dictionary',{**entry,'series_id':99999999},'对不存在的品规提交备注',code=404,expected='未知品规不允许保存')
ws('隔离库禁止更新','collect',{},'请求执行每日更新',code=409,expected='非默认库不触发日更',priority='P0')
read('隔离库无新增任务','任务队列为空',lambda j:not j['jobs'],lambda j:f"任务 {len(j['jobs'])} 条")
section('MKT','行情查询')
check('服务健康','health','状态为 ok',lambda j:j['status']=='ok')
check('药材目录','herbs','30 味药材，编号唯一，含川芎',lambda j:len({v['id'] for v in j})==len(j)==30 and any(v['name']=='川芎' for v in j),lambda j:f'{len(j)} 味，编号唯一',priority='P0')
check('川芎联动条件','herbs/9/filters','安国、四川、炕统个对应序列 47',lambda j:any(x['series_id']==47 and x['market_name']=='安国药市' and x['origin_name']=='四川' and x['specification_name']=='炕统个' for x in j['combinations']),lambda j:str([x['series_id'] for x in j['combinations']]))
check('首页与概览','dashboard?herb_id=9&trend_range=1y','川芎、30 条总览、最新价 13.50 元',lambda j:j['herb']['name']=='川芎' and len(j['herb_overview'])==30 and float(j['summary']['latest_price'])==13.5,lambda j:f"{j['herb']['name']} {j['summary']['latest_price']} 元，{len(j['herb_overview'])} 条",priority='P0')
error('未知药材','dashboard?herb_id=99999999',404,'找不到药材')
error('不支持的趋势范围','dashboard?herb_id=9&trend_range=2y',422,'拒绝无效范围')
span='series_id=47&start_date=2026-12-22&end_date=2026-12-26'
p1=check('日期区间首尾包含','prices?'+span,'22 至 26 日共 5 条，按日期倒序，每条 13.50 元',lambda j:[x['date'] for x in j['items']]==['2026-12-'+str(i) for i in range(26,21,-1)] and all(float(x['price'])==13.5 for x in j['items']),lambda j:f"{len(j['items'])} 条，首日 {j['items'][0]['date']}，末日 {j['items'][-1]['date']}",priority='P0')
check('分页末页','prices?'+span+'&page_size=2&page=3','剩 1 条，有上一页且无下一页',lambda j:len(j['items'])==1 and j['has_previous'] and not j['has_next'],lambda j:str(j['items'][0]['date']),kind='边界')
check('无报价区间','prices?series_id=47&start_date=2018-01-01&end_date=2018-01-02','返回空列表',lambda j:j['items']==[],lambda j:'记录数 '+str(len(j['items'])),kind='边界')
error('页码为零','prices?series_id=47&page=0',422,'拒绝无效页码')
error('日期倒置','prices?series_id=47&start_date=2026-12-26&end_date=2026-12-22',422,'拒绝倒置日期')
error('未知报价序列','prices?series_id=99999999',404,'报价不可用')
check('均价与极值','prices/summary?'+span,'最高、最低及均价均为 13.5，涨幅为 0',lambda j:all(float(j[k])==13.5 for k in ['highest_price','lowest_price','average_price']) and float(j['range_change_percent'])==0,lambda j:f"均价 {j['average_price']}，变化 {j['range_change_percent']}%")
check('同品规跨市场比较','prices/market-comparison?herb_id=9&origin_id=8&specification_id=23','四个市场同日比较，价差 1 元',lambda j:len(j['markets'])==4 and j['comparison_date']=='2026-12-26' and float(j['spread'])==max(float(x['price']) for x in j['markets'])-min(float(x['price']) for x in j['markets'])==1,lambda j:f"{j['comparison_date']}，{len(j['markets'])} 市，价差 {j['spread']} 元",priority='P0')
for src,num in [('kmzyw',762),('yt1998',150)]:
    cat=check(src+' 来源目录',f'sources/{src}/catalog',f'{num} 条唯一品规',lambda j:len(j)==len({x['code'] for x in j})==num,lambda j:f'{len(j)} 条')
    code=cat[0]['code']
    check(src+' 来源报价',f'sources/{src}/quotes/{code}','报价与目录编号、来源、单位一致且有价格点',lambda j:j['source']==src and j['code']==code and j['unit']==cat[0]['unit'] and j['points'],lambda j:f"{j['source']}，{len(j['points'])} 个点，单位 {j['unit'] or '未标明'}")
def export(data,ext):
    if ext=='csv':
        rows=list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
        return len(rows)==6 and rows[0][0]=='日期' and [x[0] for x in rows[1:]]==[x['date'] for x in p1['items']] and all(x[1]=='川芎' and float(x[5])==13.5 for x in rows[1:])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not z.testzip()
        tree=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
        rows=tree.findall('.//{*}row')
        return len(rows)==6 and all(float(r.findall('{*}c')[5].find('{*}v').text)==13.5 for r in rows[1:])
for fmt in ['csv','xlsx']:
    check('导出 '+fmt.upper(),f'exports/prices.{fmt}?'+span,'可解析文件，表头后为 5 条川芎报价，单价均为 13.50',lambda j:export(j,fmt),lambda j:f'{fmt} 文件 {len(j)} 字节，已按行解析',priority='P0')
section('VIS','可视化分析')
check('日线与报价清单一致','prices/trend?'+span,'5 个价格点升序，对应报价明细',lambda j:[(x['date'],x['price']) for x in j['points']]==[(x['date'],x['price']) for x in reversed(p1['items'])],lambda j:str(len(j['points']))+' 个点，升序')
check('月均聚合','prices/trend?series_id=47&granularity=month&start_date=2020-01-01&end_date=2020-03-31','三个月，3 月均价 19.8387',lambda j:len(j['points'])==3 and float(j['points'][2]['price'])==19.8387,lambda j:str([x['price'] for x in j['points']]))
rank=check('月度涨幅排序','rankings?period=30d','涨幅降序，天麻居首，涨幅 7.14%',lambda j:j['items'][0]['herb_name']=='天麻' and float(j['items'][0]['change_percent'])==7.14 and all(float(a['change_percent'])>=float(b['change_percent']) for a,b in zip(j['items'],j['items'][1:])),lambda j:j['items'][0]['herb_name']+' '+j['items'][0]['change_percent']+'%')
error('不支持的排行周期','rankings?period=3d',422,'拒绝 3 日排行')
check('涨跌分布核对','research','涨、跌、平和缺失合计 30，映射 132 条',lambda j:sum(j['summary'][k] for k in ('up','down','flat','missing'))==30 and len(j['mapping'])==132,lambda j:str({k:j['summary'][k] for k in ('up','down','flat','missing')}))
profile=check('季节性画像','profile/47','匹配安国川芎且包含全年 12 月季节性',lambda j:j['identity']['series_id']==47 and len(j['seasonality'])==12,lambda j:j['identity']['herb']+'，季节月份 '+str(len(j['seasonality'])))
analysis=check('单品种行情分析','profile/47/analysis','最近价 13.5 元，有三个周期的对照',lambda j:j['latest']==13.5 and len(j['changes'])==3,lambda j:f"{j['as_of']}，{j['latest']} 元")
section('PRD','价格预测')
check('周预测批次状态','predictions/status','已启用且有版本号',lambda j:j['enabled'] and j['status']=='ready' and j['model_version'],lambda j:j['model_name']+' '+j['model_version'])
week=check('周预测时间与价格','predictions/47','截至 12 月 20 日，下一周预测日期 12 月 27 日，预测价 13.5008',lambda j:j['forecast']['data_as_of']=='2026-12-20' and j['points'][0]['target_date']=='2026-12-27' and float(j['points'][0]['predicted_price'])==13.5008,lambda j:str(j['points'][0]),priority='P0')
check('周预测验证指标','predictions/47','基准与模型 MAE 非负，验证样本数大于零',lambda j:j['forecast']['validation']['sample_count']>0 and min(j['forecast']['validation'][x] for x in ['mae','baseline_mae'])>=0,lambda j:str(j['forecast']['validation'])[:86])
error('未知预测序列','predictions/99999999',404,'不返回未知品规的预测')
check('月度基线与多变量预测','profile/47','包含 LSTM、ARIMA、XGBoost 和最近值预测',lambda j:all({'lstm_multivariate','arima','xgboost','last_value'}<=x['forecast'].keys() for x in j['monthly']) and len(j['monthly'])>=2,lambda j:str([x['target'] for x in j['monthly']]))
lab=check('两阶段月度预测','research/lab','28 个品规各含 2、3 月步长和三种判别方案，得分在 0 至 1',lambda j:len(j['series'])==28 and all({(v['model'],v['h']) for v in r['forecasts']}=={(m,h) for m in ['balanced','daily','both'] for h in [2,3]} and all(0<=v['score']<=1 and v['price']>0 for v in r['forecasts']) for r in j['series']),lambda j:f"{len(j['series'])} 个品规，{sum(len(r['forecasts']) for r in j['series'])} 项预测",priority='P0')
check('独立步长与模型对照','research/lab','333 组对比，覆盖多变量、单变量、ARIMA、XGBoost 及基线',lambda j:len(j['comparison'])==333 and {'frozen_lstm_multivariate','frozen_lstm_univariate','frozen_arima','frozen_xgboost','last_value'}<={v['model'] for v in j['comparison']},lambda j:f"{len(j['comparison'])} 行，{len(set(r['model'] for r in j['comparison']))} 种模型")
check('行业指数发布日期','research/lab','82 期正值指数，发布日期不早于统计日',lambda j:len(j['industry'])==82 and all(r['published']>=r['as_of'] and r['value']>0 for r in j['industry']),lambda j:f"{len(j['industry'])} 期，截止 {j['industry'][-1]['as_of']}")
check('特征重要性与外部因素','research/lab','五组特征及五项情景，记录有效样本量',lambda j:len(j['factors'])==len(j['context'])==5 and all(v['test']>0 for v in j['factors']) and all(v['test_n']>0 for v in j['context']),lambda j:str([r['group'] for r in j['factors']]))
section('ALR','异动预警')
check('无异动区间','anomalies?series_id=47','有效观测存在，未检出异常',lambda j:j['evaluated_days']>0 and not j['items'],lambda j:f"{j['evaluated_days']} 个有效日，{len(j['items'])} 条",kind='边界')
evt=check('统计预警和风险依据','anomalies/report?series_id=109','12 月 8 日天麻从 70 涨至 75，涨幅 7.14%，触发 IQR',lambda j:any(x['date']=='2026-12-08' and float(x['previous_price'])==70 and float(x['price'])==75 and float(x['change_percent'])==7.14 and 'iqr' in x['rules'] for x in j['items']),lambda j:f"{len(j['items'])} 条，最近 {j['items'][0]['date']}，{j['items'][0]['rules']}",priority='P0')
item=next(x for x in evt['items'] if x['date']=='2026-12-08')
check('七日跟踪','anomalies/report?series_id=109','12 月 15 日报价 75，涨幅保持',lambda j:j['items'][0]['follow_up']['state']=='retained' and j['items'][0]['follow_up']['date']=='2026-12-15' and float(j['items'][0]['follow_up']['price'])==75,lambda j:str(j['items'][0]['follow_up']))
check('双规则预警','anomalies/report?series_id=29','白术 12 月 3 日同时触发 3σ 与 IQR，风险为高',lambda j:any(x['date']=='2026-12-03' and set(x['rules'])=={'3sigma','iqr'} and x['risk']['level']=='high' for x in j['items']),lambda j:str(j['items'][0]['risk']['summary'])[:85])
for start,status in [('2024-01-01',200),('2023-12-31',422)]:
    n=366 if status==200 else 367
    check(str(n)+' 天检测窗口','anomalies?series_id=47&start_date='+start+'&end_date=2024-12-31','允许闰年完整区间' if n==366 else '拒绝超过 366 天',lambda j:'items' in j if n==366 else 'error' in j,lambda j:j['start_date']+' 至 '+j['end_date'],kind='边界',code=status)
reader=read('预警中心与统计报告匹配','含天麻 12 月 8 日事件',lambda j:any(x['series_id']==109 and x['date']=='2026-12-08' for x in j['alerts']),lambda j:f"{len(j['alerts'])} 条全站异动",user='普通用户')
key=next(x['key'] for x in reader['alerts'] if x['series_id']==109 and x['date']=='2026-12-08')
for val in [4.99,5,100,101]:
    valid=5<=val<=100
    ws('关注阈值 '+str(val)+'%','watch',dict(series_id=109,threshold=val),f'关注天麻，阈值设为 {val}%',user='普通用户',kind='边界',code=200 if valid else 422,expected='允许保存' if valid else '拒绝越界阈值')
ws('关注天麻','watch',dict(series_id=109,threshold=5),'将关注阈值恢复到 5%',user='普通用户')
def event(j):
    return next(x for x in j['alerts'] if x['key']==key)
read('阈值命中标志','该事件为关注命中',lambda j:event(j)['watched'],lambda j:str(event(j)['watched']),user='普通用户')
ws('提交反馈','feedback',dict(event=key,note='核对十二月八日报价'),'为天麻 12 月 8 日事件填写反馈',user='普通用户')
read('个人反馈隔离','另一普通用户看不到关注与反馈',lambda j:not event(j)['feedback'] and not event(j)['watched'],lambda j:f"反馈 {len(event(j)['feedback'])} 条，关注 {event(j)['watched']}",user='另一用户',priority='P0')
read('分析人员可查看反馈','包含指定反馈原文',lambda j:'核对十二月八日报价' in event(j)['feedback'],lambda j:str(event(j)['feedback']),user='分析人员')
review=dict(event=key,note='测试复核记录',status='processing')
ws('普通用户不能复核','review',review,'提交处理中状态',user='普通用户',code=403,expected='拒绝普通用户复核')
ws('分析人员复核','review',review,'将天麻 12 月 8 日事件设为处理中',user='分析人员',priority='P0')
read('复核状态同步','普通用户看到处理中及备注',lambda j:event(j)['status']=='processing' and event(j)['note']==review['note'],lambda j:event(j)['status']+' '+event(j)['note'],user='普通用户')
ws('过期事件保护','review',{**review,'event':'0'*64},'提交不存在的事件版本',user='分析人员',code=409,expected='拒绝过期复核')
ws('取消关注','watch',dict(series_id=109,threshold=None),'清空天麻关注阈值',user='普通用户')
read('取消关注后刷新','命中标记已清除',lambda j:not event(j)['watched'],lambda j:str(event(j)['watched']),user='普通用户')
section('MIN','数据挖掘')
check('聚类结果','mining','快照已就绪、覆盖 30 条、选择 3 个簇',lambda j:j['status']=='ready' and len(j['analysis']['coverage'])==30 and j['analysis']['clusters']['selected_k']==3,lambda j:'轮廓系数 '+str(j['analysis']['clusters']['silhouette']),priority='P0')
def associations(j):
    rules=j['analysis']['rules']
    for rule in rules:
        d=rule['discovery']
        if abs(d['confidence']-d['joint_n']/d['antecedent_n'])>1e-6 or abs(d['support']-d['joint_n']/d['n'])>1e-6 or abs(d['lift']-d['confidence']*d['n']/d['consequent_n'])>1e-6:return False
    return len(rules)==7
check('关联规则指标复算','mining','7 条规则支持度、置信度、提升度与频数相符',associations,lambda j:f"{len(j['analysis']['rules'])} 条，首条提升度 {j['analysis']['rules'][0]['discovery']['lift']:.4f}")
check('相关性取值与数量','mining','28 个品规共 378 对，两期系数在 ±1 以内',lambda j:len(j['analysis']['correlations'])==378 and all(abs(x[k])<=1 for x in j['analysis']['correlations'] for k in ('discovery_r','later_r')),lambda j:str(len(j['analysis']['correlations']))+' 对')
check('时间分段','mining','发现期与后续验证期不重叠',lambda j:j['analysis']['discovery_period']['end']<j['analysis']['later_period']['start'],lambda j:str(j['analysis']['later_period']))
section('AI','AI问答')
check('问答范围','assistant','30 味药材、4 个市场和 132 条序列',lambda j:len(j['herbs'])==30 and j['markets']==4 and j['series']==132,lambda j:f"{j['as_of']}，{j['series']} 条")
def ask(name,q,want,fn,client=public):
    return check(name,'assistant',want,fn,lambda j:f"{j.get('mode','澄清')} / {j['intent']}，{j['answer']}",body={'question':q},user=client,step='提交问题“'+q+'”',priority='P0',pre='本地模型可用' if client is public else '未配置本地模型')
ask('本地模型识别排行','近30天涨幅前五名','模型模式为 local，首位及其涨幅与排行榜一致',lambda j:j['intent']=='up' and j['mode']=='local' and j['rows'][0]['herb']==rank['items'][0]['herb_name'] and j['rows'][0]['change']==float(rank['items'][0]['change_percent']))
ask('两种药材走势','川芎和白术最近三个月的价格走势有什么不同？','返回两种药材的走势和 90 天区间',lambda j:j['intent']=='trend' and {x['herb'] for x in j['rows']}=={'白术','川芎'} and (date.fromisoformat(j['as_of'])-date.fromisoformat(j['start'])).days==90)
ask('同品规市场比价','四个市场中，哪个市场的川芎价格最低？','识别比价并返回最低价荷花池市场',lambda j:j['intent']=='market' and '荷花池' in j['answer'])
ask('异动问答','哪些药材近期出现了异动？','识别异动并返回真实事件日期与药材',lambda j:j['intent']=='anomaly' and j['rows'] and all(x['date'] and x['herb'] for x in j['rows']))
ask('模型关闭后回退','近30天涨幅前五名','规则模式说明未启用模型且天麻涨幅仍为 7.14%',lambda j:j['mode']=='rules' and '未启用' in j['notice'] and j['rows'][0]['change']==7.14,offline)
for label,q in [('空问题',' '),('超过 200 字','问'*201)]:
    error(label,'assistant',422,'拒绝无效问题',body=dict(question=q),step='提交'+label,kind='边界')
error('缺少问答提交标识','assistant',403,'拒绝非 Web 请求',body={'question':'近30天涨幅前五名'},user=plain,step='不带 X-Herb-Client 提交问题')
for title,route,version in [('单品种解读','profile/47/analysis',analysis['version']),('异动解读','profile/109/anomalies/2026-12-08',item['risk']['version'])]:
    error(title+'旧版本',''+route,409,'提示重新获取数据',body={'version':'0'*64},step='以过期版本申请'+title)
    check(title,route,'返回版本匹配的解读，区分模型与模板',lambda j:j['version']==version and j['mode'] in ('local','template') and j['text'],lambda j:j['mode']+'，'+j['text'][:78],step='将当前报告版本提交至 '+route,body={'version':version})
draft=check('分析人员预览简报','workspace/brief/preview','返回可审核草稿和非空正文',lambda j:j['draft_id'] and j['text'],lambda j:j['mode']+'，'+j['text'][:68],body={},user='分析人员')
read('草稿未自动发布','普通用户仍未看到简报',lambda j:j['brief'] is None,lambda j:str(j['brief']),user='普通用户')
check('按草稿发布','workspace/brief','正文与核对后的草稿一致',lambda j:j['text']==draft['text'],lambda j:j['day']+'，'+j['mode'],user='分析人员',body={'draft_id':draft['draft_id']},step='仅在隔离工作台中确认发布刚生成的草稿')
read('已发布内容可见','普通用户读取到已核对的原文',lambda j:j['brief']['text']==draft['text'],lambda j:j['brief']['text'][:72],user='普通用户')
error('已用草稿不可重复发布','workspace/brief',409,'提示草稿失效',user='分析人员',body={'draft_id':draft['draft_id']},step='重复提交同一个已发布草稿编号')
section('ACL','权限控制','系统管理员')
read('关键操作审计','有发布、复核、维护记录',lambda j:all(any(q in x['action'] for x in j['audit']) for q in ['发布简报','异动复核','更新品规']),lambda j:f"{len(j['audit'])} 条审计记录")
for c in actors.values(): c.post('workspace/logout',json={});c.close()
print(Counter(t['status'] for t in cases))
