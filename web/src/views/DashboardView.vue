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
const rankingItems = computed(() => dashboard.value?.ranking.items.slice(0, 15) ?? [])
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
      note: summary?.latest_date ? '更新于 ' + formatDate(summary.latest_date) : null,
    },
    {
      label: '近7日涨跌',
      value: formatPercent(summary?.change_7d_percent ?? null),
      suffix: '',
      tone: percentTone(summary?.change_7d_percent ?? null),
      note: summary?.change_7d_baseline_date ? '对比 ' + formatDate(summary.change_7d_baseline_date) : null,
    },
    {
      label: '近30日涨跌',
      value: formatPercent(summary?.change_30d_percent ?? null),
      suffix: '',
      tone: percentTone(summary?.change_30d_percent ?? null),
      note: summary?.change_30d_baseline_date ? '对比 ' + formatDate(summary.change_30d_baseline_date) : null,
    },
    {
      label: '市场最高价差',
      value: comparison?.spread == null ? null : formatPrice(comparison.spread),
      suffix: comparison?.spread == null ? '' : '元',
      tone: 'neutral' as const,
      note: comparison?.comparison_date ? '共同日期 ' + formatDate(comparison.comparison_date) : null,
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
    <HomeShowcase
      :herbs="market.herbs"
      :overview="dashboard?.herb_overview ?? []"
      :prediction-status="dashboard?.prediction?.status ?? null"
      :prediction-herb-id="market.currentHerbId"
    />
    <div id="market-details" class="market-details">
      <header class="market-heading">
        <div class="hero-content">
          <p class="market-eyebrow">从价格变化，了解市场</p>
          <h2 class="market-title">行情总览</h2>
          <p class="market-description">
            {{ dashboard ? dashboard.herb.name + ' · 市场行情概览' : '查看公开药材的价格变化与市场走势' }}
          </p>
        </div>
        <div class="hero-selector-wrap">
          <HerbSelector
            :model-value="market.currentHerbId"
            :herbs="market.herbs"
            :loading="market.loading"
            @update:model-value="selectHerb"
          />
        </div>
      </header>

      <LoadingPanel v-if="(market.loading || pageLoading) && !dashboard" message="行情数据加载中" />
      <EmptyPanel v-else-if="market.error || pageError" :message="market.error ?? pageError ?? '暂无数据'">
        <button class="btn-retry" name="重新加载首页" type="button" @click="retryPage">重新加载</button>
      </EmptyPanel>
      <EmptyPanel v-else-if="!market.loading && market.herbs.length === 0" message="暂无公开药材" />

      <template v-if="dashboard || market.error || pageError">
        <PredictionFeatureCard :prediction="dashboard?.prediction ?? null" :herb-id="market.currentHerbId" />

        <section class="metrics-section" aria-label="核心价格指标">
          <div class="section-header">
            <h2 class="section-title">核心指标</h2>
            <span v-if="dashboard?.data_as_of" class="data-freshness">
              数据截至 {{ formatDate(dashboard.data_as_of) }}
            </span>
          </div>
          <div class="metrics-grid" data-testid="metrics">
            <PriceMetricCard
              v-for="metric in metrics"
              :key="metric.label"
              :label="metric.label"
              :value="metric.value"
              :suffix="metric.suffix"
              :tone="metric.tone"
              :note="metric.note"
            />
          </div>
        </section>

        <section class="charts-section" aria-label="行情图表">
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

        <MarketBreadth />
        <section class="lower-section">
          <article class="data-card ranking-card" aria-labelledby="ranking-title">
            <div class="card-header">
              <div class="card-header-text">
                <p class="card-eyebrow">近30日</p>
                <h2 id="ranking-title" class="card-title">近期涨跌排名</h2>
              </div>
              <div class="ranking-badge" aria-hidden="true">榜</div>
            </div>
            <p class="card-description ranking-description">按近30日涨跌幅排序 · 最多展示15种</p>
            <ol v-if="rankingItems.length" class="ranking-list">
              <li
                v-for="(item, index) in rankingItems"
                :key="item.herb_id"
                class="ranking-item"
              >
                <span class="rank-num" :class="index < 3 ? 'rank-top-' + (index + 1) : ''">
                  {{ index + 1 }}
                </span>
                <RouterLink class="rank-name" :to="'/prices?herb=' + item.herb_id + '&series=' + item.series_id">{{ item.herb_name }}</RouterLink>
                <div class="rank-right">
                  <strong class="rank-change" :class="'is-' + percentTone(item.change_percent)">
                    {{ formatPercent(item.change_percent) }}
                  </strong>
                  <div
                    class="rank-bar"
                    :class="'is-' + percentTone(item.change_percent)"
                    :style="{ width: Math.min(Math.abs(Number(item.change_percent)) * 3, 80) + 'px' }"
                    aria-hidden="true"
                  ></div>
                </div>
              </li>
            </ol>
            <p v-else class="card-empty">暂无可排行数据</p>
          </article>

          <div class="market-sidebar">
            <article class="data-card overview-card" aria-labelledby="overview-title">
              <div class="card-header">
                <div class="card-header-text">
                  <p class="card-eyebrow">主打药材 · 近30日涨跌</p>
                  <h2 id="overview-title" class="card-title">药材行情概览</h2>
                </div>
                <RouterLink class="overview-all" to="/prices">全部行情 <span aria-hidden="true">↗</span></RouterLink>
              </div>
              <div v-if="featuredOverview.length" class="overview-grid">
              <RouterLink
                v-for="item in featuredOverview"
                :key="item.herb_id"
                :to="'/prices?herb=' + item.herb_id + '&series=' + item.series_id"
                class="overview-item"
                :class="{ 'is-current': item.herb_id === market.currentHerbId }"
              >
                <div class="overview-item-left">
                  <span class="overview-dot" aria-hidden="true"></span>
                  <div>
                    <h3 class="overview-name">{{ item.herb_name }}</h3>
                    <p class="overview-date">{{ item.latest_date ? formatDate(item.latest_date) : '暂无更新日期' }}</p>
                  </div>
                </div>
                <div class="overview-price-block">
                  <strong class="overview-price">
                    {{ item.latest_price === null ? '—' : formatPrice(item.latest_price) + ' 元' }}
                  </strong>
                  <span
                    v-if="item.change_30d_percent !== null"
                    class="overview-change"
                    :class="'is-' + percentTone(item.change_30d_percent)"
                  >
                    {{ formatPercent(item.change_30d_percent) }}
                  </span>
                </div>
              </RouterLink>
              </div>
              <p v-else class="card-empty">暂无主打药材报价，可查看全部行情</p>
            </article>
            <MarketNewsPanel :items="marketNews" />
          </div>
        </section>
      </template>
    </div>
  </section>
</template>

<style scoped>
.dashboard-page { display: grid; grid-template-columns: minmax(0, 1fr); }
.market-details { display: grid; gap: var(--space-8); width: min(calc(100% - 64px), var(--content-max)); margin: 0 auto; padding: 64px 0 80px; scroll-margin-top: calc(var(--header-h) + 24px); }
.market-heading { display: flex; align-items: center; justify-content: space-between; gap: 24px; margin-bottom: 8px; }
.market-eyebrow { margin: 0 0 8px; color: var(--color-muted); font-size: 13px; }
.market-title { margin: 0; color: var(--color-ink); font-size: 32px; letter-spacing: -1px; }
.market-description { margin: 8px 0 0; color: var(--color-muted); font-size: 14px; }
@media (max-width: 620px) { .market-details { width: calc(100% - 40px); padding-top: 40px; } .market-heading { align-items: stretch; flex-direction: column; } }
.hero-selector-wrap { position: relative; z-index: 1; flex-shrink: 0; }
.section-header { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-4); margin-bottom: var(--space-4); }
.section-title { margin: 0; font-family: var(--font-serif); font-size: var(--text-2xl); font-weight: 500; letter-spacing: -.02em; color: var(--color-ink); }
.data-freshness { font-size: var(--text-xs); color: var(--color-muted-strong); background: var(--color-surface); padding: 5px 11px; border-radius: var(--radius-full); border: 1px solid var(--color-line); }
.metrics-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--space-4); }
.charts-section { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(280px, 1fr); gap: var(--space-5); }
.lower-section { display: grid; grid-template-columns: minmax(280px, 0.7fr) minmax(0, 1.3fr); gap: var(--space-5); align-items: start; }
.market-sidebar { display: grid; min-width: 0; gap: var(--space-5); }
.data-card { padding: var(--space-6); border: 1px solid var(--color-line); border-radius: var(--radius-xl); background: var(--color-surface); box-shadow: var(--shadow-card); transition: box-shadow var(--duration-base) var(--ease-out), border-color var(--duration-base) var(--ease-out); }
.data-card:hover { box-shadow: var(--shadow-md); border-color: var(--color-line-strong); }
.card-header { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); margin-bottom: var(--space-4); }
.card-header-text { flex: 1; }
.card-eyebrow { margin: 0 0 var(--space-2); font-size: var(--text-xs); font-weight: var(--font-semibold); color: var(--color-primary-700); letter-spacing: .12em; text-transform: uppercase; }
.card-title { margin: 0; font-family: var(--font-serif); font-size: var(--text-xl); font-weight: 500; letter-spacing: -.01em; color: var(--color-ink); }
.card-description { color: var(--color-muted); font-size: var(--text-xs); line-height: 1.5; }
.ranking-description { margin: -4px 0 12px; }
.card-empty { display: grid; place-items: center; min-height: 120px; margin: 0; color: var(--color-muted); font-size: var(--text-sm); }
.ranking-badge { width: 34px; height: 34px; display: grid; place-items: center; border-radius: var(--radius-md); background: var(--color-gold-50); border: 1px solid var(--color-line); font-family: var(--font-serif); font-size: var(--text-sm); font-weight: 600; color: var(--color-gold-600); flex-shrink: 0; }
.ranking-list { display: grid; gap: 0; margin: 0; padding: 0; list-style: none; }
.ranking-item { display: flex; align-items: center; gap: var(--space-3); padding: 9px 0; border-bottom: 1px solid var(--color-line); }
.ranking-item:last-child { border-bottom: 0; }
.rank-num { display: grid; width: 24px; height: 24px; flex-shrink: 0; place-items: center; border-radius: var(--radius-sm); background: var(--color-canvas-deep); color: var(--color-muted-strong); font-size: var(--text-xs); font-weight: var(--font-semibold); font-variant-numeric: tabular-nums; }
.rank-top-1 { background: var(--color-primary-600); color: #fff; }
.rank-top-2 { background: var(--color-neutral-300); color: var(--color-ink); }
.rank-top-3 { background: var(--color-gold-400); color: #fff; }
.rank-name { flex: 1; font-size: var(--text-sm); font-weight: var(--font-semibold); color: var(--color-ink); text-decoration: none; }
.rank-name:hover { color: var(--color-primary-dark); }
.rank-right { display: flex; align-items: center; gap: var(--space-2); flex-shrink: 0; }
.rank-change { font-size: var(--text-sm); font-weight: var(--font-bold); min-width: 56px; text-align: right; }
.rank-bar { height: 4px; border-radius: var(--radius-full); min-width: 20px; transition: width var(--duration-slow) var(--ease-out); }
.rank-bar.is-up { background: var(--color-up); }
.rank-bar.is-down { background: var(--color-down); }
.rank-bar.is-neutral { background: var(--color-neutral-300); }
.overview-all { display: inline-flex; gap: 5px; align-items: center; flex-shrink: 0; padding-top: 3px; color: var(--color-primary-dark); font-size: var(--text-xs); font-weight: var(--font-semibold); text-decoration: none; }
.overview-all:hover { text-decoration: underline; text-underline-offset: 4px; }
.overview-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 var(--space-4); }
.overview-item { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-3) 0; border-bottom: 1px solid var(--color-line); text-decoration: none; color: inherit; transition: background var(--duration-fast), padding var(--duration-fast); }
.overview-item:last-child, .overview-item:nth-last-child(2):nth-child(odd) { border-bottom: 0; }
.overview-item:hover { background: var(--color-primary-soft); padding-left: var(--space-2); padding-right: var(--space-2); border-radius: var(--radius-md); }
.overview-item.is-current { background: var(--color-primary-soft); padding-left: var(--space-2); padding-right: var(--space-2); border-radius: var(--radius-md); }
.overview-item-left { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
.overview-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--color-primary); flex-shrink: 0; opacity: .5; }
.is-current .overview-dot { opacity: 1; }
.overview-name { margin: 0; font-size: var(--text-sm); font-weight: var(--font-semibold); color: var(--color-ink); white-space: nowrap; }
.overview-date { margin: 2px 0 0; font-size: var(--text-xs); color: var(--color-muted); white-space: nowrap; }
.overview-price-block { display: flex; flex-direction: column; align-items: flex-end; flex-shrink: 0; }
.overview-price { font-size: var(--text-sm); font-weight: var(--font-bold); color: var(--color-ink); white-space: nowrap; }
.overview-change { font-size: var(--text-xs); font-weight: var(--font-semibold); margin-top: 2px; }
.is-up { color: var(--color-up) !important; }
.is-down { color: var(--color-down) !important; }
.is-neutral { color: var(--color-muted-strong) !important; }
.btn-retry { padding: var(--space-2) var(--space-6); border: 1.5px solid var(--color-primary); border-radius: var(--radius-md); background: transparent; color: var(--color-primary-dark); font-size: var(--text-sm); font-weight: var(--font-semibold); cursor: pointer; transition: background var(--duration-fast), color var(--duration-fast); }
.btn-retry:hover { background: var(--color-primary); color: #fff; }
@media (max-width: 1024px) { .metrics-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 920px) { .charts-section { grid-template-columns: minmax(0, 1fr); } .lower-section { grid-template-columns: minmax(0, 1fr); } .market-sidebar { order: -1; } }
@media (max-width: 620px) { .overview-grid { grid-template-columns: minmax(0, 1fr); } .overview-item:nth-last-child(2):nth-child(odd) { border-bottom: 1px solid var(--color-line); } .hero-selector-wrap { width: 100%; } .data-card { padding: var(--space-5); } }
@media (max-width: 480px) { .metrics-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
