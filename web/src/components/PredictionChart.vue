<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { PredictionForecast, PredictionPoint } from '../api/types'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatPrice } from '../lib/format-price'
import { priceAxisBounds } from '../lib/trend-display'

const props = defineProps<{ points: readonly PredictionPoint[]; forecast?: PredictionForecast }>()
const chartElement = ref<HTMLElement | null>(null)
const hasData = computed(() => props.points.length > 0)
const hasIntervals = computed(() => props.points.some(hasInterval))
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function hasInterval(point: PredictionPoint): boolean {
  return point.lower_price !== null && point.upper_price !== null
}

function option() {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  const history = props.forecast?.history ?? []
  const dates = [...new Set([...history.map(point => point.date), ...props.points.map(point => point.target_date)])].sort()
  const historical = new Map(history.map(point => [point.date, Number(point.price)]))
  const predicted = new Map(props.points.map(point => [point.target_date, point]))
  const anchor = history.at(-1)
  const axisPrices = [
    ...history.map(point => Number(point.price)),
    ...props.points.flatMap(point => [Number(point.predicted_price),
      point.lower_price === null ? null : Number(point.lower_price),
      point.upper_price === null ? null : Number(point.upper_price)]),
    ...(props.forecast ? [Number(props.forecast.baseline_price)] : []),
  ]
  const series = []
  if (history.length) {
    series.push({ name: '历史价格', type: 'line', data: dates.map(date => historical.get(date) ?? null),
      symbolSize: 5, lineStyle: { color: '#557466', width: 2 }, itemStyle: { color: '#557466' } })
  }
  if (hasIntervals.value) {
    series.push(
      { name: '可信区间下界', type: 'line', stack: '可信区间', symbol: 'none', lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 },
        data: dates.map(date => { const point = predicted.get(date); return point && hasInterval(point) ? Number(point.lower_price) : null }) },
      { name: '可信区间范围', type: 'line', stack: '可信区间', symbol: 'none', lineStyle: { opacity: 0 }, areaStyle: { color: 'rgba(201, 162, 94, 0.22)' },
        data: dates.map(date => { const point = predicted.get(date); return point && hasInterval(point) ? Number(point.upper_price) - Number(point.lower_price) : null }) },
    )
  }
  series.push({ name: '预测价格', type: 'line', smooth: false, symbolSize: 7,
    data: dates.map(date => predicted.has(date) ? Number(predicted.get(date)!.predicted_price) : date === anchor?.date ? Number(anchor.price) : null),
    lineStyle: { color: '#1f4d3a', width: 2.5 }, itemStyle: { color: '#1f4d3a' } })
  if (props.forecast) {
    series.push({ name: '最近值基线', type: 'line', symbol: 'none',
      data: dates.map(date => predicted.has(date) || date === anchor?.date ? Number(props.forecast!.baseline_price) : null),
      lineStyle: { color: '#918370', width: 2, type: 'dashed' }, itemStyle: { color: '#918370' } })
  }
  return {
    animation: !reducedMotion,
    grid: { top: history.length ? 50 : 30, right: 18, bottom: 40, left: 16, containLabel: true },
    legend: history.length ? { data: ['历史价格', '预测价格', '最近值基线'], textStyle: { color: '#686457' }, top: 4 } : undefined,
    tooltip: {
      trigger: 'axis',
      formatter(params: Array<{ axisValue: string; seriesName: string; data: number }>) {
        const date = params[0]?.axisValue
        if (!date) return ''
        const point = predicted.get(date)
        if (!point) return historical.has(date) ? `${date}<br/>历史价格：${formatPrice(historical.get(date) ?? null)} 元` : ''
        return `${date}<br/>预测价格：${formatPrice(point.predicted_price)} 元`
          + (props.forecast ? `<br/>最近值基线：${formatPrice(props.forecast.baseline_price)} 元` : '')
          + (hasInterval(point) ? `<br/>可信区间：${formatPrice(point.lower_price)} 至 ${formatPrice(point.upper_price)} 元` : '')
      },
    },
    xAxis: { type: 'category', boundaryGap: false, data: dates, axisLabel: { color: '#5f5f69', hideOverlap: true } },
    yAxis: { type: 'value', scale: true, ...priceAxisBounds(axisPrices), axisLabel: { color: '#5f5f69', formatter: (value: number) => formatPrice(value) }, splitLine: { lineStyle: { color: '#ededf0' } } },
    series,
  }
}

function resizeChart(): void { chart?.resize() }

function renderChart(): void {
  if (!chartElement.value || !hasData.value) return
  chart ??= initChart(chartElement.value)
  chart.setOption(option(), true)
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

watch(() => [props.points, props.forecast], async () => { await nextTick(); renderChart() }, { deep: true })

onBeforeUnmount(() => {
  window.removeEventListener('resize', resizeChart)
  resizeObserver?.disconnect()
  resizeObserver = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="prediction-chart-wrap">
    <p v-if="hasData" class="scale-note">纵轴按当前范围缩放；请结合标注价格判断变化幅度。</p>
    <div ref="chartElement" class="prediction-chart" role="img" :aria-label="forecast ? '周度历史与预测价格图' : '未来价格预测图'" />
    <ul class="visually-hidden" aria-label="预测价格读屏明细">
      <li v-for="point in points" :key="point.target_date">
        {{ point.target_date }} 预测价格 {{ formatPrice(point.predicted_price) }} 元 <template v-if="hasInterval(point)">可信区间 {{ formatPrice(point.lower_price) }} 至 {{ formatPrice(point.upper_price) }} 元</template>
      </li>
    </ul>
    <div v-if="forecast && points.length" class="prediction-detail" role="region" aria-label="预测数据明细" tabindex="0">
      <table>
        <caption>预测数据明细</caption>
        <thead><tr><th scope="col">预测日期</th><th scope="col">预测价格（元）</th><th scope="col">最近值基线（元）</th></tr></thead>
        <tbody><tr v-for="point in points" :key="point.target_date"><td>{{ point.target_date }}</td><td>{{ formatPrice(point.predicted_price) }}</td><td>{{ formatPrice(forecast.baseline_price) }}</td></tr></tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.prediction-chart-wrap { position: relative; min-width: 0; }
.scale-note { margin: 0 0 var(--space-3); color: var(--color-muted-strong); font-size: var(--text-sm); line-height: 1.7; }
.prediction-chart { width: 100%; height: 380px; }
.prediction-detail { margin-top: var(--space-3); overflow-x: auto; border: 1px solid var(--color-line); border-radius: var(--radius-md); }
table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); font-variant-numeric: tabular-nums; }
caption { text-align: left; padding: var(--space-4); font-weight: var(--font-semibold); color: var(--color-ink); }
th, td { text-align: left; padding: var(--space-3) var(--space-4); border-top: 1px solid var(--color-line); }
th { color: var(--color-muted-strong); font-weight: var(--font-medium); background: var(--color-canvas-deep); }
td { white-space: nowrap; }
@media (max-width: 640px) { .prediction-chart { height: 300px; } th, td { padding: var(--space-3) var(--space-2); } }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; margin: -1px; padding: 0; border: 0; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; }
</style>
