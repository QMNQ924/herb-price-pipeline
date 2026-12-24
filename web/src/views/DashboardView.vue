<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { DashboardPayload, DashboardTrend, HerbOverviewItem, MarketComparison as MarketComparisonData, TrendRange } from '../api/types'
import EmptyPanel from '../components/EmptyPanel.vue'
import HerbSelector from '../components/HerbSelector.vue'
import HomeShowcase from '../components/HomeShowcase.vue'
import LoadingPanel from '../components/LoadingPanel.vue'
import MarketComparison from '../components/MarketComparison.vue'
import MarketBreadth from '../components/MarketBreadth.vue'
import MarketNewsPanel from '../components/MarketNewsPanel.vue'
import PredictionFeatureCard from '../components/PredictionFeatureCard.vue'
import PriceMetricCard from '../components/PriceMetricCard.vue'
import PriceTrendChart from '../components/PriceTrendChart.vue'
import { marketNews } from '../data/market-news'
import { formatPrice } from '../lib/format-price'
import { useMarketStore } from '../stores/market'

const market = useMarketStore()
const dashboard = ref<DashboardPayload | null>(null)
const range = ref<TrendRange>('all')
const pageLoading = ref(false)
const pageError = ref<string | null>(null)
const trendLoading = ref(false)
const trendError = ref<string | null>(null)
let requestController: AbortController | null = null
let latestRequest = 0

const emptyTrend: DashboardTrend = { range: 'all', points: [], currency: 'CNY', display_unit: '元' }
const emptyComparison: MarketComparisonData = {
  comparison_date: null, markets: [], highest_price: null, lowest_price: null,
  spread: null, reason: null, currency: 'CNY', display_unit: '元',
}

const featuredHerbNames = ['党参', '黄芪', '当归', '甘草', '白术', '茯苓', '麦冬', '金银花']
// The overview covers the full catalog. Keep it during selection changes to avoid flashing empty cards.
const overview = ref<HerbOverviewItem[]>([])
const ranked = computed(() => dashboard.value?.ranking.items ?? [])
const rankingItems = computed(() => ranked.value.filter(r => Number(r.change_percent) !== 0).slice(0, 15))
const flatCount = computed(() => ranked.value.filter(r => Number(r.change_percent) === 0).length)
const leaders = computed(() => [
  { title: '涨幅榜', items: ranked.value.filter(r => Number(r.change_percent) > 0).slice(0, 3) },
  { title: '跌幅榜', items: ranked.value.filter(r => Number(r.change_percent) < 0).reverse().slice(0, 3) },
])
const markets = computed(() => [...(dashboard.value?.market_comparison.markets ?? [])]
  .sort((a, b) => Number(b.price) - Number(a.price)))
const featuredOverview = computed(() => featuredHerbNames
  .map(name => dashboard.value?.herb_overview.find(item => item.herb_name === name && item.latest_price !== null))
  .filter((item): item is HerbOverviewItem => item !== undefined))

const metrics = computed(() => {
  const summary = dashboard.value?.summary
  const comparison = dashboard.value?.market_comparison
  return [
    {
      label: '最新参考价格',
      value: summary?.latest_price == null ? null : formatPrice(summary.latest_price),
      suffix: summary?.latest_price == null ? '' : '元',
      tone: 'neutral' as const,
    },
    {
      label: '近7日涨跌',
      value: formatPercent(summary?.change_7d_percent ?? null),
      suffix: '',
      tone: percentTone(summary?.change_7d_percent ?? null),
    },
    {
      label: '近30日涨跌',
      value: formatPercent(summary?.change_30d_percent ?? null),
      suffix: '',
      tone: percentTone(summary?.change_30d_percent ?? null),
    },
    {
      label: '市场最高价差',
      value: comparison?.spread == null ? null : formatPrice(comparison.spread),
      suffix: comparison?.spread == null ? '' : '元',
      tone: 'neutral' as const,
    },
  ]
})

function formatDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  return year + '年' + month + '月' + day + '日'
}

function formatPercent(value: string | null): string | null {
  if (value === null) return null
  const numeric = Number(value)
  return (numeric > 0 ? '+' : '') + value + '%'
}

function percentTone(value: string | null): 'up' | 'down' | 'neutral' {
  if (value === null || Number(value) === 0) return 'neutral'
  return Number(value) > 0 ? 'up' : 'down'
}

async function loadDashboard(options: { preserveSections: boolean } = { preserveSections: false }): Promise<void> {
  const herbId = market.currentHerbId
  if (herbId === null) return
  const requestId = ++latestRequest
  requestController?.abort()
  const controller = new AbortController()
  requestController = controller
  if (options.preserveSections && dashboard.value) {
    trendLoading.value = true; trendError.value = null
  } else {
    pageLoading.value = true; pageError.value = null
  }
  try {
    const response = await apiClient.get<DashboardPayload>('/dashboard', {
      params: { herb_id: herbId, trend_range: range.value },
      signal: controller.signal,
    })
    if (requestId !== latestRequest) return
    if (options.preserveSections && dashboard.value) {
      dashboard.value = { ...dashboard.value, trend: response.data.trend }
    } else {
      overview.value = response.data.herb_overview
      dashboard.value = response.data
    }
  } catch (requestError: unknown) {
    if (requestId !== latestRequest || isRequestCanceled(requestError)) return
    const message = normalizeApiFailure(requestError).message
    if (options.preserveSections && dashboard.value) trendError.value = message
    else pageError.value = message
  } finally {
    if (requestId === latestRequest) {
      pageLoading.value = false; trendLoading.value = false
      if (requestController === controller) requestController = null
    }
  }
}

