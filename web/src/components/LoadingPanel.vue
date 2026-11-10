<script setup lang="ts">
interface Props {
  message?: string
}

withDefaults(defineProps<Props>(), {
  message: '数据加载中，请稍候',
})
</script>

<template>
  <div class="loading-panel" role="status" aria-live="polite" aria-atomic="true" :aria-label="message">
    <div class="loading-graphic" aria-hidden="true">
      <div class="spinner">
        <div class="ring ring-1"></div>
        <div class="ring ring-2"></div>
        <div class="ring ring-3"></div>
        <div class="center-dot"></div>
      </div>
    </div>
    <p class="loading-message">{{ message }}</p>
  </div>
</template>

<style scoped>
.loading-panel {
  display: grid;
  place-items: center;
  gap: var(--space-4);
  min-height: 220px;
  padding: var(--space-10) var(--space-6);
  border-radius: var(--radius-xl);
  background: linear-gradient(135deg, var(--color-canvas) 0%, var(--color-surface) 100%);
  text-align: center;
}

.loading-graphic {
  position: relative;
  width: 52px;
  height: 52px;
}

.spinner {
  position: relative;
  width: 100%;
  height: 100%;
}

.ring {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  border: 2px solid transparent;
  animation: spin linear infinite;
}

.ring-1 {
  border-top-color: var(--color-primary);
  animation-duration: 0.9s;
}

.ring-2 {
  inset: 8px;
  border-top-color: var(--color-gold);
  animation-duration: 1.2s;
  animation-direction: reverse;
}

.ring-3 {
  inset: 16px;
  border-top-color: var(--color-primary-300, #ff9d93);
  animation-duration: 0.7s;
}

.center-dot {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-primary);
  animation: pulse-dot 1.2s ease-in-out infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

@keyframes pulse-dot {
  0%, 100% { transform: translate(-50%, -50%) scale(1); opacity: 1; }
  50% { transform: translate(-50%, -50%) scale(0.6); opacity: 0.5; }
}

.loading-message {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  color: var(--color-muted);
  letter-spacing: 0.04em;
}
</style>
