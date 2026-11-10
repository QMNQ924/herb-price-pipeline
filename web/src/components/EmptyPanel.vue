<script setup lang="ts">
interface Props {
  message?: string
}

withDefaults(defineProps<Props>(), {
  message: '暂无数据',
})
</script>

<template>
  <div class="empty-panel" role="status" aria-live="polite" aria-atomic="true">
    <div class="empty-icon" aria-hidden="true">
      <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
        <circle cx="24" cy="24" r="22" stroke="currentColor" stroke-width="1.5" stroke-dasharray="4 3"/>
        <path d="M16 24h16M24 16v16" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" opacity="0.4"/>
        <circle cx="24" cy="24" r="4" stroke="currentColor" stroke-width="1.5" fill="none"/>
      </svg>
    </div>
    <p class="empty-message">{{ message }}</p>
    <slot />
  </div>
</template>

<style scoped>
.empty-panel {
  display: grid;
  place-items: center;
  gap: var(--space-4);
  min-height: 220px;
  padding: var(--space-10) var(--space-6);
  border: 1.5px dashed var(--color-line-strong);
  border-radius: var(--radius-xl);
  background: linear-gradient(
    135deg,
    var(--color-parchment-50, var(--color-canvas)) 0%,
    var(--color-surface) 100%
  );
  text-align: center;
}

.empty-icon {
  color: var(--color-neutral-300);
  opacity: 0.8;
}

.empty-message {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  color: var(--color-muted);
  max-width: 28ch;
}
</style>
