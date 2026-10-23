<script setup lang="ts">
withDefaults(defineProps<{ message?: string }>(), {
  message: '暂无数据',
})
</script>

<template>
  <div class="state-panel" role="status" aria-live="polite" aria-atomic="true">
    <span class="empty-mark" aria-hidden="true">药</span>
    <p>{{ message }}</p>
    <div v-if="$slots.default" class="state-action">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.state-panel {
  display: grid;
  min-height: 180px;
  place-items: center;
  align-content: center;
  gap: var(--space-3);
  padding: var(--space-8);
  border: 1px dashed var(--color-line);
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--color-surface) 72%, transparent);
  color: var(--color-muted-strong);
  text-align: center;
}

.empty-mark {
  display: grid;
  width: 44px;
  height: 44px;
  place-items: center;
  border: 1px solid color-mix(in srgb, var(--color-gold) 65%, var(--color-line));
  border-radius: 50%;
  background: var(--color-gold-soft);
  color: var(--color-primary-dark);
  font-family: var(--font-serif);
}

p {
  margin: 0;
}

.state-action {
  margin-top: var(--space-2);
}
</style>
