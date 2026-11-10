<script setup lang="ts">
interface Props {
  label: string
  value: string | null
  suffix?: string
  tone?: 'up' | 'down' | 'neutral'
  note?: string | null
}
withDefaults(defineProps<Props>(), { suffix: '', tone: 'neutral', note: null })
</script>

<template>
  <article class="metric-card" :class="`tone-${tone}`" data-testid="price-metric">
    <header class="metric-header">
      <span class="metric-label">{{ label }}</span>
      <span class="metric-tone-icon" aria-hidden="true">
        <span v-if="tone === 'up'">↑</span>
        <span v-else-if="tone === 'down'">↓</span>
        <span v-else>—</span>
      </span>
    </header>
    <div class="metric-body">
      <span v-if="value === null" class="metric-empty">暂无数据</span>
      <template v-else>
        <strong class="metric-value">{{ value }}</strong>
        <span v-if="suffix" class="metric-suffix">{{ suffix }}</span>
      </template>
    </div>
    <footer v-if="note" class="metric-note">{{ note }}</footer>
  </article>
</template>

<style scoped>
.metric-card {
  position: relative;
  padding: var(--space-5);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
  transition: box-shadow var(--duration-base) var(--ease-out), transform var(--duration-base) var(--ease-spring);
}
.metric-card:hover { box-shadow: var(--shadow-md); transform: translateY(-1px); }
.metric-card::before {
  content: '';
  position: absolute;
  top: 0; left: 0; bottom: 0;
  width: 3px;
  background: var(--color-neutral-200);
  border-radius: var(--radius-xs) 0 0 var(--radius-xs);
}
.metric-card.tone-up::before { background: var(--color-up); }
.metric-card.tone-down::before { background: var(--color-down); }
.metric-card.tone-neutral::before { background: var(--color-primary); }
.metric-card.tone-up::after { content: ''; position: absolute; inset: 0; background: radial-gradient(ellipse at 90% 10%, rgba(22,163,74,.05) 0%, transparent 60%); pointer-events: none; }
.metric-card.tone-down::after { content: ''; position: absolute; inset: 0; background: radial-gradient(ellipse at 90% 10%, rgba(37,99,235,.05) 0%, transparent 60%); pointer-events: none; }
.metric-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: var(--space-3); }
.metric-label { font-size: var(--text-sm); font-weight: var(--font-semibold); color: var(--color-muted-strong); letter-spacing: .02em; }
.metric-tone-icon { width: 24px; height: 24px; display: grid; place-items: center; border-radius: var(--radius-sm); font-size: var(--text-sm); font-weight: var(--font-bold); }
.tone-up .metric-tone-icon { background: var(--color-up-50); color: var(--color-up-600); }
.tone-down .metric-tone-icon { background: var(--color-down-50); color: var(--color-down-600); }
.tone-neutral .metric-tone-icon { background: var(--color-primary-soft); color: var(--color-primary-dark); }
.metric-body { display: flex; align-items: baseline; gap: var(--space-1); }
.metric-empty { font-size: var(--text-lg); color: var(--color-muted-strong); font-weight: var(--font-semibold); }
.metric-value { font-size: var(--text-2xl); font-weight: var(--font-bold); font-family: var(--font-serif); line-height: 1.2; letter-spacing: -0.01em; color: var(--color-ink); }
.tone-up .metric-value { color: var(--color-up-700); }
.tone-down .metric-value { color: var(--color-down-700); }
.metric-suffix { font-size: var(--text-sm); font-weight: var(--font-semibold); color: var(--color-muted-strong); margin-left: 2px; }
.metric-note { margin-top: var(--space-2); font-size: var(--text-xs); color: var(--color-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
