<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { DashboardTrend, TrendRange } from '../api/types'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatPrice } from '../lib/format-price'

const props = withDefaults(
  defineProps<{
    trend: DashboardTrend
    range: TrendRange
    loading?: boolean
    error?: string | null
  }>(),
  { loading: false, error: null },
)

const emit = defineEmits<{
  'update:range': [range: TrendRange]
  retry: []
}>()

const ranges: Array<{ value: TrendRange; label: string }> = [
  { value: '1m', label: '1月' },
  { value: '3m', label: '3月' },
  { value: '1y', label: '1年' },
  { value: 'all', label: '全部' },
]
const chartElement = ref<HTMLElement | null>(null)
const hasCurrentRangeData = computed(
  () => props.trend.range === props.range && props.trend.points.length > 0,
)
const showChart = computed(
  () => !props.error && !props.loading && hasCurrentRangeData.value,
)
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function chartOption() {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  return {
    animation: !reducedMotion,
    grid: { top: 24, right: 18, bottom: 34, left: 48 },
    tooltip: {
      trigger: 'axis',
      formatter(params: Array<{ axisValue: string; data: number }>) {
        const point = params[0]
        return point ? `${point.axisValue}<br/>价格：${formatPrice(point.data)} 元` : ''
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: props.trend.points.map((point) => point.date),
      axisLabel: { color: '#665f56', hideOverlap: true },
      axisLine: { lineStyle: { color: '#e4ded5' } },
    },
    yAxis: {
      type: 'value',
      axisLabel: { color: '#665f56' },
      splitLine: { lineStyle: { color: '#eee9e1' } },
    },
    series: [
      {
        type: 'line',
        data: props.trend.points.map((point) => Number(point.price)),
        smooth: true,
        symbol: 'circle',
        symbolSize: 7,
        lineStyle: { color: '#a94438', width: 3 },
        itemStyle: { color: '#a94438', borderColor: '#fff', borderWidth: 2 },
        areaStyle: { color: 'rgba(169, 68, 56, 0.1)' },
      },
    ],
  }
}

function renderChart(): void {
  if (!chartElement.value || !showChart.value) return
  chart ??= initChart(chartElement.value)
  chart.setOption(chartOption(), true)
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
  [() => props.trend, () => props.range, () => props.loading, () => props.error],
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
  chart?.dispose()
  chart = null
})
</script>

<template>
  <section class="trend-card" aria-labelledby="trend-title">
    <header class="card-header">
      <div>
        <p class="eyebrow">历史行情</p>
        <h2 id="trend-title">历史价格趋势</h2>
      </div>
      <div class="range-group" role="group" aria-label="选择趋势时间范围">
        <button
          v-for="item in ranges"
          :key="item.value"
          type="button"
          :name="item.label"
          data-testid="trend-range"
          :aria-pressed="range === item.value"
          @click="emit('update:range', item.value)"
        >
          {{ item.label }}
        </button>
      </div>
    </header>

    <div v-if="error" class="chart-message chart-error" role="alert">
      <span>{{ error }}</span>
      <button type="button" name="重新加载趋势" @click="emit('retry')">重新加载</button>
    </div>
    <div v-else-if="loading" class="chart-message" role="status">
      趋势加载中
    </div>
    <div v-else-if="!hasCurrentRangeData" class="chart-message" role="status">
      当前范围暂无历史价格数据
    </div>
    <div class="chart-wrap" :class="{ 'is-hidden': !showChart }">
      <div
        ref="chartElement"
        class="chart"
        role="img"
        aria-label="历史价格趋势图"
        :aria-hidden="!showChart"
      />
      <ul v-if="showChart" class="visually-hidden" aria-label="历史价格明细">
        <li v-for="point in trend.points" :key="point.date">
          {{ point.date }} {{ formatPrice(point.price) }} 元
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.trend-card {
  min-width: 0;
  height: 100%;
  padding: var(--space-6);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

.card-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
}

.eyebrow,
h2 {
  margin: 0;
}

.eyebrow {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
}

h2 {
  font-family: var(--font-serif);
  font-size: var(--text-xl);
}

.range-group {
  display: flex;
  padding: 3px;
  border: 1px solid var(--color-line);
  border-radius: 999px;
  background: var(--color-canvas);
}

.range-group button {
  min-width: 46px;
  min-height: 34px;
  padding: 0 var(--space-3);
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--color-muted-strong);
  cursor: pointer;
}

.range-group button[aria-pressed='true'] {
  background: var(--color-primary-dark);
  color: #fff;
}

.chart-wrap {
  position: relative;
}

.chart-wrap.is-hidden {
  height: 0;
  overflow: hidden;
  visibility: hidden;
}

.chart {
  width: 100%;
  height: 320px;
  margin-top: var(--space-4);
}

.chart-message {
  display: grid;
  min-height: 320px;
  place-items: center;
  color: var(--color-muted-strong);
}

.chart-error {
  align-content: center;
  gap: var(--space-4);
}

.chart-error button {
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--color-primary-dark);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-primary-dark);
  cursor: pointer;
}

.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  margin: -1px;
  padding: 0;
  border: 0;
  clip: rect(0 0 0 0);
  clip-path: inset(50%);
  white-space: nowrap;
}

@media (max-width: 620px) {
  .card-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .range-group {
    width: 100%;
  }

  .range-group button {
    flex: 1;
    min-width: 0;
    padding-inline: var(--space-2);
  }

  .chart {
    height: 270px;
  }
}
</style>
