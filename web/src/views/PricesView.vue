<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { PriceSummary, PriceTrend } from '../api/types'
import PriceHistoryChart from '../components/PriceHistoryChart.vue'
import PriceSummaryGrid from '../components/PriceSummaryGrid.vue'
import SeriesFilters from '../components/SeriesFilters.vue'
import { useSeriesSelection } from '../composables/useSeriesSelection'
import { formatPrice } from '../lib/format-price'
import {
  calendarRangeStart,
  compactQuery,
  dateRangeIsValid,
  formatChineseDate,
  localIsoDate,
  queryDate,
  queryText,
} from '../lib/exploration'

const route = useRoute()
const router = useRouter()
const selection = useSeriesSelection()
const {
  herbs, filters, herbId, marketId, originId, specificationId, seriesId,
  herbsLoading, filtersLoading, herbsError, filtersError,
} = selection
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
    : `${formatPrice(summary.value.latest_price)} 元`
})
const detailsHref = computed(() => `/data?${new URLSearchParams(compactQuery({
  herb: selection.herbId.value,
  market: selection.marketId.value,
  origin: selection.originId.value,
  specification: selection.specificationId.value,
  start_date: startDate.value,
  end_date: endDate.value,
}) as Record<string, string>).toString()}`)
const exportHref = computed(() => `/api/v1/exports/prices.csv?${new URLSearchParams(compactQuery({
  series_id: selection.seriesId.value,
  start_date: startDate.value,
  end_date: endDate.value,
}) as Record<string, string>).toString()}`)

function requestParams() {
  return {
    series_id: selection.seriesId.value,
    ...(startDate.value ? { start_date: startDate.value } : {}),
    ...(endDate.value ? { end_date: endDate.value } : {}),
  }
}

function syncUrl(): void {
  void router.replace({
    query: compactQuery({
      herb: selection.herbId.value,
      market: selection.marketId.value,
      origin: selection.originId.value,
      specification: selection.specificationId.value,
      granularity: granularity.value === 'month' ? 'month' : null,
      start_date: startDate.value,
      end_date: endDate.value,
    }),
  })
}

function cancelPriceRequests(): void {
  summaryRequest += 1
  trendRequest += 1
  summaryController?.abort()
  trendController?.abort()
  summaryController = null
  trendController = null
  summaryLoading.value = false
  trendLoading.value = false
}

