<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { DashboardPayload, DashboardTrend, MarketComparison as MarketComparisonData, TrendRange } from '../api/types'
import EmptyPanel from '../components/EmptyPanel.vue'
import HerbSelector from '../components/HerbSelector.vue'
import LoadingPanel from '../components/LoadingPanel.vue'
import MarketComparison from '../components/MarketComparison.vue'
import PredictionFeatureCard from '../components/PredictionFeatureCard.vue'
import PriceMetricCard from '../components/PriceMetricCard.vue'
import PriceTrendChart from '../components/PriceTrendChart.vue'
import { formatPrice } from '../lib/format-price'
import { useMarketStore } from '../stores/market'

const market = useMarketStore()
const dashboard = ref<DashboardPayload | null>(null)
const range = ref<TrendRange>('1y')
const pageLoading = ref(false)
const pageError = ref<string | null>(null)
const trendLoading = ref(false)
const trendError = ref<string | null>(null)
let requestController: AbortController | null = null
let latestRequest = 0

const emptyTrend: DashboardTrend = {
  range: '1y',
  points: [],
  currency: 'CNY',
  display_unit: '元',
}
const emptyComparison: MarketComparisonData = {
  comparison_date: null,
  markets: [],
  highest_price: null,
  lowest_price: null,
  spread: null,
  reason: null,
  currency: 'CNY',
  display_unit: '元',
}

const metrics = computed(() => {
  const summary = dashboard.value?.summary
  const comparison = dashboard.value?.market_comparison
  return [
    {
      label: '近期参考价格',
      value: summary?.latest_price == null ? null : formatPrice(summary.latest_price),
      suffix: summary?.latest_price == null ? '' : '元',
      tone: 'neutral' as const,
      note: summary?.latest_date ? `更新于 ${formatDate(summary.latest_date)}` : null,
    },
    {
      label: '近7日涨跌',
      value: formatPercent(summary?.change_7d_percent ?? null),
      suffix: '',
      tone: percentTone(summary?.change_7d_percent ?? null),
      note: summary?.change_7d_baseline_date ? `对比 ${formatDate(summary.change_7d_baseline_date)}` : null,
    },
    {
      label: '近30日涨跌',
      value: formatPercent(summary?.change_30d_percent ?? null),
      suffix: '',
      tone: percentTone(summary?.change_30d_percent ?? null),
      note: summary?.change_30d_baseline_date ? `对比 ${formatDate(summary.change_30d_baseline_date)}` : null,
    },
    {
      label: '市场最高价差',
      value: comparison?.spread == null ? null : formatPrice(comparison.spread),
      suffix: comparison?.spread == null ? '' : '元',
      tone: 'neutral' as const,
      note: comparison?.comparison_date ? `共同日期 ${formatDate(comparison.comparison_date)}` : null,
    },
  ]
})

function formatDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  return `${year}年${month}月${day}日`
}

function formatPercent(value: string | null): string | null {
  if (value === null) return null
  const numeric = Number(value)
  return `${numeric > 0 ? '+' : ''}${value}%`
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
    trendLoading.value = true
    trendError.value = null
  } else {
    pageLoading.value = true
    pageError.value = null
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
      dashboard.value = response.data
    }
  } catch (requestError: unknown) {
    if (requestId !== latestRequest || isRequestCanceled(requestError)) return
    const message = normalizeApiFailure(requestError).message
    if (options.preserveSections && dashboard.value) trendError.value = message
    else pageError.value = message
  } finally {
    if (requestId === latestRequest) {
      pageLoading.value = false
      trendLoading.value = false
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

function retryTrend(): void {
  void loadDashboard({ preserveSections: true })
}

async function retryPage(): Promise<void> {
  if (market.error || market.herbs.length === 0) {
    await market.loadHerbs()
    return
  }
  await loadDashboard()
}

watch(
  () => market.currentHerbId,
  (herbId, previousHerbId) => {
    if (herbId === null || herbId === previousHerbId) return
    dashboard.value = null
    pageError.value = null
    trendError.value = null
    range.value = '1y'
    void loadDashboard()
  },
)

onMounted(() => {
  if (market.herbs.length === 0) void market.loadHerbs()
  else if (market.currentHerbId !== null) void loadDashboard()
})

onBeforeUnmount(() => {
  latestRequest += 1
  requestController?.abort()
  requestController = null
  market.cancelHerbLoad()
})
</script>

<template>
  <section class="dashboard-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">本草行情</p>
        <h1>行情总览</h1>
        <p v-if="dashboard" class="page-summary">{{ dashboard.herb.name }}行情概览</p>
        <p v-else class="page-summary">查看公开药材的价格变化与市场走势</p>
      </div>
      <HerbSelector
        :model-value="market.currentHerbId"
        :herbs="market.herbs"
        :loading="market.loading"
        @update:model-value="selectHerb"
      />
    </header>

    <LoadingPanel v-if="(market.loading || pageLoading) && !dashboard" message="首页行情加载中" />
    <EmptyPanel v-else-if="market.error || pageError" :message="market.error ?? pageError ?? '暂无数据'">
      <button class="retry-button" type="button" name="重新加载首页" @click="retryPage">重新加载</button>
    </EmptyPanel>
    <EmptyPanel v-else-if="!market.loading && market.herbs.length === 0" message="暂无公开药材" />

    <template v-if="dashboard || market.error || pageError">
      <PredictionFeatureCard :prediction="dashboard?.prediction ?? null" />

      <section class="metrics-grid" data-testid="metrics" aria-label="核心价格指标">
        <PriceMetricCard
          v-for="metric in metrics"
          :key="metric.label"
          :label="metric.label"
          :value="metric.value"
          :suffix="metric.suffix"
          :tone="metric.tone"
          :note="metric.note"
        />
      </section>

      <section class="analysis-grid" aria-label="行情图表">
        <PriceTrendChart
          :trend="dashboard?.trend ?? emptyTrend"
          :range="range"
          :loading="trendLoading"
          :error="trendError"
          @update:range="selectRange"
          @retry="retryTrend"
        />
        <MarketComparison :comparison="dashboard?.market_comparison ?? emptyComparison" />
      </section>

      <section class="lower-grid">
        <article class="data-card ranking-card" aria-labelledby="ranking-title">
          <div class="section-heading">
            <div>
              <p class="eyebrow">近30日</p>
              <h2 id="ranking-title">近期涨跌排行</h2>
            </div>
          </div>
          <ol v-if="dashboard?.ranking.items.length" class="ranking-list">
            <li v-for="(item, index) in dashboard.ranking.items" :key="item.herb_id">
              <span class="rank-number">{{ index + 1 }}</span>
              <span class="rank-name">{{ item.herb_name }}</span>
              <strong :class="`is-${percentTone(item.change_percent)}`">
                {{ formatPercent(item.change_percent) }}
              </strong>
            </li>
          </ol>
          <p v-else class="local-empty">暂无可排行数据</p>
        </article>

        <article class="data-card overview-card" aria-labelledby="overview-title">
          <div class="section-heading">
            <div>
              <p class="eyebrow">公开品种</p>
              <h2 id="overview-title">六种药材行情概览</h2>
            </div>
          </div>
          <div v-if="dashboard?.herb_overview.length" class="overview-grid">
            <article v-for="item in dashboard.herb_overview" :key="item.herb_id" class="overview-item">
              <div>
                <h3>{{ item.herb_name }}</h3>
                <p>{{ item.latest_date ? formatDate(item.latest_date) : '暂无更新日期' }}</p>
              </div>
              <div class="overview-price">
                <strong>{{ item.latest_price === null ? '暂无数据' : `${formatPrice(item.latest_price)} 元` }}</strong>
                <span
                  v-if="item.change_30d_percent !== null"
                  :class="`is-${percentTone(item.change_30d_percent)}`"
                >
                  {{ formatPercent(item.change_30d_percent) }}
                </span>
              </div>
            </article>
          </div>
          <p v-else class="local-empty">暂无药材概览数据</p>
        </article>
      </section>

      <p class="data-cutoff">
        {{ dashboard?.data_as_of ? `数据截至 ${formatDate(dashboard.data_as_of)}` : '数据截止日期暂无' }}
      </p>
    </template>
  </section>
</template>

<style scoped>
.dashboard-page {
  display: grid;
  min-width: 0;
  gap: var(--space-6);
}

.page-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-6);
}

