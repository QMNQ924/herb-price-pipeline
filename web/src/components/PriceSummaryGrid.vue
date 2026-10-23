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
  gap: var(--space-4);
}

.summary-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

.summary-label,
.summary-value {
  margin: 0;
}

.summary-label {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
}

.summary-value {
  margin-top: var(--space-2);
  font-size: var(--text-lg);
  font-weight: 700;
  overflow-wrap: anywhere;
}

.summary-value.is-up {
  color: var(--color-primary-dark);
}

.summary-value.is-down {
  color: var(--color-down);
}

@media (max-width: 760px) {
  .summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 380px) {
  .summary-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
