<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { MultiMarketTrendSeries } from '../api/types'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatChineseDate } from '../lib/exploration'
import { formatPrice } from '../lib/format-price'

const props = defineProps<{ series: readonly MultiMarketTrendSeries[] }>()
const chartElement = ref<HTMLElement | null>(null)
const dates = computed(() => [...new Set(
  props.series.flatMap((marketSeries) => marketSeries.points.map((point) => point.date)),
)].sort())
const hasData = computed(() => props.series.some((marketSeries) => marketSeries.points.length > 0))
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function chartOption() {
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  return {
    animation: !reducedMotion,
    legend: {
      data: props.series.map((marketSeries) => marketSeries.market_name),
      top: 0,
      textStyle: { color: '#6b6459' },
    },
    grid: { top: 52, right: 20, bottom: 40, left: 52 },
    tooltip: {
      trigger: 'axis',
      renderMode: 'richText',
      formatter(params: Array<{ axisValue: string; seriesName: string; data: number | null }>) {
        const values = params
          .filter((item) => item.data !== null)
          .map((item) => `${item.seriesName}：${formatPrice(item.data as number)} 元`)
        const date = params[0]?.axisValue
        return values.length && date ? `${formatChineseDate(date)}\n${values.join('\n')}` : ''
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: dates.value,
      axisLabel: { color: '#5f5f69', hideOverlap: true },
      axisLine: { lineStyle: { color: '#e7e7eb' } },
    },
    yAxis: {
      type: 'value',
      axisLabel: { color: '#5f5f69' },
      splitLine: { lineStyle: { color: '#ededf0' } },
    },
    series: props.series.map((marketSeries, index) => {
      const values = new Map(marketSeries.points.map((point) => [point.date, Number(point.price)]))
      const colors = ['#1f4d3a', '#4f7a5f', '#c9a25e', '#5a6b82', '#a34d30', '#3d6149']
      return {
        name: marketSeries.market_name,
        type: 'line',
        connectNulls: false,
        symbol: 'circle',
        symbolSize: 6,
        data: dates.value.map((date) => values.get(date) ?? null),
        lineStyle: { color: colors[index % colors.length], width: 2 },
        itemStyle: { color: colors[index % colors.length] },
      }
    }),
  }
}

function renderChart(): void {
  if (!chartElement.value || !hasData.value) {
    chart?.dispose()
    chart = null
    return
  }
  chart ??= initChart(chartElement.value)
  chart.setOption(chartOption(), true)
}

function resizeChart(): void { chart?.resize() }

onMounted(async () => {
  await nextTick()
  renderChart()
  window.addEventListener('resize', resizeChart)
  if (typeof ResizeObserver !== 'undefined' && chartElement.value) {
    resizeObserver = new ResizeObserver(resizeChart)
    resizeObserver.observe(chartElement.value)
  }
})
watch(() => props.series, async () => { await nextTick(); renderChart() }, { deep: true })

onBeforeUnmount(() => {
  window.removeEventListener('resize', resizeChart)
  resizeObserver?.disconnect()
  resizeObserver = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="multi-market-chart-wrap">
    <div ref="chartElement" class="multi-market-chart" role="img" aria-label="多市场历史价格趋势图" />
    <ul class="visually-hidden" aria-label="多市场价格读屏明细">
      <template v-for="marketSeries in series" :key="marketSeries.series_id">
        <li v-for="point in marketSeries.points" :key="`${marketSeries.series_id}-${point.date}`">
          {{ marketSeries.market_name }} {{ point.date }} {{ formatPrice(point.price) }} 元
        </li>
      </template>
    </ul>
  </div>
</template>

<style scoped>
.multi-market-chart-wrap { position: relative; }
.multi-market-chart { width: 100%; height: 360px; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; margin: -1px; padding: 0; border: 0; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap; }
</style>
