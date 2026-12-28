<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { initChart, type MarketChart } from '../lib/echarts'

import { prices, sources, unitText, type Group, type Source } from '../lib/source-comparison'

const props = defineProps<{ group: Group; day: string }>()
const emit = defineEmits<{ close: []; export: [] }>()
const dialog = ref<HTMLDialogElement | null>(null)
const chartElement = ref<HTMLDivElement | null>(null)
const matched = computed(() => sources.filter(site => Object.hasOwn(props.group.units, site.key)))
const dates = computed(() => Object.keys(props.group.quotes).filter(d => d <= props.day).sort())

function quote(day: string, key: Source) {
  const price = props.group.quotes[day]?.[key]
  return price !== undefined && Number.isFinite(price) && price > 0 ? price : null
}

function original(day: string, key: Source) {
  const price = quote(day, key)
  return price === null ? '缺报' : prices.format(price)
}

const trend = computed(() => {
  const first = dates.value.find(d => matched.value.every(site => quote(d, site.key) !== null))
  const last = dates.value.at(-1)
  if (!first || !last || first === last || matched.value.length < 2) return null
  // Fill the axis only. Even when all sources miss a day the line must break.
  const days: string[] = []
  for (let t = Date.parse(first); t <= Date.parse(last); t += 86_400_000) {
    days.push(new Date(t).toISOString().slice(0, 10))
  }
  const series = matched.value.map(site => {
    const base = quote(first, site.key)!
    const data = days.map(day => {
      const value = quote(day, site.key)
      return value === null ? null : (value / base - 1) * 100
    })
    return {
      name: site.name, type: 'line', connectNulls: false, data,
      symbol: 'circle', symbolSize: days.length > 30 ? 3 : 6,
      lineStyle: { width: 2, type: site.style }, itemStyle: { color: site.color },
    }
  })
  return { days, series }
})

let chart: MarketChart | null = null
let observer: ResizeObserver | null = null

function renderChart() {
  if (!chartElement.value || !trend.value) {
    observer?.disconnect()
    chart?.dispose()
    chart = null
    return
  }
  if (!chart) {
    chart = initChart(chartElement.value)
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartElement.value)
  }
  const { days, series } = trend.value
  const flat = series.every(line => line.data.every(value => !value))
  chart.setOption({
    animation: false,
    legend: { top: 0, itemWidth: 18, itemGap: 12, textStyle: { color: '#50505a' } },
    grid: { top: 58, right: 18, left: 8, bottom: 8, containLabel: true },
    tooltip: {
      trigger: 'axis', confine: true, renderMode: 'richText',
      formatter(items: Array<{ axisValue: string; seriesName: string; data: number | null }>) {
        const labels = items.map(item => {
          const value = item.data
          const change = value === null || !Number.isFinite(value)
            ? '缺报' : (value > 0 ? '+' : '') + value.toFixed(2) + '%'
          return item.seriesName + '  ' + change
        })
        return [items[0]?.axisValue, ...labels].join('\n')
      },
    },
    xAxis: {
      type: 'category', boundaryGap: false, data: days,
      axisLabel: { color: '#50505a', hideOverlap: true, formatter: (date: string) => date.slice(5) },
      axisLine: { lineStyle: { color: '#d4d4db' } },
    },
    yAxis: {
      type: 'value', axisLabel: { formatter: '{value}%' },
      splitLine: { lineStyle: { color: '#ededf0' } },
      ...(flat ? { min: -1, max: 1 } : {}),
    },
    series,
  }, true)
}

onMounted(() => {
  dialog.value?.showModal()
  renderChart()
})
watch(trend, renderChart, { flush: 'post' })
onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
  dialog.value?.close()
})
</script>

