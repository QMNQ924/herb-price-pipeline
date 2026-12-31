<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { apiClient } from '../api/client'
import SourceComparisonTrend from '../components/SourceComparisonTrend.vue'
import SourceOriginReference from '../components/SourceOriginReference.vue'
import {
  calendar, distinct, downloadCsv, exportQuotes, prices, quoteCount, sortText,
  sources, spread, unitText, weeklySource, type ComparisonReport, type Group,
} from '../lib/source-comparison'

const report = shallowRef<ComparisonReport>()
const loading = ref(true)
const controller = new AbortController()
const tab = ref<'market' | 'reference' | 'origin' | 'weekly'>('market')
const selected = shallowRef<Group | null>(null)
const day = ref('')
const herb = ref('')
const market = ref('')
const coverage = ref('')
const originDay = ref('')
const product = ref('')
const weeklyHerb = ref('')

const groups = computed(() => report.value?.groups ?? [])
const schedule = computed(() => calendar(groups.value))
const herbs = computed(() => distinct(groups.value.map(g => g.herb)))
const markets = computed(() => distinct(groups.value.map(g => g.market)))
const sites = computed(() => sources.map(site => {
  const matched = groups.value.filter(g => Object.hasOwn(g.units, site.key))
  const units = distinct(matched.map(g => unitText(g.units[site.key])))
  return { ...site, unit: units.length === 1 ? units[0] : '' }
}))
const rows = computed(() => groups.value.filter(g =>
  (!herb.value || g.herb === herb.value) && (!market.value || g.market === market.value) &&
  (!coverage.value || quoteCount(g, day.value) === Number(coverage.value))
).sort((a, b) => quoteCount(b, day.value) - quoteCount(a, day.value)
  || sortText(a.herb, b.herb) || sortText(a.market, b.market)
  || sortText(a.origin, b.origin) || sortText(a.spec, b.spec)))
const sameDay = computed(() => rows.value.filter(g => quoteCount(g, day.value) >= 2).length)
const threeSites = computed(() => rows.value.filter(g => quoteCount(g, day.value) === 3).length)
const dailyRows = computed(() => rows.value.map(group => ({ group, delta: spread(group, day.value) })))

const origins = computed(() => report.value?.origins ?? [])
const originDates = computed(() => distinct(origins.value.map(r => r.date)).reverse())
const products = computed(() => distinct(origins.value.map(r => r.product)))
const originRows = computed(() => origins.value.filter(r =>
  (!originDay.value || r.date === originDay.value) && (!product.value || r.product === product.value)
).sort((a, b) => sortText(b.date, a.date) || sortText(a.product, b.product) || sortText(a.place, b.place)))

const periods = computed(() => report.value?.weekly?.periods ?? [])
const items = computed(() => report.value?.weekly?.items ?? [])
const weeklyHerbs = computed(() => distinct(items.value.map(r => r.herb)))
const weeklyRows = computed(() => items.value
  .filter(item => !weeklyHerb.value || item.herb === weeklyHerb.value)
  .map(item => {
    const previous = item.prices.at(-2)
    const last = item.prices.at(-1)
    const change = previous && last ? Number(((last / previous - 1) * 100).toFixed(2)) : null
    return { ...item, change }
  }))

const count = computed(() => tab.value === 'market' ? rows.value.length
  : tab.value === 'origin' ? originRows.value.length : weeklyRows.value.length)

async function loadReport() {
  loading.value = true
  const { signal } = controller
  try {
    const { data } = await apiClient.get<ComparisonReport>('/sources/comparison', { signal })
    if (signal.aborted || !data?.groups?.length) return
    report.value = data
    day.value = schedule.value.defaultDay
  } catch {
    if (!signal.aborted) report.value = undefined
  } finally {
    if (!signal.aborted) loading.value = false
  }
}

function reset() {
  if (tab.value === 'market') {
    day.value = schedule.value.defaultDay
    herb.value = market.value = coverage.value = ''
  } else if (tab.value === 'origin') {
    product.value = originDay.value = ''
  } else {
    weeklyHerb.value = ''
  }
}

