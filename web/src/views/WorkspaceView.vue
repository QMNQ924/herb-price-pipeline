<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import '../styles/studio.css'

const roles = {reader:'普通用户',analyst:'分析人员',data:'数据管理员',admin:'系统管理员'}
const states = {pending:'待复核',processing:'处理中',confirmed:'已确认',false_positive:'误报',ignored:'已忽略'}
const metrics = {series:'价格序列',observations:'报价条数',duplicates:'重复记录',missing_days:'区间缺报天数',unknown_units:'单位待核实',invalid_primary:'主序列异常',empty:'空序列',behind:'更新滞后',revisions:'历史修订'}
type Account = {id:number;name:string;role:keyof typeof roles;enabled:number}
type Item = {series_id:number;code:string;herb:string;market:string;origin:string;specification:string;herb_id:number}
type Alert = Item & {key:string;date:string;previous_price:string;price:string;change_percent:string;status:keyof typeof states;watched:boolean;note:string;feedback:string[];rules:string[]}
interface Dashboard {
  user:Account; users:Account[]; audit:{id:number;actor:string;created:string;action:string}[]
  catalog:Item[]; dictionary:{code:string;category:string;note:string}[]
  quality:Record<keyof typeof metrics,number> & {latest:string}
  pipeline:{day:string;status:string;completed_series:number;inserted_observations:number;revised_observations:number}|null
  jobs:{id:number;state:string;started:number}[];allow_collection:boolean
  alerts:Alert[]; watch:Record<string,number>;brief:{text:string;mode:string}|null
}
const data=ref<Dashboard|null>(null)
const busy=ref(false),message=ref(''),register=ref(false),name=ref(''),password=ref(''),old=ref(''),newPass=ref('')
const selected=ref(Number(new URLSearchParams(window.location.search).get('series'))),threshold=ref(5),category=ref(''),memo=ref('')
const filter=ref('all'),limit=ref(10),focus=ref(''),note=ref(''),resolution=ref('confirmed')
const item=computed(()=>data.value?.catalog.find(r=>r.series_id===selected.value))
const visible=computed(()=>data.value?.alerts.filter(r=>filter.value==='all'||(filter.value==='watch'?r.watched:r.status===filter.value))??[])
const watched=computed(()=>data.value?.catalog.filter(r=>data.value?.watch[r.code])??[])
const role=computed(()=>data.value?.user.role)
const label=(r:Item)=>[r.herb,r.market,r.origin,r.specification].join(' · ')
watch(item,r=>{
  const entry=data.value?.dictionary?.find(d=>d.code===r?.code)
  memo.value=entry?.note??''
  category.value=entry?.category??''
  threshold.value=(r && data.value?.watch[r.code])||5
})
watch(filter,()=>{limit.value=10})
async function submit(path='',body:unknown={},success='已保存'){
  if(busy.value)return
  busy.value=true
  message.value=''
  try {
    if(path){
      const r=await fetch('/api/v1/workspace/'+path,{method:'POST',headers:{'X-Herb-Client':'web','Content-Type':'application/json'},body:JSON.stringify(body)})
      if(!r.ok){
        if(r.status===401 && path!=='login')data.value=null
        const error=await r.json()
        throw Error(error.detail||error.error?.message||'提交失败')
      }
      message.value=success
      password.value=old.value=newPass.value=focus.value=note.value=''
      if(path==='logout'||path==='password'){
        data.value=null
        selected.value=0
        register.value=false
        return
      }
    }
    const r=await fetch('/api/v1/workspace',{cache:'no-store'})
    if(r.status===401){data.value=null;return}
    if(!r.ok)throw Error('工作台不可用，请使用本地服务启动入口。')
    data.value=await r.json()
    if(!item.value)selected.value=data.value?.catalog[0]?.series_id??0
  }catch(e){message.value=e instanceof Error?e.message:'请求失败'}
  finally{busy.value=false}
}
function collect(){
  if(confirm('将执行真实行情采集、入库与分析更新，是否继续？'))void submit('collect',{},'已提交采集任务，请稍后刷新。')
}
onMounted(()=>submit())
</script>

