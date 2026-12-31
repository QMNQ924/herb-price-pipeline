<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { PriceSummary, PriceTrend } from '../api/types'
import PriceHistoryChart from '../components/PriceHistoryChart.vue'
import PriceSummaryGrid from '../components/PriceSummaryGrid.vue'
import SourceQuotes from '../components/SourceQuotes.vue'
import SeriesFilters from '../components/SeriesFilters.vue'
import SeriesAnalysis from '../components/SeriesAnalysis.vue'
import SeriesProfile from '../components/SeriesProfile.vue'
import { useSeriesSelection } from '../composables/useSeriesSelection'
import { formatPrice } from '../lib/format-price'
import {
  calendarRangeStart, compactQuery, dateRangeIsValid,
  formatChineseDate, localIsoDate, queryDate, queryText,
} from '../lib/exploration'

const route = useRoute()
const router = useRouter()
const selection = useSeriesSelection()
const { herbs, filters, herbId, marketId, originId, specificationId, seriesId,
  herbsLoading, filtersLoading, herbsError, filtersError } = selection
const startDate = ref(queryDate(route.query, 'start_date'))
const endDate = ref(queryDate(route.query, 'end_date'))
const granularity = ref<'day' | 'month'>(queryText(route.query, 'granularity') === 'month' ? 'month' : 'day')
const summary = ref<PriceSummary | null>(null)
const trend = ref<PriceTrend | null>(null)
const summaryLoading = ref(false)
const trendLoading = ref(false)
const summaryError = ref<string | null>(null)
const trendError = ref<string | null>(null)
let summaryController: AbortController | null = null
let trendController: AbortController | null = null
let summaryRequest = 0
let trendRequest = 0

const invalidDateRange = computed(() => !dateRangeIsValid(startDate.value, endDate.value))
const latestPriceText = computed(() => {
  if (summaryLoading.value) return '正在加载'
  if (summaryError.value) return '暂时无法获取'
  if (summary.value === null) return '—'
  return summary.value.latest_price === null
    ? '暂无足够历史数据'
    : formatPrice(summary.value.latest_price) + ' 元'
})
const detailsHref = computed(() => {
  const q = new URLSearchParams(compactQuery({
    herb: selection.herbId.value, market: selection.marketId.value,
    origin: selection.originId.value, specification: selection.specificationId.value,
    series: selection.linkedSeriesId.value,
    start_date: startDate.value, end_date: endDate.value,
  }) as Record<string, string>)
  return '/data?' + q.toString()
})
const exportHref = computed(() => {
  const q = new URLSearchParams(compactQuery({
    series_id: selection.seriesId.value, start_date: startDate.value, end_date: endDate.value,
  }) as Record<string, string>)
  return '/api/v1/exports/prices.csv?' + q.toString()
})

function requestParams() {
  return {
    series_id: selection.seriesId.value,
    ...(startDate.value ? { start_date: startDate.value } : {}),
    ...(endDate.value ? { end_date: endDate.value } : {}),
  }
}

function syncUrl(): void {
  if (route.query.source === 'kmzyw' || route.query.source === 'yt1998') return
  void router.replace({ query: compactQuery({
    herb: selection.herbId.value, market: selection.marketId.value,
    origin: selection.originId.value, specification: selection.specificationId.value,
    series: selection.linkedSeriesId.value,
    granularity: granularity.value === 'month' ? 'month' : null,
    start_date: startDate.value, end_date: endDate.value,
  }) })
}

function cancelPriceRequests(): void {
  summaryRequest += 1; trendRequest += 1
  summaryController?.abort(); trendController?.abort()
  summaryController = null; trendController = null
  summaryLoading.value = false; trendLoading.value = false
}

async function loadSummary(): Promise<void> {
  summaryController?.abort(); summary.value = null; summaryError.value = null
  if (selection.seriesId.value === null || invalidDateRange.value) return
  const requestId = ++summaryRequest
  const controller = new AbortController()
  summaryController = controller; summaryLoading.value = true
  try {
    const response = await apiClient.get<PriceSummary>('/prices/summary', {
      params: requestParams(), signal: controller.signal,
    })
    if (requestId === summaryRequest) summary.value = response.data
  } catch (requestError: unknown) {
    if (requestId !== summaryRequest || isRequestCanceled(requestError)) return
    summaryError.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === summaryRequest) {
      summaryLoading.value = false
      if (summaryController === controller) summaryController = null
    }
  }
}

