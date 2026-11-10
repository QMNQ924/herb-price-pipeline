<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { DashboardTrend, TrendRange } from '../api/types'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatPrice } from '../lib/format-price'
import { createSeasonalDemoPoints, priceAxisBounds, priceRangeNote } from '../lib/trend-display'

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
const mode = ref<'real' | 'demo'>('real')
const simulationPoints = createSeasonalDemoPoints()
const isSimulation = computed(() => mode.value === 'demo')
const displayedPoints = computed(() => isSimulation.value ? simulationPoints : props.trend.points)
const displayedPrices = computed(() => displayedPoints.value.map(point => Number(point.price)))
const rangeNote = computed(() => priceRangeNote(displayedPrices.value, isSimulation.value ? '模拟' : '真实'))
const hasCurrentRangeData = computed(
  () => props.trend.range === props.range && props.trend.points.length > 0,
)
const showChart = computed(
  () => !props.error && !props.loading && hasCurrentRangeData.value,
)
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function selectRange(range: TrendRange): void {
  mode.value = 'real'
  emit('update:range', range)
}

function chartOption() {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  return {
    animation: !reducedMotion,
    grid: { top: 24, right: 18, bottom: 34, left: 16, containLabel: true },
    tooltip: {
      trigger: 'axis',
      formatter(params: Array<{ axisValue: string; data: number }>) {
        const point = params[0]
        return point ? `${isSimulation.value ? '模拟演示 · 非真实行情<br/>' : ''}${point.axisValue}<br/>${isSimulation.value ? '模拟价格' : '价格'}：${formatPrice(point.data)} 元` : ''
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: displayedPoints.value.map((point) => point.date),
      axisLabel: { color: '#857f72', hideOverlap: true },
      axisLine: { lineStyle: { color: '#e7e3d8' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      ...priceAxisBounds(displayedPrices.value),
      axisLabel: { color: '#857f72', formatter: (value: number) => formatPrice(value) },
      splitLine: { lineStyle: { color: '#f0eee6' } },
    },
    series: [
      {
        type: 'line',
        name: isSimulation.value ? '模拟价格（非真实行情）' : '真实价格',
        data: displayedPrices.value,
        smooth: false,
        symbol: 'circle',
        symbolSize: 6,
        lineStyle: { color: isSimulation.value ? '#987025' : '#c15f3c', width: 2.5, type: isSimulation.value ? 'dashed' : 'solid' },
        itemStyle: { color: isSimulation.value ? '#987025' : '#c15f3c', borderColor: '#fff', borderWidth: 2 },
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
    mode.value = 'real'
    await nextTick()
    renderChart()
  },
  { deep: true },
)

watch(mode, async () => {
  await nextTick()
  renderChart()
})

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
        <p class="eyebrow">{{ isSimulation ? '答辩演示' : '历史行情' }}</p>
        <h2 id="trend-title">{{ isSimulation ? '季节波动模拟演示' : '历史价格趋势' }}</h2>
      </div>
      <div class="range-group" role="group" aria-label="选择趋势时间范围">
        <button
          v-for="item in ranges"
          :key="item.value"
          type="button"
          :name="item.label"
          data-testid="trend-range"
          :aria-pressed="range === item.value"
          @click="selectRange(item.value)"
        >
          {{ item.label }}
        </button>
      </div>
    </header>

    <div class="mode-group" role="group" aria-label="选择真实行情或模拟演示">
      <button type="button" name="真实行情" :aria-pressed="!isSimulation" @click="mode = 'real'">真实行情</button>
      <button type="button" name="模拟演示" :aria-pressed="isSimulation" :disabled="!showChart" @click="mode = 'demo'">模拟演示</button>
    </div>
    <div v-if="isSimulation && showChart" class="simulation-banner" data-testid="simulation-banner" role="status">
      <strong>模拟演示 · 非真实行情</strong>
      <p>虚构价格，仅用于讲解季节波动；不表示所选药材走势，不参与预测或导出。横轴为演示期次，与上方真实时间范围无关。</p>
    </div>
    <p v-if="showChart" class="scale-note">纵轴按当前范围缩放，不从零起算时会放大视觉差异。{{ rangeNote }}</p>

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
      <span v-if="isSimulation && showChart" class="simulation-watermark" data-testid="simulation-watermark" aria-hidden="true">模拟演示 · 非真实行情</span>
      <div
        ref="chartElement"
        class="chart"
        role="img"
        :aria-label="isSimulation ? '模拟演示价格趋势图，非真实行情' : '历史价格趋势图'"
        :aria-hidden="!showChart"
      />
      <ul v-if="showChart" class="visually-hidden" :aria-label="isSimulation ? '模拟演示价格明细，非真实行情' : '历史价格明细'">
        <li v-for="point in displayedPoints" :key="point.date">
          {{ point.date }} {{ isSimulation ? '模拟价格 ' : '' }}{{ formatPrice(point.price) }} 元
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

.mode-group {
  display: inline-flex;
  gap: var(--space-2);
  margin-top: var(--space-4);
}

.mode-group button {
  min-height: 36px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-muted-strong);
  cursor: pointer;
}

.mode-group button[aria-pressed='true'] {
  border-color: var(--color-primary-dark);
  background: var(--color-canvas);
  color: var(--color-primary-dark);
  font-weight: var(--font-semibold);
}

.mode-group button:disabled { opacity: 0.5; cursor: not-allowed; }
.scale-note { margin: var(--space-3) 0 0; color: var(--color-muted-strong); font-size: var(--text-sm); line-height: 1.7; }
.simulation-banner { margin-top: var(--space-3); padding: var(--space-3) var(--space-4); border: 1px solid #c49b52; border-radius: var(--radius-control); background: #fff5dc; color: #71501f; }
.simulation-banner strong { display: block; }
.simulation-banner p { margin: var(--space-1) 0 0; font-size: var(--text-sm); line-height: 1.6; }
.simulation-watermark { position: absolute; z-index: 1; top: 46%; left: 50%; transform: translate(-50%, -50%) rotate(-12deg); color: rgba(113, 80, 31, 0.25); font-size: clamp(18px, 3vw, 28px); font-weight: var(--font-semibold); white-space: nowrap; pointer-events: none; }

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
