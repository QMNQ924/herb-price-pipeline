<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiClient, ApiFailure } from '../api/client'

interface Report {
  version: string
  model_enabled: boolean
  identity: {series_id:number;herb_id:number;herb:string;market:string;origin:string;specification:string;source:string;unit_status:string}
  as_of: string
  db_day: string
  latest: number
  changes: {days:number;date:string;base:number|null;change:number|null}[]
  days: number
  low: number
  high: number
  percentile: number
  season: {mean:number;years:number;change:number|null}|null
  markets: {series_id:number;market:string;price:number}[]
  peers: {herb:string;herb_id:number;market:string;series_id:number;discovery:number;later:number|null;n:number;later_n:number}[]
  peer_note: string
  weekly: {target:string;price:number;model:string;as_of:string;stale:boolean;weather:boolean;mae:number;baseline_mae:number}|null
  monthly: {target:string;month:string;models:{label:string;price:number;mae:number;n:number}[]}[]
  events: {count:number;evaluated:number;last:{date:string;change_percent:string}|null}
}
interface Reading {mode:'local'|'template';text:string;notice:string;version:string}
const props = defineProps<{seriesId:number}>()
const report = ref<Report>()
const reading = ref<Reading>()
const expanded = ref(false)
const busy = ref(false)
const error = ref('')
let controller: AbortController | undefined
const amount = (n:number) => n.toFixed(2)
const signed = (n:number) => (n > 0 ? '+' : '') + n.toFixed(2)
const change = (n:number|null) => n === null ? '暂无对照' : n === 0 ? '持平' : signed(n) + '%'
const tone = (n:number|null) => !n ? '' : n > 0 ? 'up' : 'down'
const spread = computed(() => {
  const rows = report.value?.markets ?? []
  return rows.length > 1 ? rows[rows.length - 1]!.price - rows[0]!.price : 0
})
const highlights = computed(() => {
  const r = report.value
  if(!r) return []
  const notes:string[] = []
  const last = r.events.last
  if(last) notes.push(`最近一次统计异动在 ${last.date}，日涨跌 ${last.change_percent}%。触发规则的原因仍需人工核查。`)
  else if(r.days === 90 && r.low === r.high) notes.push('近 90 天每天的报价相同。分位为 50% 是同价排名的结果。')
  else if(r.days === 90 && (r.latest === r.low || r.latest === r.high)) {
    notes.push(`最新报价处在近 90 天的${r.latest === r.low ? '最低' : '最高'}水平。`)
  }
  const peer = r.peers[0]
  if(peer && peer.later !== null){
    const sign = peer.discovery * peer.later < 0
    const detail = sign ? '相关方向发生变化' :
      Math.abs(peer.later) < Math.abs(peer.discovery) ? '相关程度减弱' :
      Math.abs(peer.later) > Math.abs(peer.discovery) ? '相关程度增强' : '相关程度相同'
    notes.push(`与${peer.herb}的月收益率相关系数从 ${peer.discovery.toFixed(3)} 变为 ${peer.later.toFixed(3)}，后续期${detail}。`)
  }
  const target = r.monthly[0]
  if(target && target.models.length){
    const best = target.models.reduce((a,b)=>a.mae<=b.mae?a:b)
    notes.push(`对应 ${target.target} 的预测步长，下列三种方法中${best.label}的历史平均绝对误差最小（${best.mae.toFixed(3)}，共 ${best.n} 个样本）。`)
  } else if(r.markets.length>1) {
    notes.push(`同日可比的 ${r.markets.length} 个市场中，${spread.value === 0 ? '报价一致。' : '最高与最低相差 '+amount(spread.value)+' 元。'}`)
  }
  return notes
})
function reset(){
  controller?.abort()
  expanded.value = busy.value = false
  error.value = ''
  reading.value = report.value = undefined
}
watch(() => props.seriesId, reset)
onBeforeUnmount(reset)
async function analyze(){
  if(busy.value) return
  reset()
  controller = new AbortController()
  const {signal} = controller
  expanded.value = busy.value = true
  const url = '/profile/' + props.seriesId + '/analysis'
  try {
    const {data} = await apiClient.get<Report>(url,{signal})
    if(signal.aborted) return
    if(data.identity.series_id !== props.seriesId) throw Error()
    report.value = data
    if(!data.model_enabled) return
    const reply = await apiClient.post<Reading>(url,{version:data.version},{
      signal,timeout:135000,headers:{'X-Herb-Client':'web'},
    })
    if(signal.aborted) return
    if(reply.data.version !== data.version) throw Error()
    reading.value = reply.data
  } catch(e){
    if(signal.aborted) return
    const status = e instanceof ApiFailure ? e.status : null
    if(status === 409) {
      report.value = undefined
      error.value = '生成期间行情已更新，请重新分析。'
    } else if(status === 429) error.value = '模型正在解读其他品规，稍后可重试。'
    else if(report.value) error.value = '模型暂时无法响应，统计结果仍可查看。'
    else error.value = '无法获取分析数据，请确认该品规有报价且本地服务已启动。'
  } finally {
    if(!signal.aborted) busy.value = false
  }
}
</script>