async function loadTrend(): Promise<void> {
  trendController?.abort(); trend.value = null; trendError.value = null
  if (selection.seriesId.value === null || invalidDateRange.value) return
  const requestId = ++trendRequest
  const controller = new AbortController()
  trendController = controller; trendLoading.value = true
  try {
    const response = await apiClient.get<PriceTrend>('/prices/trend', {
      params: { ...requestParams(), granularity: granularity.value }, signal: controller.signal,
    })
    if (requestId === trendRequest) trend.value = response.data
  } catch (requestError: unknown) {
    if (requestId !== trendRequest || isRequestCanceled(requestError)) return
    trendError.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === trendRequest) {
      trendLoading.value = false
      if (trendController === controller) trendController = null
    }
  }
}

function loadPriceData(): void { void loadSummary(); void loadTrend() }
function changeHerb(value: number | null): void { selection.selectHerb(value); syncUrl() }
function changeMarket(value: number | null): void { selection.selectMarket(value); syncUrl() }
function changeOrigin(value: number | null): void { selection.selectOrigin(value); syncUrl() }
function changeSpecification(value: number | null): void { selection.selectSpecification(value); syncUrl() }

function changeGranularity(value: 'day' | 'month'): void {
  if (granularity.value === value) return
  granularity.value = value; syncUrl(); void loadTrend()
}

function changeDates(): void { syncUrl(); loadPriceData() }

function selectRange(r: '1m' | '3m' | '1y' | 'all'): void {
  if (r === 'all') { startDate.value = ''; endDate.value = '' }
  else {
    const end = endDate.value || localIsoDate(new Date())
    endDate.value = end; startDate.value = calendarRangeStart(end, r)
  }
  changeDates()
}

watch(selection.seriesId, () => { cancelPriceRequests(); syncUrl(); loadPriceData() })
onBeforeUnmount(cancelPriceRequests)
</script>

