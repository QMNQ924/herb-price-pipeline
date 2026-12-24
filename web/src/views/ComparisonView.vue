<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type {
  MarketComparison as MarketComparisonData,
  MultiMarketTrendSeries,
  PriceTrend,
} from '../api/types'
import MarketComparison from '../components/MarketComparison.vue'
import MultiMarketTrendChart from '../components/MultiMarketTrendChart.vue'
import SeriesFilters from '../components/SeriesFilters.vue'
import { useSeriesSelection } from '../composables/useSeriesSelection'
import { compactQuery, dateRangeIsValid, queryDate } from '../lib/exploration'
import { formatPrice } from '../lib/format-price'

const route = useRoute()
const router = useRouter()
const selection = useSeriesSelection({ showMarket: false })
const {
  herbs, filters, herbId, originId, specificationId, seriesId,
  herbsLoading, filtersLoading, herbsError, filtersError,
} = selection
const startDate = ref(queryDate(route.query, 'start_date'))
const endDate = ref(queryDate(route.query, 'end_date'))
const comparison = ref<MarketComparisonData | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const marketTrends = ref<MultiMarketTrendSeries[]>([])
const trendLoading = ref(false)
const trendError = ref<string | null>(null)
let controller: AbortController | null = null
let latestRequest = 0
let trendController: AbortController | null = null
let latestTrendRequest = 0

const invalidDateRange = computed(() => !dateRangeIsValid(startDate.value, endDate.value))
const comparableSeries = computed(() => {
  if (selection.originId.value === null || selection.specificationId.value === null) return []
  const matching = (selection.filters.value?.combinations ?? []).filter((combination) => (
    combination.origin_id === selection.originId.value
    && combination.specification_id === selection.specificationId.value
  ))
  const uniqueBySeries = new Map(matching.map((combination) => [combination.series_id, combination]))
  return [...uniqueBySeries.values()]
})

function syncUrl(): void {
  void router.replace({ query: compactQuery({
    herb: selection.herbId.value,
    origin: selection.originId.value,
    specification: selection.specificationId.value,
    start_date: startDate.value,
    end_date: endDate.value,
  }) })
}

function cancelRequest(): void {
  latestRequest += 1
  controller?.abort()
  controller = null
  loading.value = false
}

function cancelTrendRequest(): void {
  latestTrendRequest += 1
  trendController?.abort()
  trendController = null
  trendLoading.value = false
}

async function loadComparison(): Promise<void> {
  cancelRequest()
  comparison.value = null
  error.value = null
  if (
    selection.herbId.value === null
    || selection.originId.value === null
    || selection.specificationId.value === null
    || invalidDateRange.value
  ) return

  const requestId = ++latestRequest
  const requestController = new AbortController()
  controller = requestController
  loading.value = true
  try {
    const response = await apiClient.get<MarketComparisonData>('/prices/market-comparison', {
      params: {
        herb_id: selection.herbId.value,
        origin_id: selection.originId.value,
        specification_id: selection.specificationId.value,
        ...(startDate.value ? { start_date: startDate.value } : {}),
        ...(endDate.value ? { end_date: endDate.value } : {}),
      },
      signal: requestController.signal,
    })
    if (requestId === latestRequest) comparison.value = response.data
  } catch (requestError: unknown) {
    if (requestId !== latestRequest || isRequestCanceled(requestError)) return
    error.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === latestRequest) {
      loading.value = false
      if (controller === requestController) controller = null
    }
  }
}

async function loadMarketTrends(): Promise<void> {
  cancelTrendRequest()
  marketTrends.value = []
  trendError.value = null
  if (comparableSeries.value.length < 2 || invalidDateRange.value) return

  const requestId = ++latestTrendRequest
  const requestController = new AbortController()
  trendController = requestController
  trendLoading.value = true
  const series = comparableSeries.value
  try {
    const responses = await Promise.all(series.map((combination) => (
      apiClient.get<PriceTrend>('/prices/trend', {
        params: {
          series_id: combination.series_id,
          ...(startDate.value ? { start_date: startDate.value } : {}),
          ...(endDate.value ? { end_date: endDate.value } : {}),
          granularity: 'day',
        },
        signal: requestController.signal,
      })
    )))
    if (requestId !== latestTrendRequest) return
    marketTrends.value = responses.map((response, index) => ({
      series_id: series[index].series_id,
      market_id: series[index].market_id,
      market_name: series[index].market_name,
      points: response.data.points,
    }))
  } catch (requestError: unknown) {
    if (requestId !== latestTrendRequest || isRequestCanceled(requestError)) return
    requestController.abort()
    trendError.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === latestTrendRequest) {
      trendLoading.value = false
      if (trendController === requestController) trendController = null
    }
  }
}

function loadComparisonData(): void {
  void loadComparison()
  void loadMarketTrends()
}

function changeHerb(value: number | null): void { selection.selectHerb(value); syncUrl() }
function changeOrigin(value: number | null): void { selection.selectOrigin(value); syncUrl() }
function changeSpecification(value: number | null): void { selection.selectSpecification(value); syncUrl() }
function changeDates(): void { syncUrl(); loadComparisonData() }