<template>
  <dialog ref="dialog" aria-labelledby="source-trend-heading" @click.self="emit('close')" @cancel.prevent="emit('close')">
    <div class="trend-body">
      <header>
        <div>
          <h2 id="source-trend-heading">{{ group.herb }} · {{ group.spec }}</h2>
          <p>{{ group.market }} · {{ group.origin }} · 截至 {{ day }}</p>
        </div>
        <button type="button" class="close" aria-label="关闭走势" autofocus @click="emit('close')">×</button>
      </header>
      <h3>各站报价相对涨跌幅</h3>
      <template v-if="trend">
        <p>以 {{ trend.days[0] }} 各站自身报价为基准，缺报处断开。</p>
        <div ref="chartElement" class="chart" role="img" aria-label="各站报价相对涨跌幅折线图" />
      </template>
      <p v-else>截至所选日期，共同报价日期不足，详见逐日原报。</p>
      <div class="toolbar">
        <h3>逐日原报</h3>
        <button type="button" class="export" :disabled="!dates.length" @click="emit('export')">导出历史 CSV</button>
      </div>
      <div v-if="dates.length" class="quotes" tabindex="0" role="region" aria-label="逐日原报">
        <table>
          <thead>
            <tr>
              <th scope="col">报价日</th>
              <th v-for="site in matched" :key="site.key" scope="col">
                {{ site.name }}<small>{{ unitText(group.units[site.key]) }}</small>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="date in [...dates].reverse()" :key="date">
              <th scope="row">{{ date }}</th>
              <td v-for="site in matched" :key="site.key">{{ original(date, site.key) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else>所选日期前暂无报价。</p>
    </div>
  </dialog>
</template>

<style scoped>
dialog {
  width: min(780px, calc(100% - 24px));
  max-width: none;
  max-height: calc(100dvh - 32px);
  padding: 0;
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  color: var(--color-ink);
  box-shadow: var(--shadow-lg);
  overscroll-behavior: contain;
}
dialog::backdrop { background: rgb(16 30 23 / 38%); }
.trend-body { padding: 0 24px 22px; }
header, .toolbar { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
header { position: sticky; top: 0; z-index: 2; padding: 18px 0; margin-bottom: 16px; background: var(--color-surface); border-bottom: 1px solid var(--color-line); }
h2, h3 { margin: 0; font-size: 18px; }
h3 { font-size: 15px; }
p, small { display: block; margin: 4px 0 0; color: var(--color-muted-strong); font-size: 13px; font-weight: 400; }
button { border: 0; font: inherit; cursor: pointer; color: var(--color-primary-dark); background: var(--color-primary-soft); }
.close { flex: 0 0 36px; height: 36px; border-radius: 50%; font-size: 22px; line-height: 1; }
.export { border-radius: var(--radius-control); padding: 8px 12px; font-size: 14px; font-weight: 600; }
button:disabled { opacity: .5; cursor: default; }
button:hover:enabled { background: var(--color-primary-100); }
.chart { width: 100%; height: clamp(215px, 34dvh, 310px); margin-top: 14px; }
.toolbar { margin: 16px 0 10px; }
.quotes { overflow: auto; max-height: min(34dvh, 310px); border-radius: var(--radius-control); border: 1px solid var(--color-line); }
table { width: 100%; font-size: 14px; font-variant-numeric: tabular-nums; border-spacing: 0; white-space: nowrap; }
td, th { padding: 10px 14px; text-align: right; }
th:first-child { text-align: left; }
thead th { position: sticky; top: 0; background: var(--color-primary-soft); font-weight: 600; z-index: 1; }
tbody th { font-weight: 400; }
tbody td, tbody th { border-top: 1px solid var(--color-line); }
small { font-size: 12px; }
@media (max-width: 560px) {
  .trend-body { padding: 0 12px 12px; }
  header { padding: 12px 0; }
  th, td { padding: 10px 6px; font-size: 12px; }
  tbody th { position: sticky; left: 0; background: var(--color-surface); }
  thead th:first-child { left: 0; z-index: 2; }
}
</style>