function selectHerb(herbId: number | null): void {
  if (herbId !== null) market.setCurrentHerb(herbId)
}

function selectRange(nextRange: TrendRange): void {
  if (range.value === nextRange) return
  range.value = nextRange
  void loadDashboard({ preserveSections: true })
}

function retryTrend(): void { void loadDashboard({ preserveSections: true }) }

async function retryPage(): Promise<void> {
  if (market.error || market.herbs.length === 0) { await market.loadHerbs(); return }
  await loadDashboard()
}

watch(
  () => market.currentHerbId,
  (herbId, previousHerbId) => {
    if (herbId === null || herbId === previousHerbId) return
    dashboard.value = null; pageError.value = null; trendError.value = null; range.value = 'all'
    void loadDashboard()
  },
)

onMounted(() => {
  if (market.herbs.length === 0) void market.loadHerbs()
  else if (market.currentHerbId !== null) void loadDashboard()
})

onBeforeUnmount(() => {
  latestRequest += 1; requestController?.abort(); requestController = null
  market.cancelHerbLoad()
})
</script>

<template>
  <section class="dashboard-page">
    <HomeShowcase :herbs="market.herbs" :overview="overview" :active-id="market.currentHerbId" @select="selectHerb" />

    <div id="market-details" class="market-details">
      <LoadingPanel v-if="(market.loading || pageLoading) && !dashboard" message="行情数据加载中" />
      <EmptyPanel v-else-if="market.error || pageError" :message="market.error ?? pageError ?? '暂无数据'">
        <button class="btn-retry" name="重新加载首页" @click="retryPage">重新加载</button>
      </EmptyPanel>
      <EmptyPanel v-else-if="!market.loading && !market.herbs.length" message="暂无公开药材" />

      <section v-if="dashboard" class="market-pulse" aria-label="涨跌榜与市场价差">
        <article v-for="board in leaders" :key="board.title">
          <h2>近30日{{ board.title }}</h2>
          <ol>
            <li v-for="item in board.items" :key="item.herb_id">
              <button class="name" @click="selectHerb(item.herb_id)">{{ item.herb_name }}</button>
              <span>{{ formatPrice(item.latest_price) }} 元</span>
              <strong :class="'is-' + percentTone(item.change_percent)">{{ formatPercent(item.change_percent) }}</strong>
            </li>
            <li v-if="!board.items.length">暂无上榜药材</li>
          </ol>
        </article>
        <article class="spreads">
          <h2>{{ dashboard.herb.name }}市场价差</h2>
          <ul v-if="markets.length > 1 && dashboard.market_comparison.spread !== null">
            <li>最高 · {{ markets[0].market_name }}<span>{{ formatPrice(markets[0].price) }} 元</span></li>
            <li>最低 · {{ markets[markets.length - 1].market_name }}<span>{{ formatPrice(markets[markets.length - 1].price) }} 元</span></li>
            <li>相差<strong>{{ formatPrice(dashboard.market_comparison.spread) }} 元</strong></li>
          </ul>
          <p v-else>暂无同规格跨市场数据</p>
        </article>
      </section>

      <section class="metrics-section" aria-label="核心价格指标">
        <header class="section-heading">
          <h2>{{ market.currentHerb?.name ? market.currentHerb.name + ' · 核心指标' : '核心指标' }}</h2>
          <HerbSelector :model-value="market.currentHerbId" :herbs="market.herbs" :loading="market.loading"
            @update:model-value="selectHerb" />
        </header>
        <div v-if="dashboard || market.error || pageError" class="metrics-grid" data-testid="metrics">
          <PriceMetricCard v-for="metric in metrics" :key="metric.label" v-bind="metric" />
        </div>
      </section>

      <template v-if="dashboard || market.error || pageError">
        <section class="charts-section" aria-label="行情图表">
          <PriceTrendChart :trend="dashboard?.trend ?? emptyTrend" :range="range" :loading="trendLoading"
            :error="trendError" @update:range="selectRange" @retry="retryTrend" />
          <MarketComparison :comparison="dashboard?.market_comparison ?? emptyComparison" />
          <PredictionFeatureCard :prediction="dashboard?.prediction ?? null" :herb-id="market.currentHerbId" />
        </section>

        <MarketBreadth />
        <section class="lower-section">
          <article aria-labelledby="ranking-title">
            <h2 id="ranking-title">近期涨跌排名</h2>
            <div class="table-head"><span>药材</span><span>报价（元）</span><span>近30日涨跌</span></div>
            <ol v-if="ranked.length">
              <li v-for="item in rankingItems" :key="item.herb_id" class="ranking-item">
                <RouterLink class="rank-name" :to="'/prices?herb=' + item.herb_id + '&series=' + item.series_id">{{ item.herb_name }}</RouterLink>
                <span>{{ formatPrice(item.latest_price) }}</span>
                <strong :class="'is-' + percentTone(item.change_percent)">{{ formatPercent(item.change_percent) }}</strong>
              </li>
              <li v-if="flatCount" class="flat-count">{{ flatCount }} 味持平</li>
            </ol>
            <p v-else>暂无可排行数据</p>
          </article>
          <div class="market-sidebar">
            <article aria-labelledby="overview-title">
              <header class="section-heading">
                <h2 id="overview-title">主打药材行情概览</h2>
                <RouterLink class="overview-all" to="/prices">全部行情 →</RouterLink>
              </header>
              <div v-if="featuredOverview.length" class="overview-grid">
                <RouterLink v-for="item in featuredOverview" :key="item.herb_id"
                  :to="'/prices?herb=' + item.herb_id + '&series=' + item.series_id" class="overview-item">
                  <span class="overview-name">{{ item.herb_name }}</span>
                  <span>{{ formatPrice(item.latest_price!) }} 元</span>
                </RouterLink>
              </div>
              <p v-else>暂无主打药材报价</p>
            </article>
            <MarketNewsPanel :items="marketNews" />
          </div>
        </section>
      </template>
      <footer class="source">
        <p>数据来源：中药材天地网<span v-if="dashboard?.data_as_of"> · 数据截至 {{ formatDate(dashboard.data_as_of) }}</span></p>
        <p>价格口径：按所列市场、产地和规格展示原始报价，单位为元。</p>
        <p>行情与预测仅供研究参考，不构成交易建议。</p>
      </footer>
    </div>
  </section>
