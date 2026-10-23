<script setup lang="ts">
import { computed, useId } from 'vue'

import type {
  DimensionOption,
  Herb,
  HerbFilters,
  SeriesCombination,
  SpecificationOption,
} from '../api/types'

const props = withDefaults(
  defineProps<{
    herbs: readonly Herb[]
    filters: HerbFilters | null
    herbId: number | null
    marketId: number | null
    originId: number | null
    specificationId: number | null
    showMarket?: boolean
    loading?: boolean
    error?: string | null
  }>(),
  {
    showMarket: true,
    loading: false,
    error: null,
  },
)

const emit = defineEmits<{
  'update:herbId': [value: number | null]
  'update:marketId': [value: number | null]
  'update:originId': [value: number | null]
  'update:specificationId': [value: number | null]
  retry: []
}>()

const prefix = `series-filter-${useId()}`

function uniqueDimensions(
  combinations: readonly SeriesCombination[],
  idKey: 'market_id' | 'origin_id',
  codeKey: 'market_code' | 'origin_code',
  nameKey: 'market_name' | 'origin_name',
): DimensionOption[] {
  const values = new Map<number, DimensionOption>()
  for (const combination of combinations) {
    values.set(combination[idKey], {
      id: combination[idKey],
      code: combination[codeKey],
      name: combination[nameKey],
    })
  }
  return [...values.values()]
}

function uniqueSpecifications(combinations: readonly SeriesCombination[]): SpecificationOption[] {
  const values = new Map<number, SpecificationOption>()
  for (const combination of combinations) {
    values.set(combination.specification_id, {
      id: combination.specification_id,
      name: combination.specification_name,
    })
  }
  return [...values.values()]
}

const combinations = computed(() => props.filters?.combinations ?? [])
const marketOptions = computed(() =>
  uniqueDimensions(combinations.value, 'market_id', 'market_code', 'market_name'),
)
const originOptions = computed(() => {
  const candidates = props.showMarket && props.marketId !== null
    ? combinations.value.filter((item) => item.market_id === props.marketId)
    : combinations.value
  return uniqueDimensions(candidates, 'origin_id', 'origin_code', 'origin_name')
})
const specificationOptions = computed(() => {
  const candidates = combinations.value.filter((item) => {
    const marketMatches = !props.showMarket || props.marketId === null || item.market_id === props.marketId
    const originMatches = props.originId === null || item.origin_id === props.originId
    return marketMatches && originMatches
  })
  return uniqueSpecifications(candidates)
})

const dimensionDisabled = computed(() => props.loading || props.error !== null || props.filters === null)

function numberValue(event: Event): number | null {
  const raw = (event.target as HTMLSelectElement).value
  return raw === '' ? null : Number(raw)
}

function selectHerb(event: Event): void {
  emit('update:herbId', numberValue(event))
  emit('update:marketId', null)
  emit('update:originId', null)
  emit('update:specificationId', null)
}

function selectMarket(event: Event): void {
  emit('update:marketId', numberValue(event))
  emit('update:originId', null)
  emit('update:specificationId', null)
}

function selectOrigin(event: Event): void {
  emit('update:originId', numberValue(event))
  emit('update:specificationId', null)
}
</script>

<template>
  <section class="series-filters" aria-label="价格查询条件">
    <div class="filter-field">
      <label :for="`${prefix}-herb`">选择药材</label>
      <select
        :id="`${prefix}-herb`"
        name="药材"
        :value="herbId ?? ''"
        :disabled="herbs.length === 0"
        @change="selectHerb"
      >
        <option value="" disabled>请选择药材</option>
        <option v-for="herb in herbs" :key="herb.id" :value="herb.id">{{ herb.name }}</option>
      </select>
    </div>

    <div v-if="showMarket" class="filter-field">
      <label :for="`${prefix}-market`">选择市场</label>
      <select
        :id="`${prefix}-market`"
        name="市场"
        :value="marketId ?? ''"
        :disabled="dimensionDisabled"
        @change="selectMarket"
      >
        <option value="">请选择市场</option>
        <option v-for="market in marketOptions" :key="market.id" :value="market.id">
          {{ market.name }}
        </option>
      </select>
    </div>

    <div class="filter-field">
      <label :for="`${prefix}-origin`">选择产地</label>
      <select
        :id="`${prefix}-origin`"
        name="产地"
        :value="originId ?? ''"
        :disabled="dimensionDisabled || (showMarket && marketId === null)"
        @change="selectOrigin"
      >
        <option value="">请选择产地</option>
        <option v-for="origin in originOptions" :key="origin.id" :value="origin.id">
          {{ origin.name }}
        </option>
      </select>
    </div>

    <div class="filter-field">
      <label :for="`${prefix}-specification`">选择规格</label>
      <select
        :id="`${prefix}-specification`"
        name="规格"
        :value="specificationId ?? ''"
        :disabled="dimensionDisabled || originId === null"
        @change="emit('update:specificationId', numberValue($event))"
      >
        <option value="">请选择规格</option>
        <option v-for="specification in specificationOptions" :key="specification.id" :value="specification.id">
          {{ specification.name }}
        </option>
      </select>
    </div>

    <p v-if="loading" class="filter-status" role="status" aria-live="polite">筛选条件加载中</p>
    <div v-else-if="error" class="filter-error" role="alert">
      <span>{{ error }}</span>
      <button type="button" name="重新加载筛选条件" @click="emit('retry')">重新加载</button>
    </div>
  </section>
</template>

<style scoped>
.series-filters {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
  padding: var(--space-5);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-card);
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

.filter-field {
  display: grid;
  min-width: 0;
  gap: var(--space-2);
}

label {
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
  font-weight: 600;
}

select {
  width: 100%;
  min-height: 44px;
  padding: 0 var(--space-3);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-ink);
}

select:disabled {
  background: var(--color-canvas-deep);
  color: var(--color-muted-strong);
}

.filter-status,
.filter-error {
  grid-column: 1 / -1;
  margin: 0;
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
}

.filter-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.filter-error button {
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--color-primary-dark);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-primary-dark);
  cursor: pointer;
}

@media (max-width: 820px) {
  .series-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 520px) {
  .series-filters {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