<template>
  <section class="analysis" aria-label="单品种深度分析">
    <header>
      <div class="lead">
        <svg viewBox="0 0 24 24" width="25" height="25" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 4v16h18M6 15l5-6 4 3 6-8m-5 0h5v5"/>
        </svg>
        <div>
          <h2>单品种深度分析</h2>
          <p>按当前品规的最新报价分析，不受上方日期筛选影响。</p>
        </div>
      </div>
      <div class="buttons">
        <button v-if="!busy" type="button" class="run" :aria-expanded="expanded" @click="analyze">
          {{expanded ? '重新分析' : '生成智能分析报告'}}
        </button>
        <button v-if="expanded" type="button" @click="reset">{{busy ? '停止等待' : '收起'}}</button>
      </div>
    </header>
    <p v-if="error" class="warning" role="alert">{{error}}</p>
    <p v-if="busy && !report" class="progress" role="status">正在核对行情、品规与研究批次…</p>
    <article v-if="report">
      <div class="title">
        <div>
          <h3>{{report.identity.herb}} · {{report.identity.market}}</h3>
          <p>{{report.identity.origin}} · {{report.identity.specification}}　报价日 {{report.as_of}}</p>
        </div>
        <strong>{{amount(report.latest)}} <small>元</small></strong>
      </div>
      <div class="metrics">
        <div v-for="r in report.changes" :key="r.days">
          <span>较 {{r.days}} 天前</span>
          <b :class="tone(r.change)">{{change(r.change)}}</b>
          <small>{{r.date}} · {{r.base == null ? '缺报' : amount(r.base)+' 元'}}</small>
        </div>
        <div>
          <span>近 90 天价格分位</span>
          <b>{{report.percentile.toFixed(1)}}%</b>
          <small>{{report.days}} 天有报价 · {{amount(report.low)}} 至 {{amount(report.high)}} 元</small>
        </div>
      </div>
      <div class="insight" aria-live="polite">
        <template v-if="busy">
          <b class="progress">本地模型正在解读</b>
          <p>统计结果已就绪，可先查看下方数据。首次加载可能需要一到两分钟。</p>
        </template>
        <template v-else-if="reading?.mode==='local'">
          <b>AI 走势解读</b>
          <p>{{reading.text}}</p>
          <small>{{reading.notice}}</small>
        </template>
        <template v-else>
          <b>统计摘要</b>
          <p>{{report.identity.herb}}在{{report.identity.market}}的最新报价为 {{amount(report.latest)}} 元。近 90 天有 {{report.events.evaluated}} 天可评估异动，命中 {{report.events.count}} 次。</p>
          <small>{{reading?.notice || (report.model_enabled ? '此处仅展示程序统计。' : '未启用本地模型。使用 AI 演示入口可生成解读。')}}</small>
        </template>
      </div>
      <div v-if="highlights.length" class="findings">
        <h4>数据要点</h4>
        <ul><li v-for="line in highlights" :key="line">{{line}}</li></ul>
      </div>
      <p v-if="report.as_of!==report.db_day" class="warning">行情库已更新至 {{report.db_day}}，该品规报价滞后。</p>
      <div class="grid">
        <section>
          <h4>同日市场对比</h4>
          <template v-if="report.markets.length">
            <p>同来源、同产地、同规格，最高与最低相差 <b>{{amount(spread)}} 元</b>。</p>
            <div class="market" v-for="m in report.markets" :key="m.series_id" :class="{selected: m.series_id===seriesId}">
              <span>{{m.market}}{{m.series_id===seriesId?' · 当前':''}}</span>
              <b>{{amount(m.price)}} 元</b>
              <span>{{m.series_id===seriesId?'基准': signed(m.price-report.latest)}}</span>
            </div>
          </template>
          <p v-else>该报价日缺少同产地、同规格的其他市场报价，未跨日比价。</p>
        </section>
        <section>
          <h4>历年 {{Number(report.as_of.slice(5,7))}} 月表现</h4>
          <template v-if="report.season">
            <p>{{report.season.years}} 个完整同月的平均报价为 <b>{{amount(report.season.mean)}} 元</b>。最新单日报价与之相比 <b :class="tone(report.season.change)">{{change(report.season.change)}}</b>。</p>
            <small>只采用往年每天都有报价的同月，逐年等权。长期价格变化也会影响差异。</small>
          </template>
          <p v-else>缺少往年完整同月，暂不计算季节差异。</p>
          <h4>异动与数据覆盖</h4>
          <p>近 90 天可评估 {{report.events.evaluated}} 天，统计规则命中 {{report.events.count}} 次。<span v-if="report.events.last">最近一次在 {{report.events.last.date}}，日涨跌 {{report.events.last.change_percent}}%。</span></p>
          <small v-if="report.events.evaluated<90">缺报或历史样本不足的日期未参与检测。</small>
          <a :href="'/anomalies?herb='+report.identity.herb_id+'&series='+seriesId">查看异动依据 →</a>
        </section>
        <section>
          <h4>关联药材</h4>
          <table v-if="report.peers.length">
            <thead><tr><th>主品规</th><th>发现期 r</th><th>后续期 r</th></tr></thead>
            <tbody><tr v-for="peer in report.peers" :key="peer.series_id">
              <td><a :href="'/prices?herb='+peer.herb_id+'&series='+peer.series_id">{{peer.herb}}</a><small>{{peer.market}}</small></td>
              <td>{{peer.discovery.toFixed(3)}}<small>{{peer.n}} 个月</small></td>
              <td>{{peer.later?.toFixed(3)??'—'}}<small>{{peer.later_n}} 个月</small></td>
            </tr></tbody>
          </table>
          <small>{{report.peer_note}}</small>
          <a href="/mining">查看关联研究 →</a>
        </section>
        <section>
          <h4>周预测与误差</h4>
          <template v-if="report.weekly">
            <p>{{report.weekly.model}} · 数据截至 {{report.weekly.as_of}}</p>
            <p>{{report.weekly.target}} 预测值 <b>{{amount(report.weekly.price)}} 元</b></p>
            <p class="caution" v-if="report.weekly.stale">该周预测已过期，仅供历史参考。</p>
            <p class="caution" v-if="!report.weekly.weather">天气特征不完整，解读需谨慎。</p>
            <small>全体验证样本的平均绝对误差为 {{report.weekly.mae.toFixed(3)}}，最近值基线为 {{report.weekly.baseline_mae.toFixed(3)}}。本指标覆盖全部验证品规。</small>
          </template>
          <p v-else>当前品规暂无可核对输入日期的周预测。</p>
        </section>
      </div>
      <section class="months">
        <h4>月均价推算与历史回测</h4>
        <div class="pair" v-if="report.monthly.length">
          <table v-for="target in report.monthly" :key="target.target">
            <caption>{{target.target}} 月均价 · 输入截至 {{target.month}}</caption>
            <thead><tr><th>模型</th><th>推算值（元）</th><th>回测 MAE</th></tr></thead>
            <tbody><tr v-for="m in target.models" :key="m.label">
              <td>{{m.label}}</td><td>{{amount(m.price)}}</td><td>{{m.mae.toFixed(3)}}<small>{{m.n}} 个样本</small></td>
            </tr></tbody>
          </table>
        </div>
        <template v-if="report.monthly.length">
          <small>MAE 为该品规对应预测步长的历史平均绝对误差，越小越好。目标月内生成的推算不能用于证明提前预测效果。</small>
          <a :href="'/research?tab=classic&series='+seriesId">对比全部模型 →</a>
        </template>
        <p v-else>没有与当前品规完全匹配的月度研究结果。</p>
      </section>
      <footer>来源 {{report.identity.source === 'zyctd' ? '中药材天地网' : report.identity.source}} · {{report.identity.unit_status==='unknown'?'原始报价的重量单位待核实。':''}}分位按低于当前价的天数加一半同价天数计算。报告仅供研究，模型文字需人工核对。</footer>
    </article>
  </section>
