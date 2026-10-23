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
  {
    loading: false,
    disabled: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: number | null]
}>()

const inputId = `herb-selector-${useId()}`
const statusId = `${inputId}-status`
const isEmpty = computed(() => props.herbs.length === 0)
const isDisabled = computed(() => props.disabled || props.loading || isEmpty.value)
const hasValidSelection = computed(
  () => props.modelValue !== null && props.herbs.some((herb) => herb.id === props.modelValue),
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
    <label :for="inputId">选择药材</label>
    <div class="select-wrap">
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
          <option v-for="herb in herbs" :key="herb.id" :value="herb.id">
            {{ herb.name }}
          </option>
        </template>
      </select>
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

label {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
  font-weight: 600;
}

.select-wrap {
  position: relative;
}

.select-wrap::after {
  position: absolute;
  top: 50%;
  right: var(--space-4);
  width: 7px;
  height: 7px;
  border-right: 2px solid var(--color-primary);
  border-bottom: 2px solid var(--color-primary);
  content: '';
  pointer-events: none;
  transform: translateY(-70%) rotate(45deg);
}

select {
  width: 100%;
  min-height: 44px;
  padding: 0 calc(var(--space-8) + var(--space-2)) 0 var(--space-4);
  appearance: none;
  border: 1px solid var(--color-line);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-ink);
  cursor: pointer;
  font: inherit;
}

select:disabled {
  background: var(--color-canvas-deep);
  color: var(--color-muted-strong);
  cursor: not-allowed;
}

.selector-status {
  margin: 0;
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
}

@media (max-width: 767px) {
  .herb-selector {
    width: 100%;
  }
}
</style>
