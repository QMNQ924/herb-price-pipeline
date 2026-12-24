<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { MarketComparison } from '../api/types'
import { initChart, type MarketChart } from '../lib/echarts'
import { formatPrice } from '../lib/format-price'

const props = defineProps<{ comparison: MarketComparison; showDate?: boolean }>()

const chartElement = ref<HTMLElement | null>(null)
const hasComparableData = computed(
  () => props.comparison.comparison_date !== null && props.comparison.markets.length > 0,
)
let chart: MarketChart | null = null
let resizeObserver: ResizeObserver | null = null

function formatDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  return `${year}年${month}月${day}日`
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function chartOption() {
  const comparisonDate = props.comparison.comparison_date
  return {
    animation: !prefersReducedMotion(),
    grid: { top: 12, right: 30, bottom: 32, left: 18, containLabel: true },
    tooltip: {
      trigger: 'item',
      renderMode: 'richText',
      formatter(params: { name: string; value: number }) {
        const date = comparisonDate ? formatDate(comparisonDate) : '日期暂无'
        return `${date}\n${params.name}：${formatPrice(params.value)} 元`
      },
    },
    xAxis: {
      type: 'value',
      axisLabel: { color: '#5f5f69', formatter: (value: number) => `${value} 元` },
      splitLine: { lineStyle: { color: '#ededf0' } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: props.comparison.markets.map((market) => market.market_name),
      axisLabel: { color: '#333339' },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [
      {
        type: 'bar',
        data: props.comparison.markets.map((market) => Number(market.price)),
        barMaxWidth: 20,
        itemStyle: {
          color: ({ value }: { value: number }) => {
            if (value === Number(props.comparison.highest_price)) return '#1f4d3a'
            if (value === Number(props.comparison.lowest_price)) return '#95603b'
            return '#b9c9c1'
          },
          borderRadius: [0, 5, 5, 0],
        },
      },
    ],
  }
}

function renderChart(): void {
  if (!chartElement.value || !hasComparableData.value) return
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
  () => props.comparison,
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
  <section class="comparison-card" aria-labelledby="comparison-title">
    <h2 id="comparison-title">市场对比</h2>

    <div class="comparison-content" :class="{ 'is-hidden': !hasComparableData }">
      <div
        ref="chartElement"
        class="chart"
        role="img"
        aria-label="同规格不同市场价格横向条形图"
        :aria-hidden="!hasComparableData"
      />
      <ul v-if="hasComparableData" class="visually-hidden" aria-label="市场价格明细">
        <li v-for="market in comparison.markets" :key="market.market_id">
          {{ market.market_name }} {{ formatPrice(market.price) }} 元
        </li>
      </ul>
      <p v-if="hasComparableData && comparison.spread !== null" class="spread">
        <span v-if="showDate && comparison.comparison_date">共同日期 {{ formatDate(comparison.comparison_date) }} · </span>
        市场价差 {{ formatPrice(comparison.spread) }} 元
      </p>
    </div>
    <div v-if="!hasComparableData" class="comparison-empty" role="status">
      <strong>暂无同规格跨市场数据</strong>
      <span>当前筛选下暂无法形成可比市场</span>
    </div>
  </section>
</template>

<style scoped>
.comparison-card { min-width: 0; }
h2 { margin: 0; font: 700 24px/1.4 var(--font-serif); }
.spread { margin: 0; }

.comparison-content {
  position: relative;
}

.comparison-content.is-hidden {
  height: 0;
  overflow: hidden;
  visibility: hidden;
}

.chart {
  width: 100%;
  height: 242px;
  margin-top: var(--space-4);
}

.spread {
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-line);
}

.comparison-empty {
  display: grid;
  min-height: 255px;
  align-content: center;
  gap: var(--space-2);
  color: var(--color-muted-strong);
  text-align: center;
}

.comparison-empty strong {
  color: var(--color-ink);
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

</style>
