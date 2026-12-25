<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { Answer } from '../api/assistant'
import { initChart, type MarketChart } from '../lib/echarts'

const { answer } = defineProps<{ answer: Answer }>()
const { intent, rows } = answer
const trend = intent === 'trend'
const event = intent === 'anomaly'
const market = intent === 'market'
const title = trend ? '每日报价（元）' : event ? '各药材异动次数' : market ? '同日报价（元）' : '区间涨跌幅（%）'
const panel = ref<HTMLElement>()
let chart: MarketChart | undefined
let observer: ResizeObserver | undefined

function bars(): [string, number][] {
  if (!event) return rows.map(r => [market ? r.market : r.herb, market ? r.price! : r.change!])
  const counts = new Map<string, number>()
  for (const row of rows) counts.set(row.herb, (counts.get(row.herb) ?? 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])
}

const entries = trend ? [] : bars()
const visible = entries.slice(0, 8)
const height = trend ? 260 : 40 + Math.max(3, visible.length) * 34
const axisLabel = { color: '#57655d', fontSize: 12 }
const splitLine = { lineStyle: { color: '#edf1ee' } }
const tooltip = { trigger: 'axis', confine: true, renderMode: 'richText' }

onMounted(() => {
  if (!panel.value) return
  chart = initChart(panel.value)
  if (trend) {
    const start = Date.parse(answer.start!)
    const days = rows[0]!.points!.map((_, i) => new Date(start + i * 86400000).toISOString().slice(0, 10))
    chart.setOption({
      animation: false, tooltip, color: ['#167252', '#b46a27', '#426bb1', '#8a4c86'],
      legend: { top: 0, icon: 'roundRect', itemWidth: 16, itemHeight: 4 },
      grid: { top: 46, right: 24, left: 12, bottom: 12, containLabel: true },
      xAxis: { type: 'category', data: days, boundaryGap: false, axisTick: { show: false },
        axisLabel: { ...axisLabel, formatter: (v: string) => v.slice(5), hideOverlap: true } },
      yAxis: { type: 'value', scale: true, splitLine, axisLabel },
      series: rows.map((row, index) => ({
        name: row.herb, type: 'line', data: row.points, connectNulls: false,
        symbol: 'circle', symbolSize: 5, showSymbol: row.points!.includes(null),
        lineStyle: { width: 2.5, type: index % 2 ? 'dashed' : 'solid' },
      })),
    })
  } else {
    const down = intent === 'down'
    chart.setOption({
      animation: false, tooltip,
      grid: { top: 4, right: down ? 15 : 62, left: down ? 70 : 12, bottom: 8, containLabel: true },
      xAxis: { type: 'value', splitLine, axisLabel, minInterval: event ? 1 : undefined },
      yAxis: { type: 'category', inverse: true, position: down ? 'right' : 'left',
        data: visible.map(([name]) => name), axisLabel, axisTick: { show: false } },
      series: [{ type: 'bar', barMaxWidth: 16, data: visible.map(([, value]) => value),
        itemStyle: { color: event ? '#ae762a' : intent === 'up' ? '#b33629' : '#277558', borderRadius: 3 },
        label: { show: true, position: down ? 'left' : 'right', color: '#34483c',
          formatter: market || event ? '{c}' : '{c}%' } }],
    })
  }
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(panel.value)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<template>
  <figure>
    <figcaption>{{ title }}<small v-if="entries.length > 8">图示前 8 项，完整记录见下表</small></figcaption>
    <div ref="panel" :style="{ height: height + 'px' }" role="img" :aria-label="title + '，数据详见下表'"></div>
  </figure>
</template>

<style scoped>
figure { margin: 24px 0 12px; }
figcaption { font-size: 15px; font-weight: 600; margin-bottom: 10px; }
small { display: inline-block; margin-left: 10px; color: var(--color-muted-strong); font-weight: normal; }
</style>
