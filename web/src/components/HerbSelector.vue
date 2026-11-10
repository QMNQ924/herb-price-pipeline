<script setup lang="ts">
import { computed, useId } from 'vue'
import type { Herb } from '../api/types'

const props = withDefaults(
  defineProps<{
    modelValue: number | null
    herbs: readonly Herb[]
    loading?: boolean
    disabled?: boolean
  }>(),
  { loading: false, disabled: false },
)

const emit = defineEmits<{ 'update:modelValue': [value: number | null] }>()

const inputId = `herb-selector-${useId()}`
const statusId = `${inputId}-status`
const isEmpty = computed(() => props.herbs.length === 0)
const isDisabled = computed(() => props.disabled || props.loading || isEmpty.value)
const hasValidSelection = computed(
  () => props.modelValue !== null && props.herbs.some((h) => h.id === props.modelValue),
)
const displayValue = computed(() =>
  props.loading || isEmpty.value || !hasValidSelection.value ? '' : props.modelValue,
)

function selectHerb(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  emit('update:modelValue', value === '' ? null : Number(value))
}
</script>

<template>
  <div class="herb-selector">
    <label :for="inputId" class="selector-label">选择药材</label>
    <div class="select-wrap" :class="{ 'is-loading': loading, 'is-disabled': isDisabled }">
      <span class="select-prefix" aria-hidden="true">🌿</span>
      <select
        :id="inputId"
        :value="displayValue"
        :disabled="isDisabled"
        :aria-describedby="disabled && !loading && !isEmpty ? statusId : undefined"
        @change="selectHerb"
      >
        <template v-if="loading">
          <option value="">药材加载中</option>
        </template>
        <template v-else-if="isEmpty">
          <option value="">暂无可选药材</option>
        </template>
        <template v-else>
          <option v-if="!hasValidSelection" value="" disabled>请选择药材</option>
          <option v-for="herb in herbs" :key="herb.id" :value="herb.id">{{ herb.name }}</option>
        </template>
      </select>
      <span class="select-arrow" aria-hidden="true"></span>
    </div>
    <p v-if="disabled && !loading && !isEmpty" :id="statusId" class="selector-status">
      当前不可选择
    </p>
  </div>
</template>

<style scoped>
.herb-selector {
  display: grid;
  gap: var(--space-2);
  min-width: min(100%, 220px);
}
.selector-label {
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  color: var(--color-muted-strong);
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.select-wrap {
  position: relative;
  display: flex;
  align-items: center;
  border: 1.5px solid var(--color-line);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  transition: border-color var(--duration-fast), box-shadow var(--duration-fast);
}
.select-wrap:not(.is-disabled):hover { border-color: var(--color-primary-300, #ff9d93); }
.select-wrap:not(.is-disabled):focus-within {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--color-primary) 12%, transparent);
}
.select-wrap.is-disabled { background: var(--color-neutral-50); border-color: var(--color-neutral-200); }
.select-prefix { padding-left: var(--space-3); font-size: 0.9rem; pointer-events: none; flex-shrink: 0; line-height: 1; }
select { flex: 1; min-height: 42px; padding: 0 var(--space-8) 0 var(--space-2); appearance: none; border: 0; background: transparent; color: var(--color-ink); cursor: pointer; font: inherit; font-size: var(--text-sm); font-weight: var(--font-semibold); outline: none; }
select:disabled { color: var(--color-muted-strong); cursor: not-allowed; }
.select-arrow { position: absolute; right: var(--space-4); top: 50%; width: 7px; height: 7px; border-right: 2px solid var(--color-primary); border-bottom: 2px solid var(--color-primary); pointer-events: none; transform: translateY(-70%) rotate(45deg); }
.is-disabled .select-arrow { border-color: var(--color-neutral-300); }
.selector-status { margin: 0; color: var(--color-muted-strong); font-size: var(--text-sm); }
@media (max-width: 767px) { .herb-selector { width: 100%; } }
</style>
