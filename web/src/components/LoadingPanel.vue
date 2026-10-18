<script setup lang="ts">
withDefaults(defineProps<{ message?: string }>(), {
  message: '数据加载中，请稍候',
})
</script>

<template>
  <div class="state-panel" role="status" aria-live="polite" aria-atomic="true">
    <span class="loading-mark" aria-hidden="true" />
    <p>{{ message }}</p>
  </div>
</template>

<style scoped>
.state-panel {
  display: grid;
  min-height: 180px;
  place-items: center;
  align-content: center;
  gap: var(--space-4);
  padding: var(--space-8);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  color: var(--color-muted-strong);
  text-align: center;
}

.loading-mark {
  width: 30px;
  height: 30px;
  border: 3px solid var(--color-line);
  border-top-color: var(--color-primary);
  border-radius: 50%;
  animation: loading-rotate 0.9s linear infinite;
}

p {
  margin: 0;
}

@keyframes loading-rotate {
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .loading-mark {
    animation: none;
    border-right-color: var(--color-gold);
  }
}
</style>