watch(selection.seriesId, () => {
  syncUrl()
  loadComparisonData()
})

onBeforeUnmount(() => {
  cancelRequest()
  cancelTrendRequest()
})
</script>

<template>
  <section class="comparison-page">
    <header class="page-heading">
      <p class="eyebrow">同维度比较</p>
      <h1>市场对比</h1>
      <p>仅比较药材、产地与规格完全一致的同日行情</p>
    </header>

    <div v-if="herbsError" class="state-card" role="alert">
      <span>{{ herbsError }}</span>
      <button type="button" name="重新加载药材" @click="selection.loadHerbs">重新加载</button>
    </div>
    <SeriesFilters
      v-else
      :herbs="herbs"
      :filters="filters"
      :herb-id="herbId"
      :market-id="null"
      :origin-id="originId"
      :specification-id="specificationId"
      :show-market="false"
      :loading="herbsLoading || filtersLoading"
      :error="filtersError"
      @update:herb-id="changeHerb"
      @update:origin-id="changeOrigin"
      @update:specification-id="changeSpecification"
      @retry="selection.retryFilters"
    />

    <section class="date-tools" aria-label="市场对比时间范围">
      <label>开始日期<input v-model="startDate" name="开始日期" type="date" @change="changeDates" /></label>
      <label>结束日期<input v-model="endDate" name="结束日期" type="date" @change="changeDates" /></label>
    </section>

    <p v-if="invalidDateRange" class="state-card" role="alert">开始日期不能晚于结束日期</p>
    <p v-else-if="seriesId === null" class="state-card" role="status">请选择完整的产地和规格</p>
    <div v-else-if="error" class="state-card" role="alert">
      <span>{{ error }}</span>
      <button type="button" name="重新加载市场对比" @click="loadComparison">重新加载</button>
    </div>
    <p v-else-if="loading" class="state-card" role="status">市场对比加载中</p>
    <template v-else-if="comparison">
      <section v-if="comparison.comparison_date" class="comparison-metrics" aria-label="市场对比摘要">
        <article><span>最高价</span><strong>{{ formatPrice(comparison.highest_price) }} 元</strong></article>
        <article><span>最低价</span><strong>{{ formatPrice(comparison.lowest_price) }} 元</strong></article>
        <article><span>价差</span><strong>{{ formatPrice(comparison.spread) }} 元</strong></article>
      </section>
      <MarketComparison :comparison="comparison" show-date />
    </template>

    <article v-if="seriesId !== null && !invalidDateRange" class="trend-card" aria-labelledby="market-trend-title">
      <header>
        <p class="eyebrow">历史走势</p>
        <h2 id="market-trend-title">多市场价格趋势</h2>
      </header>
      <div v-if="trendError" class="trend-state" role="alert">
        <span>{{ trendError }}</span>
        <button type="button" name="重新加载多市场趋势" @click="loadMarketTrends">重新加载</button>
      </div>
      <p v-else-if="trendLoading" class="trend-state" role="status">多市场趋势加载中</p>
      <p v-else-if="comparableSeries.length < 2 || marketTrends.every((item) => item.points.length === 0)" class="trend-state" role="status">暂无同规格跨市场趋势数据</p>
      <MultiMarketTrendChart v-else :series="marketTrends" />
    </article>
  </section>
</template>

<style scoped>
.comparison-page { display: grid; gap: var(--space-6); }
.page-heading h1, .page-heading p { margin: 0; }
.page-heading h1 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: clamp(1.8rem, 5vw, 2.6rem); }
.page-heading p:last-child { margin-top: var(--space-2); color: var(--color-muted-strong); }
.eyebrow { color: var(--color-primary-dark); font-size: var(--text-sm); letter-spacing: normal; }
.date-tools { display: flex; gap: var(--space-4); padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); }
.date-tools label { display: grid; gap: var(--space-2); color: var(--color-muted-strong); font-size: var(--text-sm); font-weight: 600; }
.date-tools input { min-height: 42px; padding: 0 var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-control); }
.state-card { display: flex; min-height: 86px; align-items: center; justify-content: center; flex-wrap: wrap; gap: var(--space-4); margin: 0; padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); color: var(--color-muted-strong); text-align: center; }
.state-card button { padding: var(--space-2) var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
.comparison-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-4); }
.comparison-metrics article { display: grid; gap: var(--space-2); padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); box-shadow: var(--shadow-card); }
.comparison-metrics span { color: var(--color-muted-strong); font-size: var(--text-sm); }
.comparison-metrics strong { font-size: var(--text-xl); }
.trend-card { min-width: 0; padding: var(--space-6); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); box-shadow: var(--shadow-card); }
.trend-card header h2, .trend-card header p, .trend-state { margin: 0; }
.trend-card header h2 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: var(--text-xl); }
.trend-state { display: flex; min-height: 260px; align-items: center; justify-content: center; flex-wrap: wrap; gap: var(--space-4); color: var(--color-muted-strong); text-align: center; }
.trend-state button { padding: var(--space-2) var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
@media (max-width: 560px) { .date-tools { flex-direction: column; } .date-tools input { width: 100%; } .comparison-metrics { grid-template-columns: minmax(0, 1fr); } }
</style>