async function loadSummary(): Promise<void> {
  summaryController?.abort()
  summary.value = null
  summaryError.value = null
  if (selection.seriesId.value === null || invalidDateRange.value) return
  const requestId = ++summaryRequest
  const controller = new AbortController()
  summaryController = controller
  summaryLoading.value = true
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
  trendController?.abort()
  trend.value = null
  trendError.value = null
  if (selection.seriesId.value === null || invalidDateRange.value) return
  const requestId = ++trendRequest
  const controller = new AbortController()
  trendController = controller
  trendLoading.value = true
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

function loadPriceData(): void {
  void loadSummary()
  void loadTrend()
}

function changeHerb(value: number | null): void { selection.selectHerb(value); syncUrl() }
function changeMarket(value: number | null): void { selection.selectMarket(value); syncUrl() }
function changeOrigin(value: number | null): void { selection.selectOrigin(value); syncUrl() }
function changeSpecification(value: number | null): void { selection.selectSpecification(value); syncUrl() }

function changeGranularity(value: 'day' | 'month'): void {
  if (granularity.value === value) return
  granularity.value = value
  syncUrl()
  void loadTrend()
}

function changeDates(): void {
  syncUrl()
  loadPriceData()
}

function selectRange(range: '1m' | '3m' | '1y' | 'all'): void {
  if (range === 'all') {
    startDate.value = ''
    endDate.value = ''
  } else {
    const end = endDate.value || localIsoDate(new Date())
    endDate.value = end
    startDate.value = calendarRangeStart(end, range)
  }
  changeDates()
}

watch(selection.seriesId, () => {
  cancelPriceRequests()
  syncUrl()
  loadPriceData()
})

onBeforeUnmount(cancelPriceRequests)
</script>

<template>
  <section class="exploration-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">行情查询</p>
        <h1>历史价格</h1>
        <p>按真实市场、产地和规格组合查看价格变化</p>
      </div>
    </header>

    <div v-if="herbsError" class="page-error" role="alert">
      <span>{{ herbsError }}</span>
      <button type="button" name="重新加载药材" @click="selection.loadHerbs">重新加载</button>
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

    <section class="query-tools" aria-label="价格查询时间与粒度">
      <div class="granularity" role="group" aria-label="价格统计粒度">
        <button type="button" name="日度" :aria-pressed="granularity === 'day'" @click="changeGranularity('day')">日度</button>
        <button type="button" name="月度" :aria-pressed="granularity === 'month'" @click="changeGranularity('month')">月度</button>
      </div>
      <div class="quick-ranges" role="group" aria-label="快捷时间范围">
        <button type="button" name="近1月" @click="selectRange('1m')">1月</button>
        <button type="button" name="近3月" @click="selectRange('3m')">3月</button>
        <button type="button" name="近1年" @click="selectRange('1y')">1年</button>
        <button type="button" name="全部时间" @click="selectRange('all')">全部</button>
      </div>
      <label>开始日期<input v-model="startDate" name="开始日期" type="date" @change="changeDates" /></label>
      <label>结束日期<input v-model="endDate" name="结束日期" type="date" @change="changeDates" /></label>
    </section>

    <p v-if="invalidDateRange" class="guidance" role="alert">开始日期不能晚于结束日期</p>
    <p v-else-if="seriesId === null" class="guidance" role="status">请选择完整的市场、产地和规格</p>

    <template v-else>
      <p class="latest-price">
        <span>
          近期参考价格
          <small v-if="summary?.latest_date">实际报价日期 {{ formatChineseDate(summary.latest_date) }}</small>
        </span>
        <strong>{{ latestPriceText }}</strong>
      </p>
      <div v-if="summaryError" class="local-error" role="alert">
        <span>{{ summaryError }}</span>
        <button type="button" name="重新加载价格摘要" @click="loadSummary">重新加载</button>
      </div>
      <p v-else-if="summaryLoading" class="local-status" role="status">价格摘要加载中</p>
      <PriceSummaryGrid v-else-if="summary" :summary="summary" />

      <PriceHistoryChart
        :trend="trend"
        :granularity="granularity"
        :loading="trendLoading"
        :error="trendError"
        @retry="loadTrend"
      />

      <nav class="related-actions" aria-label="相关价格数据操作">
        <a :href="detailsHref" name="查看同条件数据明细">查看同条件数据明细</a>
        <a :href="exportHref" name="导出当前价格数据">导出当前价格数据</a>
      </nav>
    </template>
  </section>
</template>

<style scoped>
.exploration-page { display: grid; gap: var(--space-6); }
.page-heading h1, .page-heading p, .eyebrow, .latest-price { margin: 0; }
.page-heading h1 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: clamp(1.8rem, 5vw, 2.6rem); }
.page-heading p:not(.eyebrow) { margin-top: var(--space-2); color: var(--color-muted-strong); }
.eyebrow { color: var(--color-primary-dark); font-size: var(--text-sm); letter-spacing: .08em; }
.query-tools { display: flex; align-items: end; flex-wrap: wrap; gap: var(--space-4); padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); }
.query-tools label { display: grid; gap: var(--space-2); color: var(--color-muted-strong); font-size: var(--text-sm); font-weight: 600; }
.query-tools input { min-height: 42px; padding: 0 var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-control); color: var(--color-ink); }
.granularity, .quick-ranges { display: flex; gap: var(--space-1); padding: 3px; border: 1px solid var(--color-line); border-radius: 999px; background: var(--color-canvas); }
.granularity button, .quick-ranges button { min-height: 36px; padding: 0 var(--space-3); border: 0; border-radius: 999px; background: transparent; color: var(--color-muted-strong); cursor: pointer; }
.granularity button[aria-pressed='true'] { background: var(--color-primary-dark); color: #fff; }
.guidance, .local-status, .local-error, .page-error { margin: 0; padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); color: var(--color-muted-strong); text-align: center; }
.local-error, .page-error { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: var(--space-4); }
.local-error button, .page-error button { padding: var(--space-2) var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
.latest-price { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-4); padding: var(--space-5); border-radius: var(--radius-card); background: var(--color-ink); color: #fff; }
.latest-price strong { font-size: var(--text-xl); }
.latest-price span { display: grid; gap: var(--space-1); }
.latest-price small { color: rgba(255,255,255,.76); font-size: var(--text-sm); }
.related-actions { display: flex; flex-wrap: wrap; gap: var(--space-3); }
.related-actions a { padding: var(--space-3) var(--space-5); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); color: var(--color-primary-dark); text-decoration: none; }
.related-actions a:last-child { background: var(--color-primary-dark); color: #fff; }
@media (max-width: 560px) { .query-tools { align-items: stretch; flex-direction: column; } .query-tools label, .query-tools input { width: 100%; } .granularity, .quick-ranges { justify-content: center; } .latest-price { align-items: flex-start; flex-direction: column; } }
</style>
