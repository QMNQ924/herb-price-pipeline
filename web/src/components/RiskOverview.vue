<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import { levels, outcome, type ReportRow } from '../lib/anomaly-report'
import RiskEvaluation from './RiskEvaluation.vue'

interface Overview {
  series_count:number
  start_date:string|null
  end_date:string|null
  evaluated_days:number
  items:ReportRow[]
}
const data = ref<Overview>()
const selected = ref<'all'|keyof typeof levels>('all')
const error = ref('')
const limit = ref(12)
const controller = new AbortController()
const rows = computed(() => data.value?.items.filter(item =>
  selected.value === 'all' || item.risk.level === selected.value) ?? [])
const scope = computed(() => {
  const d = data.value
  if (!d?.end_date) return '暂无公开报价'
  const level = selected.value === 'all' ? '全部等级' : levels[selected.value]
  return `${d.start_date} 至 ${d.end_date} · ${d.series_count} 条公开序列，共检测 ${d.evaluated_days} 个有效日涨跌幅。统计和导出范围为${level}，共 ${rows.value.length} 条。`
})
async function load() {
  error.value = ''
  try {
    const result = await apiClient.get<Overview>('/anomalies/overview', {signal:controller.signal,timeout:30000})
    data.value = result.data
  } catch (failure) {
    if (!isRequestCanceled(failure)) error.value = normalizeApiFailure(failure).message
  }
}
onMounted(load)
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <section class="overview" aria-label="全站异动">
    <div class="toolbar">
      <h2>全站异动 · 近 90 天</h2>
      <select aria-label="风险筛选" v-model="selected" @change="limit=12">
        <option value="all">全部等级</option>
        <option v-for="(label,key) in levels" :key="key" :value="key">{{ label }}</option>
      </select>
    </div>
    <p v-if="error" role="alert">{{ error }} <button @click="load">重试</button></p>
    <p v-else-if="!data" role="status">正在汇总公开报价…</p>
    <template v-else>
      <RiskEvaluation :rows="rows" :scope="scope" />
      <p v-if="!rows.length" role="status">当前范围内没有符合条件的异动。</p>
      <article v-for="row in rows.slice(0,limit)" :key="row.series_id+'-'+row.date">
        <div class="toolbar">
          <a data-risk-link :href="'/anomalies?herb='+row.herb_id+'&series='+row.series_id+'&end_date='+data.end_date+'&event='+row.date">
            {{ row.herb }} · {{ row.market }} · {{ row.origin }} · {{ row.specification }} ↗
          </a>
          <b class="grade" :class="row.risk.level">{{ levels[row.risk.level] }}</b>
        </div>
        <p>{{ row.date }}　{{ Number(row.previous_price) }} → {{ Number(row.price) }} 元　{{ row.change_percent }}%</p>
        <p>{{ row.risk.summary }}{{ row.risk.action }}</p>
        <small>第 7 天回看　{{ outcome(row) }}</small>
      </article>
      <button v-if="rows.length>limit" @click="limit+=12">加载更多</button>
    </template>
  </section>
</template>

<style scoped>
@import '../styles/risk.css';
.overview {padding:var(--space-5);border:1px solid var(--color-line);border-radius:var(--radius-card);line-height:1.65}
.toolbar {display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
h2 {font-size:1.2rem;margin:0}
section>.toolbar {margin-bottom:20px}
button,select {padding:9px 16px;color:var(--color-primary);background:white;border:1px solid var(--color-line-strong);border-radius:8px;cursor:pointer}
article {margin-top:18px;padding-top:18px;border-top:1px solid var(--color-line)}
a {color:var(--color-primary);font-weight:600}
p {margin:8px 0}
small {color:var(--color-muted-strong)}
button {margin-top:16px}
</style>