<template>
  <section class="prices-page">
    <header class="page-header">
      <div class="header-text">
        <div class="header-badge">价格查询</div>
        <h1>历史价格</h1>
        <p>按真实市场、产地和规格组合查看价格变化</p>
      </div>
    </header>
    <SourceQuotes history :current-herb="herbs.find(h => h.id === herbId)?.name">

    <div v-if="herbsError" class="alert-card" role="alert">
      <span class="alert-icon" aria-hidden="true">⚠</span>
      <span>{{ herbsError }}</span>
      <button class="btn-sm" type="button" name="重新加载药材" aria-label="重新加载药材" @click="selection.loadHerbs">重新加载</button>
    </div>
    <SeriesFilters
      v-else
      :herbs="herbs"
      :filters="filters"
      :herb-id="herbId"
      :market-id="marketId"
      :origin-id="originId"
      :specification-id="specificationId"
      :loading="herbsLoading || filtersLoading"
      :error="filtersError"
      @update:herb-id="changeHerb"
      @update:market-id="changeMarket"
      @update:origin-id="changeOrigin"
      @update:specification-id="changeSpecification"
      @retry="selection.retryFilters"
    />

    <div class="query-bar" aria-label="时间范围与粒度">
      <div class="query-bar-left">
        <fieldset class="toggle-group" aria-label="价格统计粒度">
          <legend class="sr-only">统计粒度</legend>
          <button type="button" name="日度" :aria-pressed="granularity === 'day'" :class="{ active: granularity === 'day' }" @click="changeGranularity('day')">日度</button>
          <button type="button" name="月度" :aria-pressed="granularity === 'month'" :class="{ active: granularity === 'month' }" @click="changeGranularity('month')">月度</button>
        </fieldset>
        <div class="range-chips" role="group" aria-label="快捷时间范围">
          <button type="button" class="chip" name="近1月" @click="selectRange('1m')">近1月</button>
          <button type="button" class="chip" name="近3月" @click="selectRange('3m')">近3月</button>
          <button type="button" class="chip" name="近1年" @click="selectRange('1y')">近1年</button>
          <button type="button" class="chip" name="全部时间" aria-label="全部时间" @click="selectRange('all')">全部</button>
        </div>
      </div>
      <div class="date-inputs">
        <label class="date-label"><span>开始日期</span><input v-model="startDate" name="开始日期" type="date" @change="changeDates" /></label>
        <span class="date-sep" aria-hidden="true">至</span>
        <label class="date-label"><span>结束日期</span><input v-model="endDate" name="结束日期" type="date" @change="changeDates" /></label>
      </div>
    </div>

    <div v-if="invalidDateRange" class="info-tip is-warning" role="alert">
      <span aria-hidden="true">⚠</span> 开始日期不能晚于结束日期
    </div>
    <div v-else-if="seriesId === null" class="info-tip" role="status">
      <span aria-hidden="true">i</span> 请选择完整的市场、产地和规格
    </div>

    <template v-else>
      <div class="price-banner">
        <div class="price-banner-left">
          <span class="price-banner-label">最新参考价格</span>
          <small v-if="summary?.latest_date" class="price-banner-date">
            实际报价日期 {{ formatChineseDate(summary.latest_date) }}
          </small>
        </div>
        <div class="price-banner-right">
          <strong class="price-banner-value" :class="{ 'is-loading': summaryLoading }">{{ latestPriceText }}</strong>
        </div>
      </div>

      <div v-if="summaryError" class="alert-card" role="alert">
        <span class="alert-icon" aria-hidden="true">⚠</span>
        <span>{{ summaryError }}</span>
        <button class="btn-sm" type="button" name="重新加载价格摘要" aria-label="重新加载价格摘要" @click="loadSummary">重新加载</button>
      </div>
      <div v-else-if="summaryLoading" class="loading-strip" role="status">
        <span class="loading-dot"></span>价格摘要加载中
      </div>
      <PriceSummaryGrid v-else-if="summary" :summary="summary" />

      <SeriesAnalysis :key="seriesId" :series-id="seriesId" />
      <PriceHistoryChart
        :trend="trend"
        :granularity="granularity"
        :loading="trendLoading"
        :error="trendError"
        @retry="loadTrend"
      />

      <SeriesProfile v-if="seriesId" :key="seriesId" :series-id="seriesId" />
      <nav class="action-row" aria-label="价格数据相关操作">
        <a class="action-link" :href="detailsHref" name="查看同条件数据明细">查看同条件数据明细</a>
        <a class="action-link action-link--primary" :href="exportHref" name="导出当前价格数据">导出当前价格数据</a>
        <a class="action-link" :href="exportHref.replace('prices.csv','prices.xlsx')" title="Excel (.xlsx)">导出电子表格</a>
        <a class="action-link" :href="'/anomalies?herb='+herbId+'&series='+seriesId">查看该品规异动</a>
        <a class="action-link" :href="'/workspace?series='+seriesId">关注该品规</a>
      </nav>
    </template>
    </SourceQuotes>
  </section>
</template>