</template>

<style scoped>
.analysis{min-width:0;border:1px solid var(--color-primary-200);border-radius:18px;background:white;color:var(--color-ink);font-size:14px;line-height:1.65;overflow:hidden;font-variant-numeric:tabular-nums}
header,.title,.lead,.buttons{display:flex;align-items:center;gap:14px}
header,.title{justify-content:space-between;flex-wrap:wrap;padding:18px 24px}
header{background:var(--color-primary-soft)}
.lead svg{flex-shrink:0;color:var(--color-primary)}
h2,h3,h4,p{margin:0}
h2,h4{font-size:16px}
header p,.title p,small,footer,.metrics span{color:#576a60;font-size:13px}
small{display:block}
.buttons{gap:8px}
button{border:1px solid #abc4b7;padding:10px 16px;background:white;color:var(--color-primary);border-radius:10px;font:inherit;font-weight:600;cursor:pointer}
button.run{background:var(--color-primary);color:white;border-color:var(--color-primary)}
button:hover{box-shadow:0 2px 8px #183c2c24}
.title{padding-top:24px}
h3,.title strong{font-size:24px;line-height:1.35}
.title small{display:inline}
.metrics,.grid,.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.metrics{grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;padding:0 24px}
.metrics>div{padding:14px;background:#f7f8f7;border-radius:12px}
.metrics b{display:block;font-size:21px;margin:2px 0}
.up{color:#ae3420}.down{color:#176343}
.insight,.warning,.analysis>.progress{margin:20px 24px;padding:16px 20px;border-radius:12px}
.insight{background:#edf6f0;border-left:3px solid var(--color-primary-500);color:#174532}
.insight p{margin:5px 0}
.warning{background:#fff5e6}.warning,.caution{color:#865312}
.progress::before{content:'';display:inline-block;width:9px;height:9px;border-radius:50%;background:#4c8765;margin-right:8px}
.findings{padding:0 24px 18px}
.findings ul{padding-left:18px;margin:0}
.findings li{margin:5px 0}
.findings li::marker{color:var(--color-primary-500)}
.grid{gap:1px;background:#e2eae5;border-block:1px solid #e2eae5}
.grid>section,.months{background:white;padding:20px 24px}
h4{margin-bottom:8px}
h4:not(:first-child){margin-top:18px}
section>small{margin-top:8px}
.market{display:grid;grid-template-columns:minmax(0,1fr) auto 55px;gap:8px;padding:7px;border-bottom:1px solid #eef1ef}
.market span:last-child{text-align:right;color:#50635a}
.market.selected{background:var(--color-primary-soft);color:var(--color-primary)}
a{display:inline-block;margin-top:10px;color:var(--color-primary);font-weight:600}
td a{margin:0}
table{border-collapse:collapse;width:100%;text-align:right;font-size:14px}
th,td{padding:7px 2px;border-bottom:1px solid #edf1ee}
th{font-size:13px;color:#576a60;font-weight:500}
th:first-child,td:first-child,caption{text-align:left}
caption{font-weight:600;color:var(--color-primary)}
.pair{gap:32px}
footer{padding:15px 24px;border-top:1px solid #e2eae5}
@media(max-width:850px){.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.grid,.pair{grid-template-columns:1fr}.pair{gap:16px}}
@media(max-width:540px){header,.title,.grid>section,.months,footer{padding:16px}.metrics{padding:0 12px;gap:8px}.metrics>div{padding:10px}.insight,.warning{margin:14px 12px}.lead{gap:10px}.market,table{font-size:13px}.metrics b{font-size:18px}.buttons{width:100%}button.run{flex:1}.title strong,h3{font-size:20px}}
</style>
