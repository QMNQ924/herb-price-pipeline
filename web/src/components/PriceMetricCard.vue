<script setup lang="ts">
defineProps<{
  label: string
  value: string | null
  suffix: string
  tone: 'up' | 'down' | 'neutral'
}>()
</script>

<template>
  <article class="metric-card" data-testid="price-metric">
    <div>{{ label }}</div>
    <span v-if="value === null">暂无数据</span>
    <template v-else>
      <strong :class="{ 'is-up': tone === 'up', 'is-down': tone === 'down' }">{{ value }}</strong> {{ suffix }}
    </template>
  </article>
</template>

<style scoped>
.metric-card { padding: 0 8px; text-align: center; font-size: 14px; font-variant-numeric: tabular-nums; }
.metric-card + .metric-card { border-left: 1px solid var(--color-line-strong); }
strong { font-size: clamp(20px, 2vw, 28px); }
@media (max-width: 767px) { .metric-card:nth-child(odd) { border-left: 0; } }
</style>
