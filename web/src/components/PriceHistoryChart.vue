<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { PriceTrend } from '../api/types'
import { fillMissingMonths, monthLabel } from '../lib/exploration'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatPrice } from '../lib/format-price'
import { priceAxisBounds, priceRangeNote } from '../lib/trend-display'

const props = withDefaults(defineProps<{
  sourceUnit?: string
  reported?: boolean
  trend: PriceTrend | null
  granularity: 'day' | 'month'
  loading?: boolean
  error?: string | null
}>(), { loading: false, error: null })

const emit = defineEmits<{ retry: [] }>()
const chartElement = ref<HTMLElement | null>(null)
const normalizedPoints = computed(() => {
  const points = props.trend?.points ?? []
  return props.granularity === 'month' ? fillMissingMonths(points) : points
})
const labels = computed(() => normalizedPoints.value.map((point, index) => (
  point?.date ?? monthLabel(null, index, props.trend?.points ?? [])
)))
const hasData = computed(() => normalizedPoints.value.some((point) => point !== null))
const showChart = computed(() => !props.loading && !props.error && hasData.value)
const prices = computed(() => normalizedPoints.value.map(point => point === null ? null : Number(point.price)))
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function option() {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  const seriesName = props.reported ? '月度报价' : props.granularity === 'month' ? '月均价格' : '价格'
  return {
    animation: !reducedMotion,
    legend: { show: false, data: [seriesName] },
    grid: { top: 44, right: 18, bottom: 40, left: 16, containLabel: true },
    tooltip: {
      trigger: 'axis',
      formatter(params: Array<{ axisValue: string; data: number | null }>) {
        const point = params[0]
        return point && point.data !== null
          ? `${point.axisValue}<br/>${seriesName}：${formatPrice(point.data)} ${props.sourceUnit ?? '元'}`
          : ''
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: labels.value,
      axisLabel: { color: '#5f5f69', hideOverlap: true },
      axisLine: { lineStyle: { color: '#e7e7eb' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      ...priceAxisBounds(prices.value),
      axisLabel: { color: '#5f5f69', formatter: (value: number) => formatPrice(value) },
      splitLine: { lineStyle: { color: '#ededf0' } },
    },
    series: [{
      name: seriesName,
      type: 'line',
      connectNulls: false,
      smooth: false,
      data: prices.value,
      lineStyle: { color: '#1f4d3a', width: 2.5 },
      itemStyle: { color: '#1f4d3a' },
    }],
  }
}

function disposeChart(): void {
  chart?.dispose()
  chart = null
}

function renderChart(): void {
  if (!showChart.value || !chartElement.value) {
    disposeChart()
    return
  }
  chart ??= initChart(chartElement.value)
  chart.setOption(option(), true)
}

function resizeChart(): void {
  chart?.resize()
}

onMounted(async () => {
  await nextTick()
  renderChart()
  window.addEventListener('resize', resizeChart)
  if (typeof ResizeObserver !== 'undefined' && chartElement.value) {
    resizeObserver = new ResizeObserver(resizeChart)
    resizeObserver.observe(chartElement.value)
  }
})

watch(
  [() => props.trend, () => props.granularity, () => props.loading, () => props.error],
  async () => {
    await nextTick()
    renderChart()
  },
  { deep: true },
)

onBeforeUnmount(() => {
  window.removeEventListener('resize', resizeChart)
  resizeObserver?.disconnect()
  resizeObserver = null
  disposeChart()
})
</script>

<template>
  <section class="history-chart-card" aria-labelledby="history-chart-title">
    <h2 id="history-chart-title">价格趋势</h2>
    <div v-if="error" class="chart-state" role="alert">
      <span>{{ error }}</span>
      <button type="button" name="重新加载价格趋势" @click="emit('retry')">重新加载</button>
    </div>
    <div v-else-if="loading" class="chart-state" role="status">价格趋势加载中</div>
    <div v-else-if="!hasData" class="chart-state" role="status">当前范围暂无历史价格数据</div>
    <div class="chart-wrap" :class="{ 'is-hidden': !showChart }">
      <p v-if="showChart" class="scale-note">纵轴按当前范围缩放。{{ priceRangeNote(prices, reported ? '月度' : granularity === 'month' ? '月均' : '真实').replaceAll(' 元', ' ' + (sourceUnit ?? '元')) }}</p>
      <p v-if="showChart" class="chart-legend">
        <span aria-hidden="true" />
        {{ reported ? '月度报价' : granularity === 'month' ? '月均价格' : '价格' }}
      </p>
      <div ref="chartElement" class="chart" role="img" aria-label="历史价格趋势图" :aria-hidden="!showChart" />
      <ul v-if="showChart" class="visually-hidden" aria-label="历史价格读屏明细">
        <li v-for="point in trend?.points ?? []" :key="point.date">{{ point.date }} {{ formatPrice(point.price) }} {{ sourceUnit ?? '元' }}</li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.history-chart-card {
  min-width: 0;
  padding: var(--space-6);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

h2 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: var(--text-xl);
}

.chart {
  width: 100%;
  height: 350px;
  margin-top: var(--space-4);
}

.chart-wrap { position: relative; }
.scale-note { margin: var(--space-3) 0 0; color: var(--color-muted-strong); font-size: var(--text-sm); line-height: 1.7; }
.chart-wrap.is-hidden { height: 0; overflow: hidden; visibility: hidden; }
.chart-legend { display: flex; align-items: center; justify-content: center; gap: var(--space-2); margin: var(--space-4) 0 0; color: var(--color-muted-strong); font-size: var(--text-sm); }
.chart-legend span { width: 18px; height: 3px; border-radius: 999px; background: var(--color-primary); }
.chart-state { display: grid; min-height: 300px; place-items: center; gap: var(--space-3); color: var(--color-muted-strong); text-align: center; }
.chart-state button { padding: var(--space-2) var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; margin: -1px; padding: 0; border: 0; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; }
</style>