function exportTable() {
  if (tab.value === 'market') {
    exportQuotes('跨站原报-' + day.value, rows.value.map(group => ({ group, date: day.value })))
  } else if (tab.value === 'origin') {
    downloadCsv('惠农网产地价-' + (originDay.value || '全部日期'), [
      ['日期', '药材', '所在产地', '价格', '单位', '来源'],
      ...originRows.value.map(r => [r.date, r.product, r.place, r.price, r.unit, r.url]),
    ])
  } else {
    const weeks = periods.value
    downloadCsv('定西周报-' + weeks.at(-1)?.end, [
      ['来源', '药材', '原药材规格', '单位', ...weeks.map(w => w.start + ' 至 ' + w.end),
        '末期环比（%）', ...weeks.map(w => w.end + ' 周报原文')],
      ...weeklyRows.value.map(r => [weeklySource, r.herb, r.spec, '元/公斤', ...r.prices,
        r.change, ...weeks.map(w => w.url)]),
    ])
  }
}

function exportTrend() {
  const group = selected.value
  if (!group) return
  const dates = Object.keys(group.quotes).filter(d => d <= day.value).sort().reverse()
  exportQuotes(group.herb + '-跨站历史-' + day.value, dates.map(date => ({ group, date })))
}

onMounted(loadReport)
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <section class="comparison" aria-labelledby="comparison-title">
    <header>
      <h1 id="comparison-title">跨站报价对照</h1>
      <span v-if="report">报告生成于 {{ report.generated }}</span>
    </header>
    <div v-if="loading" class="notice" role="status">正在读取报价…</div>
    <div v-else-if="!report" class="notice" role="alert">
      暂时无法读取跨站报价。<button class="primary" @click="loadReport">重试</button>
    </div>
    <template v-else>
      <nav aria-label="报价类型">
        <button id="marketTab" :aria-pressed="tab === 'market'" @click="tab = 'market'">市场日价</button>
        <button v-if="report.baskets?.length" id="referenceTab" :aria-pressed="tab === 'reference'" @click="tab = 'reference'">同产地选规</button>
        <button id="originTab" :aria-pressed="tab === 'origin'" @click="tab = 'origin'">惠农网产地价</button>
        <button v-if="report.weekly" id="weeklyTab" :aria-pressed="tab === 'weekly'" @click="tab = 'weekly'">定西周报</button>
      </nav>
      <SourceOriginReference v-if="tab === 'reference'" v-model:day="day" :baskets="report.baskets ?? []" :dates="schedule.dates" />
      <div v-else class="filters">
        <template v-if="tab === 'market'">
          <label>报价日<select v-model="day" aria-label="报价日">
            <option v-for="d in schedule.dates" :key="d">{{ d }}</option>
          </select></label>
          <label>药材<select v-model="herb" aria-label="药材">
            <option value="">全部药材</option><option v-for="h in herbs" :key="h">{{ h }}</option>
          </select></label>
          <label>市场<select v-model="market" aria-label="市场">
            <option value="">全部市场</option><option v-for="m in markets" :key="m">{{ m }}</option>
          </select></label>
          <label>品规覆盖<select v-model="coverage" aria-label="品规覆盖">
            <option value="">全部来源</option><option value="3">三站同日报价</option><option value="2">两站同日报价</option>
          </select></label>
        </template>
        <template v-else-if="tab === 'origin'">
          <label>报价日<select v-model="originDay" aria-label="报价日">
            <option value="">全部日期</option><option v-for="d in originDates" :key="d">{{ d }}</option>
          </select></label>
          <label>药材<select v-model="product" aria-label="药材">
            <option value="">全部药材</option><option v-for="h in products" :key="h">{{ h }}</option>
          </select></label>
        </template>
        <label v-else>药材<select v-model="weeklyHerb" aria-label="药材">
          <option value="">全部药材</option><option v-for="h in weeklyHerbs" :key="h">{{ h }}</option>
        </select></label>
        <button class="reset" @click="reset">重置</button>
        <button class="primary" :disabled="!count" @click="exportTable">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
            <path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>
          </svg>导出 CSV
        </button>
      </div>

      <template v-if="tab === 'market'">
        <div class="summary">
          <strong role="status">同日可比 {{ sameDay }} 个品规 · 三站 {{ threeSites }} 个 · 两站 {{ sameDay - threeSites }} 个</strong>
          <span>价差为同日最高价减最低价，百分比以最低价为基准。</span>
        </div>
        <details class="method">
          <summary>匹配规则与单位依据<span v-if="report.unitVerifiedOn"> · {{ report.unitVerifiedOn }} 核验</span></summary>
          <p>按药材、市场、产地、规格和报价日对照。成都市场对应成都荷花池，内蒙与内蒙古、牡丹皮抽芯90%与抽芯率90%按同名处理。统个与统、不同等级的报价在“同产地选规”中分别显示。</p>
          <p v-if="report.unitVerifiedOn">
            <a href="https://m.zyctd.com/jiage/xq131.html?areaId=341699&amp;mId=13416990001311600&amp;mbsId=13116&amp;priceType=day&amp;mbid=131" target="_blank" rel="noopener noreferrer">天地网市场日价 ↗</a>
            标示元/公斤，<a href="https://www.yt1998.com/priceInfo.html" target="_blank" rel="noopener noreferrer">药通网市场价格 ↗</a>
            标示元/kg，与康美中药网的元/千克等值。历史日价沿用核验时同品规的单位。
          </p>
          <p>缺报表示当日没有价格，— 表示本站未匹配此品规或无法计算价差。报价不足两站或单位待核时不计算价差。</p>
        </details>
        <div v-if="count" :key="[day, herb, market, coverage].join()" class="table-wrap" tabindex="0">
          <table aria-label="同日市场报价" class="daily">
            <thead><tr>
              <th>药材</th><th>市场</th><th>产地</th><th>规格</th>
              <th v-for="s in sites" :key="s.key" class="number">{{ s.name }}<small>{{ s.unit }}</small></th>
              <th class="number">价差<small>元/千克</small></th>
              <th>历史</th>
            </tr></thead>
            <tbody>
              <tr v-for="{ group: g, delta } in dailyRows" :key="[g.herb, g.market, g.origin, g.spec].join()">
                <th scope="row">{{ g.herb }}<small>{{ g.market }} · {{ g.origin }} · {{ g.spec }}</small></th>
                <td class="desktop">{{ g.market }}</td><td class="desktop">{{ g.origin }}</td><td class="desktop">{{ g.spec }}</td>
                <td v-for="s in sites" :key="s.key" class="number" :data-site="s.name">
                  <template v-if="g.quotes[day]?.[s.key] != null">
                    {{ prices.format(g.quotes[day][s.key]!) }}
                    <small :class="{ mobile: s.unit }">{{ unitText(g.units[s.key]) }}</small>
                  </template>
                  <span v-else>{{ Object.hasOwn(g.units, s.key) ? '缺报' : '—' }}</span>
                </td>
                <td class="number spread" data-site="价差">
                  <template v-if="delta">{{ prices.format(delta.gap) }}<small>{{ delta.percent.toFixed(2) }}%</small></template>
                  <span v-else>—</span>
                </td>
                <td class="action">
                  <button :aria-label="['看走势', g.herb, g.market, g.origin, g.spec].join(' ')" @click="selected = g">看走势</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <template v-else-if="tab === 'origin'">
        <div class="summary">
          <strong role="status">{{ distinct(originRows.map(r => r.product)).length }} 味药材，{{ count }} 条产地报价</strong>
          <span>惠农网产地样本<span v-if="report.originCollected"> · 采集于 {{ report.originCollected }}</span></span>
        </div>
        <div v-if="count" :key="originDay + product" class="table-wrap" tabindex="0">
          <table aria-label="惠农网各产地原报" class="origins">
            <thead><tr><th>药材</th><th>报价日</th><th>所在产地</th><th class="number">原报价</th><th>来源</th></tr></thead>
            <tbody>
              <tr v-for="r in originRows" :key="[r.product, r.date, r.place].join()">
                <th scope="row">{{ r.product }}<small>{{ r.date }} · {{ r.place }}</small></th>
                <td class="desktop">{{ r.date }}</td><td class="desktop">{{ r.place }}</td>
                <td class="number">{{ prices.format(Number(r.price)) }} {{ r.unit }}</td>
                <td class="action"><a :href="r.url" target="_blank" rel="noopener noreferrer">惠农网 ↗</a></td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <template v-else-if="tab === 'weekly'">
        <div class="summary">
          <strong role="status">{{ weeklySource }} · {{ count }} 个规格</strong>
          <span>单位为元/公斤，末期环比按最后两期计算。</span>
        </div>
        <div class="links">周报原文
          <a v-for="w in periods" :key="w.end" :href="w.url" target="_blank" rel="noopener noreferrer">{{ w.start }} 至 {{ w.end }} ↗</a>
        </div>
        <div v-if="count" :key="weeklyHerb" class="table-wrap" tabindex="0">
          <table aria-label="定西原药材各监测周价格，单位元每公斤" class="weekly">
            <thead><tr>
              <th>药材</th><th>规格</th>
              <th v-for="w in periods" :key="w.end" class="number">{{ w.start.slice(5) }} 至 {{ w.end.slice(5) }}</th>
              <th class="number">末期环比</th>
            </tr></thead>
            <tbody>
              <tr v-for="r in weeklyRows" :key="[r.herb, r.spec].join()">
                <th scope="row">{{ r.herb }}<small>{{ r.spec }}</small></th><td class="desktop">{{ r.spec }}</td>
                <td v-for="(price, i) in r.prices" :key="i" class="number" :data-site="periods[i].start.slice(5) + ' 至 ' + periods[i].end.slice(5)">{{ prices.format(price) }}</td>
                <td class="number" data-site="末期环比" :class="{ up: r.change && r.change > 0, down: r.change && r.change < 0 }">
                  {{ r.change === null ? '—' : (r.change > 0 ? '+' : '') + r.change.toFixed(2) + '%' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
      <p v-if="tab !== 'reference' && !count" class="notice" role="status">当前条件下暂无匹配报价，请调整筛选条件。</p>
      <SourceComparisonTrend v-if="selected" :group="selected" :day="day" @close="selected = null" @export="exportTrend" />
    </template>
  </section>
</template>

<style scoped>
.comparison { color: var(--color-ink); font-size: 14px; font-variant-numeric: tabular-nums; }
header, .summary, .links, .filters, nav { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 18px; }
header, .summary { justify-content: space-between; }
h1 { margin: 0; font: 700 30px/1.4 var(--font-serif); letter-spacing: .04em; }
span, small, .links, label { font-size: 13px; font-weight: 400; color: var(--color-muted-strong); }
button, a { border: 0; background: none; padding: 0; font-weight: 600; cursor: pointer; color: var(--color-primary); }
a { text-decoration: none; }
a:hover, .action button:hover { text-decoration: underline; text-underline-offset: 4px; }
nav { margin: 16px 0 20px; gap: 28px; border-bottom: 1px solid var(--color-line); }
nav button { padding: 10px 0; margin-bottom: -1px; color: var(--color-muted-strong); border-bottom: 3px solid transparent; font-size: 16px; }
nav button:hover, nav button[aria-pressed=true] { color: var(--color-primary); border-color: currentColor; }
.filters { gap: 14px; align-items: flex-end; }
label { display: grid; gap: 5px; min-width: 0; flex: 1 1 140px; max-width: 260px; }
select, .reset, .primary { border: 1px solid var(--color-line-strong); height: 40px; border-radius: var(--radius-control); }
select { padding: 0 10px; min-width: 0; width: 100%; font-size: 14px; background: white; color: var(--color-ink); cursor: pointer; }
select:hover, .reset:hover { border-color: var(--color-primary); }
.reset { padding: 0 16px; }
.primary { padding: 0 18px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; background: var(--color-primary); border-color: transparent; color: white; }
.primary:hover:enabled { background: var(--color-primary-dark); }
.primary:disabled { opacity: .5; cursor: default; }
.summary { margin: 24px 0 12px; }
.summary strong { font-size: 15px; font-weight: 600; }
.method { font-size: 13px; margin: -4px 0 14px; color: var(--color-muted-strong); }
.method summary { color: var(--color-primary); cursor: pointer; width: fit-content; }
.method p { margin: 6px 0; }
.spread { color: var(--color-primary-dark); font-weight: 600; }
.daily tbody td { padding-block: 8px; }
.links { margin-bottom: 14px; }
.table-wrap { max-height: 68vh; overflow: auto; border: 1px solid var(--color-line); border-radius: var(--radius-card); }
table { width: 100%; border-spacing: 0; text-align: left; }
th, td { padding: 12px 15px; white-space: nowrap; }
thead th { position: sticky; top: 0; background: var(--color-primary-soft); color: var(--color-primary-dark); font-weight: 600; }
tbody tr:not(:last-child) > * { border-bottom: 1px solid var(--color-line); }
tbody tr:hover { background: var(--color-surface-soft); }
.number { text-align: right; }
.action { white-space: nowrap; }
small { display: block; font-size: 12px; }
tbody th small, .mobile { display: none; }
.up { color: var(--color-up); }
.down { color: var(--color-down); }
.notice { margin: 30px 0; padding: 52px 8px; text-align: center; color: var(--color-muted-strong); background: var(--color-surface-soft); }
@media (max-width: 960px) {
  .filters { gap: 10px; }
  label { flex-basis: 116px; }
  th, td { padding: 11px 8px; }
}
@media (max-width: 800px) {
  h1 { font-size: 26px; }
  nav { gap: 18px; margin: 12px 0 16px; }
  nav button { font-size: 14px; }
  .filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters label { max-width: none; }
  .filters label:only-of-type { grid-column: 1/-1; }
  .summary { margin: 20px 0 12px; gap: 4px; }
  .summary strong { font-size: 14px; }
  .table-wrap { max-height: none; overflow: visible; }
  table, tbody, tbody th small, .mobile { display: block; }
  thead, .desktop { display: none; }
  tbody tr { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); position: relative; gap: 12px 4px; padding: 12px; }
  tbody tr:not(:last-child) > * { border-bottom: none; }
  tbody tr + tr { border-top: 1px solid var(--color-line); }
  th, td { white-space: normal; padding: 0; }
  tbody th { grid-column: 1/-1; font-size: 16px; padding-right: 58px; }
  .number { text-align: left; font-weight: 600; }
  .number::before { content: attr(data-site); display: block; font-size: 12px; font-weight: 400; color: var(--color-muted-strong); }
  .action { position: absolute; top: 4px; right: 12px; }
  .daily tbody td { padding-block: 0; }
  .spread { grid-column: 1/-1; display: flex; align-items: center; gap: 6px; border-top: 1px dashed var(--color-line); padding-top: 6px !important; }
  .number.spread::before { content: '价差（元/千克）'; }
  .action button, .action a { display: inline-block; padding: 10px 0; }
  .origins .number { grid-column: 1/-1; }
  .weekly tr { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .weekly th { display: flex; gap: 8px; align-items: baseline; padding: 0; }
  .weekly th small { font-size: 14px; }
}
@media (max-width: 430px) {
  nav { gap: 0; justify-content: space-between; }
  nav button { font-size: clamp(12px, 3.5vw, 14px); }
}
@media (max-width: 370px) {
  .primary, select { padding: 0 4px; }
  tbody tr { padding: 10px 7px; }
  small { font-size: 11px; }
}
</style>
