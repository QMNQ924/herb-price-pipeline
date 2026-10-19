<script setup lang="ts">
withDefaults(
  defineProps<{
    label: string
    value: string | null
    suffix?: string
    tone?: 'up' | 'down' | 'neutral'
    note?: string | null
  }>(),
  {
    suffix: '',
    tone: 'neutral',
    note: null,
  },
)
</script>

<template>
  <article class="metric-card" data-testid="price-metric">
    <p class="metric-label">{{ label }}</p>
    <p v-if="value !== null" class="metric-value" :class="`is-${tone}`">
      {{ value }}<span v-if="suffix"> {{ suffix }}</span>
    </p>
    <p v-else class="metric-value is-empty">暂无数据</p>
    <p v-if="note" class="metric-note">{{ note }}</p>
  </article>
</template>

<style scoped>
.metric-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

.metric-label,
.metric-value,
.metric-note {
  margin: 0;
}

.metric-label,
.metric-note {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
}

.metric-value {
  margin-top: var(--space-2);
  color: var(--color-ink);
  font-family: var(--font-serif);
  font-size: clamp(1.45rem, 4vw, 2rem);
  font-weight: 700;
  line-height: 1.3;
  overflow-wrap: anywhere;
}

.metric-value span {
  font-family: var(--font-sans);
  font-size: var(--text-sm);
  font-weight: 600;
}

.metric-value.is-up {
  color: var(--color-primary-dark);
}

.metric-value.is-down {
  color: var(--color-down);
}

.metric-value.is-empty {
  color: var(--color-muted-strong);
  font-family: var(--font-sans);
  font-size: var(--text-lg);
}

.metric-note {
  margin-top: var(--space-2);
}
</style>