<template>
<section class="studio">
  <div class="row between">
    <h1>个人工作台</h1>
    <div class="row">
      <a class="link" href="/research">月度研究</a>
      <template v-if="data">
        <span class="pill">{{data.user.name}} · {{roles[data.user.role]}}</span>
        <button @click="submit()" :disabled="busy">刷新</button>
        <button @click="submit('logout',{},'已退出')">退出</button>
      </template>
    </div>
  </div>
  <p v-if="busy||message" class="notice" role="status">{{busy?'正在加载…':message}}</p>
  <form v-if="!data" class="box auth" @submit.prevent="submit(register?'register':'login',{name,password},'')">
    <h2>{{register?'注册普通账号':'登录本草行情'}}</h2>
    <p class="sub">关注药材品规，查看近 90 天的异动与复核进度。</p>
    <label>用户名<input v-model.trim="name" required minlength="2" maxlength="32" autocomplete="username" placeholder="2 至 32 个字，可用中文、字母或数字"></label>
    <label>密码<input v-model="password" required type="password" minlength="10" maxlength="128" :autocomplete="register?'new-password':'current-password'" placeholder="至少 10 位"></label>
    <button class="primary" :disabled="busy">{{register?'注册并登录':'登录'}}</button>
    <button type="button" @click="register=!register;message=''">{{register?'已有账号，去登录':'注册新账号'}}</button>
    <small>注册后默认拥有普通用户权限。管理角色由系统管理员分配。</small>
  </form>
  <template v-else>
    <section v-if="role==='admin'" class="box">
      <h2>账号与权限</h2>
      <p class="sub">更新角色或停用账号后，该用户的现有登录将失效。</p>
      <div v-for="u in data.users" :key="u.id" class="row between line">
        <b>{{u.name}}</b>
        <span v-if="u.id===data.user.id" class="pill">当前账号</span>
        <div v-else class="row">
          <select v-model="u.role" aria-label="分配角色"><option v-for="(v,k) in roles" :key="k" :value="k">{{v}}</option></select>
          <select v-model="u.enabled" aria-label="账号状态"><option :value="1">启用</option><option :value="0">停用</option></select>
          <button :disabled="busy" @click="submit('users/'+u.id,{role:u.role,enabled:!!u.enabled})">保存权限</button>
        </div>
      </div>
      <details><summary>最近操作记录（UTC）</summary>
        <p class="line" v-for="a in data.audit" :key="a.id">{{a.created}} · {{a.actor}} · {{a.action}}</p>
      </details>
    </section>
    <section v-if="role==='data'" class="box">
      <div class="row between"><h2>数据质量 · {{data.quality.latest}}</h2>
        <button v-if="data.allow_collection" :disabled="busy||data.jobs[0]?.state==='运行中'" @click="collect">执行每日更新</button>
      </div>
      <div class="group"><div class="metric" v-for="(v,k) in metrics" :key="k"><small>{{v}}</small><b>{{data.quality[k].toLocaleString()}}</b></div></div>
      <small>缺报天数按各序列首末报价之间的自然日累加。未核实的重量单位不作换算。</small>
      <p v-if="data.pipeline">上次采集 {{data.pipeline.day}} · {{data.pipeline.status}} · 完成 {{data.pipeline.completed_series}} 条序列，新增 {{data.pipeline.inserted_observations}} 条，修订 {{data.pipeline.revised_observations}} 条。</p>
      <p v-for="j in data.jobs" :key="j.id">任务 {{j.id}} · {{new Date(j.started*1000).toLocaleString()}} · {{j.state}}</p>
    </section>
    <section class="box">
      <h2>{{role==='data'?'品规字典与关注':'我的关注'}} · {{watched.length}}</h2>
      <div class="row" v-if="watched.length"><button v-for="r in watched" :key="r.code" @click="selected=r.series_id">{{label(r)}} · {{data.watch[r.code]}}%</button></div>
      <form class="fields" @submit.prevent="submit('watch',{series_id:selected,threshold})">
        <label>药材 · 市场 · 产地 · 规格<select v-model="selected" required><option v-for="r in data.catalog" :key="r.code" :value="r.series_id">{{label(r)}}</option></select></label>
        <label>提醒阈值（%）<input type="number" min="5" max="100" step="0.1" required v-model.number="threshold"></label>
        <button class="primary" :disabled="!item||busy">保存关注</button>
        <button type="button" v-if="item && data.watch[item.code]" @click="submit('watch',{series_id:selected,threshold:null})">取消关注</button>
      </form>
      <small>“关注提醒”只列出已达到统计规则且绝对涨跌幅达到个人阈值的记录。</small>
      <form v-if="role==='data'" class="fields" @submit.prevent="submit('dictionary',{series_id:selected,category,note:memo})">
        <label>品规分类<input required v-model.trim="category" maxlength="40"></label>
        <label>核查备注<input v-model.trim="memo" maxlength="300"></label>
        <button :disabled="busy">保存字典备注</button>
      </form>
    </section>
    <section class="box">
      <div class="row between"><h2>行情简报</h2><button v-if="role==='analyst'" :disabled="busy" @click="submit('brief',{},'简报已更新')">生成并发布简报</button></div>
      <p v-if="data.brief">{{data.brief.text}}</p>
      <small>{{!data.brief?'暂无已发布简报':data.brief.mode==='local'?'本地模型辅助生成':'按统计数据自动整理，未使用大模型'}}</small>
    </section>
    <section class="box">
      <div class="row between"><h2>异动预警中心 · {{visible.length}} 条</h2>
        <select v-model="filter" aria-label="预警筛选"><option value="all">全部异动</option><option value="watch">关注提醒</option><option v-for="(v,k) in states" :key="k" :value="k">{{v}}</option></select>
      </div>
      <p v-if="!visible.length">暂无符合条件的记录。</p>
      <article class="line" v-for="a in visible.slice(0,limit)" :key="a.key">
        <div class="row between">
          <div><b>{{label(a)}}</b><p class="sub">{{a.date}} · {{Number(a.previous_price)}} → {{Number(a.price)}} 元 · {{a.rules.join(' / ')}}</p></div>
          <div class="row"><b>{{a.change_percent}}%</b><span class="pill">{{a.watched?'已关注 · ':''}}{{states[a.status]}}</span>
            <button @click="focus=focus===a.key?'':a.key;note=''">{{role==='analyst'?'复核':'反馈'}}</button></div>
        </div>
        <p v-if="a.note">复核意见 · {{a.note}}</p>
        <p v-for="(f,i) in a.feedback" :key="i" class="sub">反馈 · {{f}}</p>
        <form v-if="focus===a.key" class="fields" @submit.prevent="role==='analyst'?submit('review',{event:a.key,status:resolution,note}):submit('feedback',{event:a.key,note})">
          <select v-if="role==='analyst'" v-model="resolution" aria-label="复核结果"><option value="processing">处理中</option><option value="confirmed">已确认</option><option value="false_positive">误报</option><option value="ignored">已忽略</option></select>
          <label>{{role==='analyst'?'公开复核意见':'提交给分析人员'}}<input required v-model.trim="note" maxlength="300"></label>
          <button class="primary" :disabled="busy">提交</button>
        </form>
      </article>
      <button v-if="visible.length>limit" @click="limit+=10">加载更多</button>
    </section>
    <details class="box"><summary>修改登录密码</summary>
      <form class="fields" @submit.prevent="submit('password',{old,new:newPass},'密码已更新，请重新登录')">
        <label>原密码<input type="password" v-model="old" autocomplete="current-password" required></label>
        <label>新密码<input type="password" v-model="newPass" minlength="10" maxlength="128" autocomplete="new-password" required></label>
        <button :disabled="busy">更新密码</button>
      </form>
    </details>
  </template>
</section>
</template>
<style scoped>
.auth {width:min(100%,440px);margin:4vh auto;box-shadow:0 18px 70px #1745700d}
summary {cursor:pointer}
</style>
