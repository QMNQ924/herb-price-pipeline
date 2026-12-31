<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { apiClient, ApiFailure, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { AnomalyResponse } from '../api/types'
import RiskEvaluation from '../components/RiskEvaluation.vue'
import reviewA from '../alert-study/published/01_独立盲审A.html?url'
import reviewB from '../alert-study/published/02_独立盲审B.html?url'
import organize from '../alert-study/published/03_评价与争议复核.html?url'
import { comparisons, levels, outcome, policy, type AnomalyReport } from '../lib/anomaly-report'
import SeriesFilters from '../components/SeriesFilters.vue'
import { useSeriesSelection } from '../composables/useSeriesSelection'
import { compactQuery, dateRangeIsValid, queryDate } from '../lib/exploration'
import { formatPrice } from '../lib/format-price'

const route = useRoute()
const router = useRouter()
const selection = useSeriesSelection()
const { herbs, filters, herbId, marketId, originId, specificationId, seriesId,
  herbsLoading, filtersLoading, herbsError, filtersError } = selection
const startDate = ref(queryDate(route.query, 'start_date'))
const endDate = ref(queryDate(route.query, 'end_date'))
const result = ref<AnomalyReport | AnomalyResponse | null>(null)
const report = computed(()=>result.value && 'model_enabled' in result.value && result.value.items.every(e=>e.risk) ? result.value : null)
const loading = ref(false)
const error = ref<string | null>(null)
const selectedDate = ref<string | null>(null)
const linkedEvent = ref(queryDate(route.query, 'event'))
let request = 0
let controller: AbortController | null = null
const restoringRoute = ref(false)
const routeRestored = ref(false)
let routeRestore = 0
const pendingQueryWrites = new Set<string>()
const day = (date: string) => Date.parse(`${date}T00:00:00Z`) / 86_400_000
const dateError = computed(() => {
  if (!dateRangeIsValid(startDate.value, endDate.value)) return '开始日期不能晚于结束日期'
  if (startDate.value && endDate.value && day(endDate.value) - day(startDate.value) > 365) return '检测范围最多为 366 天'
  return null
})
const selectedEvent = computed(() => report.value?.items.find(item => item.date === selectedDate.value))
type Reading = {mode:'local'|'template'; version:string; text:string; notice:string}
const readings = ref<Record<string,Reading>>({})
const reading = computed(()=>readings.value[selectedDate.value ?? ''])
const interpreting = ref(false)
const notice = ref('')
let interpretation:AbortController|undefined
function cancelReading() {
  interpretation?.abort()
  interpreting.value=false
  notice.value=''
}
watch(selectedDate,cancelReading)
async function interpret() {
  const event=selectedEvent.value, report=result.value
  if(!report || !event || interpreting.value) return
  interpretation=new AbortController()
  const {signal}=interpretation
  interpreting.value=true
  notice.value=''
  try {
    const {data}=await apiClient.post<Reading>(`/profile/${report.series_id}/anomalies/${event.date}`,
      {version:event.risk.version},{signal,headers:{'X-Herb-Client':'web'},timeout:130000})
    if(signal.aborted) return
    if(data.version!==event.risk.version) notice.value='异动依据已变化，请刷新。'
    else readings.value[event.date]=data
  } catch (e) {
    if(!signal.aborted) notice.value=e instanceof ApiFailure && e.status===409
      ? '异动依据已变化，请刷新后重试。' : '本地模型暂不可用，请稍后重试。统计解读仍可查看。'
  } finally { if(!signal.aborted) interpreting.value=false }
}
const reportRows = computed(()=>{
  const r=report.value
  if(!r) return []
  return r.items.map(event=>({...event,...r.context,series_id:r.series_id,commentary:
    readings.value[event.date]?.mode==='local' ? readings.value[event.date].text : undefined}))
})
const scope = computed(()=>{
  const r=result.value
  if(!r) return ''
  const {herb,market,origin,specification}=r.context
  const results=Object.values(readings.value)
  const validated=results.filter(row=>row.mode==='local').length
  const quality=results.length ? ` 本次查询已返回解读 ${results.length} 条，校验通过 ${validated} 条，统计回退 ${results.length-validated} 条。每个事件取最后一次结果，仅检查时点方向和格式。` : ''
  return `${herb} · ${market} · ${origin} · ${specification} ｜ ${r.start_date} 至 ${r.end_date}，最新报价 ${r.data_as_of??'暂无'}。完成检测 ${r.evaluated_days} 天，缺少相邻报价 ${r.skipped_gap_days} 天，参考样本不足 ${r.skipped_reference_days} 天。${quality}`
})
const plot = computed(() => {
  const points = result.value?.points ?? []
  if (!points.length) return { points: [], path: '', minimum: 0, maximum: 0 }
  const prices = points.map(point => Number(point.price))
  const minimum = Math.min(...prices)
  const maximum = Math.max(...prices)
  const span = maximum - minimum || Math.max(Math.abs(minimum) * 0.1, 1)
  const bottom = minimum - span * 0.1
  const top = maximum + span * 0.1
  const first = day(points[0].date)
  const last = day(points.at(-1)!.date)
  const positioned = points.map(point => ({ ...point,
    x: 60 + (day(point.date) - first) / (last - first || 1) * 710,
    y: 225 - (Number(point.price) - bottom) / (top - bottom) * 195,
  }))
  const path = positioned.map((point, index) => {
    const contiguous = index > 0 && day(point.date) - day(positioned[index - 1].date) === 1
    return `${contiguous ? 'L' : 'M'}${point.x},${point.y}`
  }).join(' ')
  return { points: positioned, path, minimum: bottom, maximum: top }
})
const markers = computed(() => {
  const dates = new Set(result.value?.items.map(item => item.date))
  return plot.value.points.filter(point => dates.has(point.date))
})

function queryKey(query: LocationQueryRaw): string {
  return JSON.stringify(Object.entries(query).sort(([left], [right]) => left.localeCompare(right)))
}

const currentQuery = computed(() => compactQuery({
  herb: herbId.value,
  series: seriesId.value,
  market: seriesId.value === null ? marketId.value : null,
  origin: seriesId.value === null ? originId.value : null,
  specification: seriesId.value === null ? specificationId.value : null,
  start_date: startDate.value,
  end_date: endDate.value,
  event: linkedEvent.value,
}))

watch([herbsLoading, filtersLoading], () => {
  if (herbId.value !== null && !herbsLoading.value && !filtersLoading.value
    && !herbsError.value && !filtersError.value) routeRestored.value = true
})

watch([currentQuery, routeRestored, herbsLoading, restoringRoute], () => {
  // Initial and route-driven catalogue requests must restore the incoming link first.
  if (!routeRestored.value || herbsLoading.value || restoringRoute.value) return
  const query = currentQuery.value
  const key = queryKey(query)
  if (key === queryKey(route.query)) return
  pendingQueryWrites.add(key)
  void router.replace({ query }).finally(() => pendingQueryWrites.delete(key))
})

watch(() => route.query, async (query) => {
  if (route.path !== '/anomalies' || pendingQueryWrites.has(queryKey(query))) return
  const current = ++routeRestore
  restoringRoute.value = true
  routeRestored.value = false
  linkedEvent.value = queryDate(query, 'event')
  startDate.value = queryDate(query, 'start_date')
  endDate.value = queryDate(query, 'end_date')
  await selection.loadHerbs()
  if (current === routeRestore) restoringRoute.value = false
})

async function load(): Promise<void> {
  const current = ++request
  controller?.abort()
  controller = null
  cancelReading()
  readings.value={}
  result.value = null
  selectedDate.value = null
  error.value = null
  loading.value = false
  if (seriesId.value === null || dateError.value || restoringRoute.value
    || herbsLoading.value || filtersLoading.value) return
  controller = new AbortController()
  loading.value = true
  try {
    const options = {
      params: { series_id: seriesId.value, start_date: startDate.value || undefined, end_date: endDate.value || undefined },
      signal: controller.signal,
    }
    const response = await apiClient.get<AnomalyReport>('/anomalies/report', options).catch(failure=>{
      if (failure instanceof ApiFailure && failure.status===404 && failure.code==='REQUEST_FAILED') {
        return apiClient.get<AnomalyResponse>('/anomalies',options)
      }
      throw failure
    })
    if (current === request) {
      result.value = response.data
      const linked = response.data.items.find(item=>item.date===linkedEvent.value)
      selectedDate.value = linked?.date ?? response.data.items[0]?.date ?? null
      if (!linked) linkedEvent.value=''
    }
  } catch (failure: unknown) {
    if (current === request && !isRequestCanceled(failure)) error.value = normalizeApiFailure(failure).message
  } finally {
    if (current === request) loading.value = false
  }
}
function selectEvent(date:string) {
  linkedEvent.value=date
  selectedDate.value=date
}
watch([seriesId, startDate, endDate, herbsLoading, filtersLoading, restoringRoute], () => { void load() })
onBeforeUnmount(() => { request += 1; routeRestore += 1; controller?.abort(); cancelReading() })
</script>

<template>
  <section class="anomalies-page">
    <header><h1>异动检测</h1><p>查看显著涨跌、复核优先级与第 7 天的报价变化</p>
      <a :href="'/workspace?series='+(seriesId??'')">进入预警中心，查看全站分级与人工复核 →</a>
      <a v-if="report" class="jump" href="#evaluation">效果评价与报告导出 ↓</a>
        <details class="blind-study">
          <summary>人工标注实验与预警指标</summary>
          <p>2026-09-28 至 12-26 · 全站 124 次变价。请分别交给两位复核人，勿向复核人展示系统判断或后续价格。</p>
          <div>
            <a :href="reviewA" download="01_独立盲审A.html">下载盲审 A</a>
            <a :href="reviewB" download="02_独立盲审B.html">下载盲审 B</a>
            <a :href="organize" target="_blank" rel="noopener">导入标注与计算 F1 ↗</a>
          </div>
        </details>
    </header>
    <div v-if="herbsError" class="panel" role="alert">{{ herbsError }} <button @click="selection.loadHerbs">重新加载药材</button></div>
    <SeriesFilters v-else :herbs="herbs" :filters="filters" :herb-id="herbId" :market-id="marketId"
      :origin-id="originId" :specification-id="specificationId" :loading="herbsLoading || filtersLoading" :error="filtersError"
      @update:herb-id="selection.selectHerb" @update:market-id="selection.selectMarket"
      @update:origin-id="selection.selectOrigin" @update:specification-id="selection.selectSpecification" @retry="selection.retryFilters" />
    <div class="panel tools">
      <label>开始日期<input v-model="startDate" name="开始日期" type="date" /></label>
      <label>结束日期<input v-model="endDate" name="结束日期" type="date" /></label>
      <span>留空时查看截至最新报价的近 90 天，单次最多 366 天</span>
    </div>
    <p v-if="dateError" class="panel" role="alert">{{ dateError }}</p>
    <p v-else-if="seriesId === null" class="panel" role="status">请选择完整的市场、产地和规格</p>
    <div v-else-if="error" class="panel" role="alert">{{ error }} <button @click="load">重新加载</button></div>
    <p v-else-if="loading" class="panel" role="status">正在检测日行情异动</p>
    <template v-else-if="result">
      <p v-if="!report" class="panel" role="status">当前服务仅支持基础检测，重新启动新版服务可查看风险报告。</p>
      <section class="panel" aria-label="检测覆盖与规则">
        <h2>{{ result.context.herb }} · {{ result.context.market }} · {{ result.context.origin }} · {{ result.context.specification }}</h2>
        <p>最新报价 {{ result.data_as_of ?? '暂无' }} · 检测区间 {{ result.start_date }} 至 {{ result.end_date }}</p>
        <p>完成检测 {{ result.evaluated_days }} 天 · 缺少相邻报价 {{ result.skipped_gap_days }} 天 · 参考样本不足 {{ result.skipped_reference_days }} 天</p>
        <details><summary>检测规则与风险分级</summary><p>日涨跌绝对值至少 {{ result.min_change_percent }}%，并超出此前 {{ result.reference_days }} 天的 3σ 或 IQR 区间时标记。每次需至少 {{ result.min_reference_count }} 个有效日涨跌幅。</p>
        <p class="muted">{{ policy }} 统计命中不能说明涨跌原因。</p></details>
      </section>
      <p v-if="!result.points.length" class="panel" role="status">当前条件暂无价格记录</p>
      <template v-else>
        <section class="panel chart-panel" aria-label="真实价格与异动标记">
          <h2>价格走势 <small>元</small></h2>
          <div class="chart-scroll">
          <svg viewBox="0 0 800 265" role="img" aria-label="真实日价格走势，红点为规则命中的异动日期">
            <text x="8" y="30">{{ formatPrice(String(plot.maximum)) }}</text>
            <text x="8" y="225">{{ formatPrice(String(plot.minimum)) }}</text>
            <path :d="plot.path" fill="none" stroke="var(--color-primary-dark)" stroke-width="2" />
            <circle v-for="point in plot.points" :key="point.date" :cx="point.x" :cy="point.y" r="1.6" fill="var(--color-primary-dark)"><title>{{ point.date }}　{{ point.price }} 元</title></circle>
            <circle v-for="point in markers" :key="`event-${point.date}`" data-anomaly :cx="point.x" :cy="point.y"
              :r="selectedDate === point.date ? 8 : 5" fill="#b42318" tabindex="0" role="button"
              :aria-label="`查看 ${point.date} 异动`" @click="selectEvent(point.date)" @keydown.enter="selectEvent(point.date)" @keydown.space.prevent="selectEvent(point.date)">
              <title>{{ point.date }}　{{ point.price }} 元</title>
            </circle>
            <text x="60" y="255">{{ result.points[0].date }}</text>
            <text x="770" y="255" text-anchor="end">{{ result.points.at(-1)?.date }}</text>
          </svg>
          </div>
          <p class="muted scroll-hint">小屏可左右滑动图表与下方表格。</p>
          <p class="muted">图中保留实际报价，缺日位置断开。点击红点或下方日期查看依据。</p>
        </section>
        <p v-if="!result.evaluated_days" class="panel" role="status">参考样本不足或缺少相邻报价，当前范围尚无可检测日期。</p>
        <p v-else-if="!result.items.length" class="panel" role="status">未发现符合当前规则的异动，已检测 {{ result.evaluated_days }} 天。</p>
        <section v-if="selectedEvent" class="panel insight" data-selected-event aria-live="polite">
          <div class="heading"><h2>智能异动解读</h2><span>{{ selectedEvent.date }}</span>
            <strong class="grade" :class="selectedEvent.risk.level">{{ levels[selectedEvent.risk.level] }}</strong>
          </div>
          <p class="move">{{ Number(selectedEvent.previous_price) }} → {{ Number(selectedEvent.price) }} 元
            <b :class="Number(selectedEvent.change_percent)>0?'rise':'fall'">{{ selectedEvent.change_percent }}%</b>
          </p>
          <p>{{ selectedEvent.risk.summary }}{{ selectedEvent.risk.action }}</p>
          <p class="muted">{{ comparisons(selectedEvent) }}</p>
          <div v-if="report?.model_enabled" class="model">
            <button data-interpret v-if="!reading || reading.mode!=='local'" @click="interpreting ? cancelReading() : interpret()">
              {{ interpreting ? '停止等待' : reading ? '重新解读' : '生成 AI 对照解读' }}
            </button>
            <span v-if="interpreting"> 正在对照异动日与历史报价…</span>
            <p v-else-if="reading?.mode==='local'"><b>AI 时点解读 · </b>{{ reading.text }}</p>
            <small v-if="notice || reading">{{ notice || reading?.notice }}</small>
          </div>
          <details><summary>查看统计依据</summary>
            <p>此前 {{ result.reference_days }} 天内有 {{ selectedEvent.reference_count }} 个有效日涨跌幅，当日变化 {{ selectedEvent.change_percent }}%。</p>
            <p>3σ 参考区间为 {{ selectedEvent.sigma_lower.toFixed(2) }}% 至 {{ selectedEvent.sigma_upper.toFixed(2) }}%。IQR 参考区间为 {{ selectedEvent.iqr_lower.toFixed(2) }}% 至 {{ selectedEvent.iqr_upper.toFixed(2) }}%。</p>
            <p>{{ policy }}</p>
          </details>
          <p class="after">第 7 天回看　{{ outcome(selectedEvent) }}</p>
        </section>
        <p v-if="!report && selectedDate" class="panel">{{ selectedDate }} · 有效参考值 {{ result.items.find(i=>i.date===selectedDate)?.reference_count }} 个</p>
        <div v-if="result.items.length" class="panel table-wrap">
          <table><thead><tr><th>日期</th><th>风险等级</th><th>前日报价</th><th>当日报价</th><th>日涨跌幅</th><th>触发规则</th></tr></thead>
            <tbody><tr v-for="item in result.items" :key="item.date" :class="{ selected: selectedDate === item.date }">
              <td><button :data-event="item.date" @click="selectEvent(item.date)">{{ item.date }}</button></td>
              <td><strong v-if="'risk' in item && item.risk" class="grade" :class="item.risk.level">{{ levels[item.risk.level] }}</strong><span v-else>—</span></td>
              <td>{{ formatPrice(item.previous_price) }} 元</td><td>{{ formatPrice(item.price) }} 元</td>
              <td>{{ item.change_percent }}%</td><td>{{ item.rules.map(rule => rule === '3sigma' ? '3σ' : 'IQR').join('、') }}</td>
            </tr></tbody>
          </table>
        </div>
      </template>
      <RiskEvaluation v-if="report" id="evaluation" class="panel" :rows="reportRows" :scope="scope" />
    </template>
  </section>
</template>

<style scoped>
@import '../styles/risk.css';
.anomalies-page > * {min-width:0}
.heading {display:flex;flex-wrap:wrap;align-items:center;gap:14px}
.heading h2 {margin:0}
.jump {display:inline-block;margin-left:14px}
.blind-study{margin-top:14px;border:1px solid #d8e5de;background:#f7faf8;padding:14px 16px;border-radius:12px;font-size:14px}
.blind-study summary{cursor:pointer;font-weight:600;color:var(--color-primary)}
.blind-study div{display:flex;flex-wrap:wrap;gap:10px 22px;margin-top:10px}
.panel.insight {background:linear-gradient(110deg,var(--color-primary-soft),white);border-left:4px solid var(--color-primary)}
.move {font-size:22px;font-weight:600;font-variant-numeric:tabular-nums;margin:12px 0}
.rise {color:var(--color-up);margin-left:12px}
.fall {color:var(--color-down);margin-left:12px}
.after {border-top:1px solid var(--color-line);padding-top:12px}
summary {cursor:pointer;color:var(--color-primary)}
.model {margin-bottom:14px}
.model button {background:var(--color-primary);color:white}
.model small {display:block;margin-top:8px}
#evaluation {scroll-margin-top:90px}
@media(max-width:620px){.jump{display:block;margin:12px 0 0}.move{font-size:18px}}
.anomalies-page { display: grid;grid-template-columns:minmax(0,1fr); gap: var(--space-5); }
h1 { font-family: var(--font-serif); font-size: clamp(1.8rem, 5vw, 2.6rem); margin: 0; }
h2 { font-size: 1.1rem; margin-top: 0; }
header p, .muted { color: var(--color-muted-strong); }
.panel { padding: var(--space-5); margin: 0; border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); }
.panel p { line-height: 1.8; }
.panel p:last-child { margin-bottom: 0; }
.tools { display: flex; flex-wrap: wrap; gap: var(--space-4); align-items: end; }
label { display: grid; gap: 8px; }
input, button { padding: 10px; border: 1px solid var(--color-line); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-ink); }
button { cursor: pointer; color: var(--color-primary-dark); }
svg { display: block; width: 100%; height: auto; min-height: 150px; }
.chart-panel { min-width: 0; }
.chart-scroll { overflow-x: auto; }
.chart-scroll svg { min-width: 720px; }
.scroll-hint { display: none; }
@media (max-width: 767px) { .scroll-hint { display: block; } }
svg text { font-size: 12px; fill: var(--color-muted-strong); }
circle[role="button"] { cursor: pointer; }
.table-wrap { overflow-x: auto; }
table { width: 100%; min-width: 600px; border-collapse: collapse; }
th, td { padding: 12px; text-align: left; border-bottom: 1px solid var(--color-line); }
.selected { background: var(--color-canvas-deep); }
small { color: var(--color-muted-strong); font-weight: normal; }
</style>
