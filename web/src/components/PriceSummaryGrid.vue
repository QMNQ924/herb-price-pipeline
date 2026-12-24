<script setup lang="ts">
import { computed } from 'vue'

import type { PriceSummary } from '../api/types'
import { formatPrice } from '../lib/format-price'

const props = defineProps<{ summary: PriceSummary }>()

const values = computed(() => [
  { label: '最高价', value: price(props.summary.highest_price), tone: 'neutral' },
  { label: '最低价', value: price(props.summary.lowest_price), tone: 'neutral' },
  { label: '平均价', value: price(props.summary.average_price), tone: 'neutral' },
  {
    label: '区间涨跌',
    value: percent(props.summary.range_change_percent),
    tone: percentTone(props.summary.range_change_percent),
  },
])

function price(value: string | null): string {
  return value === null ? '暂无足够历史数据' : `${formatPrice(value)} 元`
}

function percent(value: string | null): string {
  if (value === null) return '暂无足够历史数据'
  return `${Number(value) > 0 ? '+' : ''}${value}%`
}

function percentTone(value: string | null): 'up' | 'down' | 'neutral' {
  if (value === null || Number(value) === 0) return 'neutral'
  return Number(value) > 0 ? 'up' : 'down'
}
</script>

<template>
  <section class="summary-grid" aria-label="价格统计摘要">
    <article v-for="item in values" :key="item.label" data-testid="summary-metric" class="summary-card">
      <p class="summary-label">{{ item.label }}</p>
      <p class="summary-value" :class="`is-${item.tone}`">{{ item.value }}</p>
    </article>
  </section>
</template>

<style scoped>
.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  background: var(--color-surface-soft);
  padding: 20px 0;
  border-radius: var(--radius-md);
  gap: 20px 0;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.summary-card + .summary-card { border-left: 1px solid var(--color-line); }
.summary-label { margin: 0; font-size: var(--text-sm); }
.summary-value { margin: 4px 0 0; font-size: var(--text-xl); font-weight: 600; }
@media (max-width: 760px) {
  .summary-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .summary-card:nth-child(odd) { border-left: 0; }
  .summary-value { font-size: var(--text-base); }
}
</style>