</template>

<style scoped>
.market-details { max-width: var(--content-max); width: calc(100% - 48px); margin: 56px auto 0; display: grid; gap: 64px; font-variant-numeric: tabular-nums; }
.market-details > *, article, .market-sidebar { min-width: 0; }
h2 { font: 700 24px/1.4 var(--font-serif); margin: 0; }
a, .name { text-decoration: none; color: inherit; }
.name { text-align: left; background: none; border: none; padding: 0; font: inherit; cursor: pointer; }
a:hover, .name:hover { text-decoration: underline; color: var(--color-primary); }
.market-pulse { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 48px; border-top: 2px solid var(--color-primary); padding-top: 20px; }
ul, ol { padding: 0; margin: 0; list-style: none; }
.market-pulse h2 { margin-bottom: 12px; font-size: 22px; }
li, .table-head { display: grid; grid-template-columns: 1fr 1fr 1fr; align-items: center; padding: 12px 0; border-bottom: 1px solid var(--color-line); font-size: 15px; }
li span, li strong, .table-head span:not(:first-child) { text-align: right; }
.spreads li { grid-template-columns: 2fr 1fr; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 20px; }
.section-heading :deep(.herb-selector) { display: flex; align-items: center; gap: 12px; width: auto; min-width: 0; }
.section-heading :deep(.selector-label) { color: var(--color-ink); font-size: 14px; letter-spacing: normal; }
.metrics-grid { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); padding: 20px 0; background: var(--color-surface-soft); border-radius: 6px; }
.charts-section, .lower-section { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0,1fr); gap: 24px 56px; }
.charts-section .prediction-card { grid-column: 1 / -1; }
.table-head { margin-top: 16px; color: var(--color-muted-strong); font-size: 14px; }
.flat-count { display: block; }
.market-sidebar { display: grid; align-content: start; gap: 48px; }
.overview-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 0 28px; }
.overview-item { display: flex; justify-content: space-between; border-bottom: 1px solid var(--color-line); padding: 10px 0; font-size: 14px; }
.overview-all { color: var(--color-primary); font-size: 14px; }
.source { border-top: 1px solid var(--color-line); padding: 28px 0 40px; color: var(--color-muted-strong); font-size: 13px; }
.source p { margin: 4px 0; }
@media (max-width: 960px) {
  .market-pulse { gap: 24px; }
  .charts-section, .lower-section { grid-template-columns: 1fr; gap: 36px; }
}
@media (max-width: 767px) {
  .market-details { width: calc(100% - 36px); margin-top: 40px; gap: 48px; }
  h2 { font-size: 21px; }
  .market-pulse { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 24px 18px; }
  .market-pulse h2 { font-size: 18px; }
  .market-pulse li { font-size: 14px; grid-template-columns: 1fr auto; }
  .market-pulse ol li span { display: none; }
  .spreads { grid-column: 1 / -1; }
  .metrics-grid { grid-template-columns: repeat(2,minmax(0,1fr)); row-gap: 20px; }
  .table-head { font-size: 13px; }
  .section-heading :deep(.selector-label) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .overview-grid { column-gap: 16px; }
  .overview-item { font-size: 13px; }
}
</style>
