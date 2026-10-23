<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { PredictionPoint } from '../api/types'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatPrice } from '../lib/format-price'

const props = defineProps<{ points: readonly PredictionPoint[] }>()
const chartElement = ref<HTMLElement | null>(null)
const hasData = computed(() => props.points.length > 0)
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function option() {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  const lower = props.points.map((point) => Number(point.lower_price))
  const interval = props.points.map((point) => Number(point.upper_price) - Number(point.lower_price))
  return {
    animation: !reducedMotion,
    grid: { top: 30, right: 18, bottom: 40, left: 52 },
    tooltip: {
      trigger: 'axis',
      formatter(params: Array<{ axisValue: string; seriesName: string; data: number }>) {
        const predicted = params.find((item) => item.seriesName === '预测价格')
        const index = props.points.findIndex((point) => point.target_date === params[0]?.axisValue)
        const point = props.points[index]
        return predicted && point
          ? `${predicted.axisValue}<br/>预测价格：${formatPrice(predicted.data)} 元<br/>可信区间：${formatPrice(point.lower_price)} 至 ${formatPrice(point.upper_price)} 元`
          : ''
      },
    },
    xAxis: { type: 'category', boundaryGap: false, data: props.points.map((point) => point.target_date), axisLabel: { color: '#665f56', hideOverlap: true } },
    yAxis: { type: 'value', axisLabel: { color: '#665f56' }, splitLine: { lineStyle: { color: '#eee9e1' } } },
    series: [
      { name: '可信区间下界', type: 'line', stack: '可信区间', symbol: 'none', lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 }, data: lower },
      { name: '可信区间范围', type: 'line', stack: '可信区间', symbol: 'none', lineStyle: { opacity: 0 }, areaStyle: { color: 'rgba(198, 152, 87, 0.25)' }, data: interval },
      { name: '预测价格', type: 'line', smooth: true, data: props.points.map((point) => Number(point.predicted_price)), lineStyle: { color: '#a94438', width: 3 }, itemStyle: { color: '#a94438' } },
    ],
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

watch(() => props.points, async () => { await nextTick(); renderChart() }, { deep: true })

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
    <div ref="chartElement" class="prediction-chart" role="img" aria-label="未来价格预测图" />
    <ul class="visually-hidden" aria-label="预测价格读屏明细">
      <li v-for="point in points" :key="point.target_date">
        {{ point.target_date }} 预测价格 {{ formatPrice(point.predicted_price) }} 元 可信区间 {{ formatPrice(point.lower_price) }} 至 {{ formatPrice(point.upper_price) }} 元
      </li>
    </ul>
  </div>
</template>

<style scoped>
.prediction-chart-wrap { position: relative; }
.prediction-chart { width: 100%; height: 380px; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; margin: -1px; padding: 0; border: 0; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; }
</style>