.eyebrow,
h1,
h2,
h3,
.page-summary,
.data-cutoff,
.local-empty {
  margin: 0;
}

.eyebrow {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
  letter-spacing: 0.08em;
}

h1,
h2 {
  font-family: var(--font-serif);
}

h1 {
  margin-top: var(--space-1);
  font-size: clamp(1.8rem, 5vw, 2.6rem);
  line-height: 1.2;
}

.page-summary {
  margin-top: var(--space-2);
  color: var(--color-muted-strong);
}

.metrics-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}

.analysis-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(280px, 1fr);
  gap: var(--space-5);
}

.lower-grid {
  display: grid;
  grid-template-columns: minmax(260px, 0.72fr) minmax(0, 1.28fr);
  gap: var(--space-5);
}

.data-card {
  min-width: 0;
  padding: var(--space-6);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

.section-heading h2 {
  font-size: var(--text-xl);
}

.ranking-list {
  display: grid;
  gap: 0;
  margin: var(--space-4) 0 0;
  padding: 0;
  list-style: none;
}

.ranking-list li {
  display: grid;
  grid-template-columns: 30px 1fr auto;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--color-line);
}

.ranking-list li:last-child {
  border-bottom: 0;
}

.rank-number {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  border-radius: 50%;
  background: var(--color-gold-soft);
  color: var(--color-primary-dark);
  font-size: var(--text-sm);
  font-weight: 700;
}

.rank-name {
  font-weight: 600;
}

.is-up {
  color: var(--color-primary-dark);
}

.is-down {
  color: var(--color-down);
}

.is-neutral {
  color: var(--color-ink);
}

.overview-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 var(--space-5);
  margin-top: var(--space-4);
}

.overview-item {
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-4) 0;
  border-bottom: 1px solid var(--color-line);
}

.overview-item h3 {
  font-size: var(--text-base);
}

.overview-item p,
.overview-price span {
  margin: var(--space-1) 0 0;
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
}

.overview-price {
  display: grid;
  justify-items: end;
  text-align: right;
}

.overview-price strong {
  white-space: nowrap;
}

.overview-price span.is-up {
  color: var(--color-primary-dark);
}

.overview-price span.is-down {
  color: var(--color-down);
}

.local-empty {
  display: grid;
  min-height: 160px;
  place-items: center;
  color: var(--color-muted-strong);
}

.data-cutoff {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
  text-align: right;
}

.retry-button {
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--color-primary-dark);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-primary-dark);
  cursor: pointer;
}

@media (max-width: 920px) {
  .metrics-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .analysis-grid,
  .lower-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 620px) {
  .page-heading {
    align-items: stretch;
    flex-direction: column;
  }

  .overview-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 380px) {
  .metrics-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .data-card {
    padding: var(--space-5);
  }

  .overview-item {
    align-items: flex-start;
    flex-direction: column;
  }

  .overview-price {
    width: 100%;
    justify-items: start;
    text-align: left;
  }
}
</style>