<style scoped>
.prices-page { display: grid; gap: var(--space-6); }
.page-header { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); }
.header-badge { display: inline-block; margin-bottom: var(--space-2); padding: 3px 10px; border-radius: var(--radius-md); border: 1px solid var(--color-primary-200); background: var(--color-primary-soft); font-size: var(--text-xs); font-weight: var(--font-semibold); color: var(--color-primary-dark); letter-spacing: normal; }
.header-text h1 { margin: 0 0 var(--space-1); font-family: var(--font-serif); font-size: clamp(1.6rem, 4vw, 2.4rem); color: var(--color-ink); }
.header-text p { margin: 0; font-size: var(--text-sm); color: var(--color-muted-strong); }
.alert-card { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; padding: var(--space-4) var(--space-5); border: 1px solid #fde68a; border-radius: var(--radius-lg); background: #fffbeb; font-size: var(--text-sm); color: #92400e; }
.alert-icon { font-size: var(--text-base); flex-shrink: 0; }
.btn-sm { padding: 6px 16px; border: 1px solid currentColor; border-radius: var(--radius-md); background: transparent; color: inherit; font-size: var(--text-xs); font-weight: var(--font-semibold); cursor: pointer; }
.btn-sm:hover { background: rgba(0,0,0,.06); }
.query-bar { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-4); padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-xl); background: var(--color-surface); box-shadow: var(--shadow-xs); }
.query-bar-left { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.toggle-group { display: flex; gap: 3px; padding: 3px; margin: 0; border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-canvas); }
.toggle-group legend { display: none; }
.toggle-group button { min-height: 34px; padding: 0 var(--space-4); border: 0; border-radius: var(--radius-md); background: transparent; color: var(--color-muted-strong); font-size: var(--text-sm); font-weight: var(--font-semibold); cursor: pointer; transition: background var(--duration-fast), color var(--duration-fast); }
.toggle-group button.active, .toggle-group button[aria-pressed='true'] { background: var(--color-primary); color: #fff; box-shadow: var(--shadow-xs); }
.range-chips { display: flex; gap: var(--space-1); }
.chip { min-height: 34px; padding: 0 var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-surface); color: var(--color-muted-strong); font-size: var(--text-sm); font-weight: var(--font-semibold); cursor: pointer; transition: background var(--duration-fast), color var(--duration-fast), border-color var(--duration-fast); }
.chip:hover { border-color: var(--color-primary); color: var(--color-primary-dark); background: var(--color-primary-soft); }
.date-inputs { display: flex; align-items: center; gap: var(--space-2); margin-left: auto; }
.date-sep { font-size: var(--text-xs); color: var(--color-muted); }
.date-label { display: grid; gap: var(--space-1); font-size: var(--text-xs); font-weight: var(--font-semibold); color: var(--color-muted-strong); }
.date-label input { min-height: 38px; padding: 0 var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-canvas); color: var(--color-ink); font-size: var(--text-sm); }
.date-label input:focus { border-color: var(--color-primary); outline: none; box-shadow: 0 0 0 3px var(--color-primary-100); }
.info-tip { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-3) var(--space-5); border-radius: var(--radius-lg); background: var(--color-canvas-deep); font-size: var(--text-sm); color: var(--color-muted-strong); border: 1px solid var(--color-line); }
.info-tip.is-warning { background: #fffbeb; border-color: #fde68a; color: #92400e; }
.price-banner { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); padding: var(--space-5) var(--space-6); border-radius: var(--radius-xl); background: var(--color-primary); color: #fff; }
.price-banner-left { display: grid; gap: var(--space-1); }
.price-banner-label { font-size: var(--text-sm); font-weight: var(--font-semibold); opacity: .8; letter-spacing: normal; }
.price-banner-date { font-size: var(--text-xs); color: rgba(255,255,255,.6); }
.price-banner-value { font-variant-numeric: tabular-nums; font-size: var(--text-2xl); font-weight: var(--font-bold); }
.price-banner-value.is-loading { opacity: .5; }
.loading-strip { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-4) var(--space-5); border-radius: var(--radius-lg); background: var(--color-surface); border: 1px solid var(--color-line); font-size: var(--text-sm); color: var(--color-muted); }
.loading-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--color-primary); animation: blink-dot 1s infinite; }
@keyframes blink-dot { 0%, 100% { opacity: 1; } 50% { opacity: .2; } }
.action-row { display: flex; flex-wrap: wrap; gap: var(--space-3); }
.action-link { padding: var(--space-3) var(--space-5); border: 1.5px solid var(--color-primary); border-radius: var(--radius-md); color: var(--color-primary-dark); font-size: var(--text-sm); font-weight: var(--font-semibold); text-decoration: none; transition: background var(--duration-fast), color var(--duration-fast); }
.action-link:hover { background: var(--color-primary-soft); }
.action-link--primary { background: var(--color-primary); color: #fff; }
.action-link--primary:hover { background: var(--color-primary-dark); border-color: var(--color-primary-dark); }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }
@media (max-width: 640px) {
  .query-bar { flex-direction: column; align-items: stretch; }
  .date-inputs { flex-direction: column; margin-left: 0; }
  .date-sep { display: none; }
  .price-banner { flex-direction: column; align-items: flex-start; }
  .action-row { flex-direction: column; }
  .action-link { text-align: center; }
}
</style>
