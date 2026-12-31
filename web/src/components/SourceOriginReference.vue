<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  distinct, downloadCsv, prices, sortText, sources, unitText, type Basket,
} from '../lib/source-comparison'

const props = defineProps<{ baskets: Basket[]; day: string; dates: string[] }>()
const emit = defineEmits<{ 'update:day': [day: string] }>()
const selectedDay = computed({
  get: () => props.day,
  set: (value: string) => emit('update:day', value),
})
const herb = ref('')
const herbs = computed(() => distinct(props.baskets.map(b => b.herb)))
const selections = ref<Record<string, string>>({})
watch(() => props.day, () => { selections.value = {} })

const rows = computed(() => {
  const result = []
  for (const basket of props.baskets) {
    if (herb.value && herb.value !== basket.herb) continue
    const id = JSON.stringify([basket.herb, basket.market, basket.origin])
    const sites = sources.map(site => ({
      site,
      options: basket.offers.filter(offer => offer.source === site.key
        && Number.isFinite(offer.quotes[props.day]) && offer.quotes[props.day] > 0),
    }))
    if (sites.some(s => !s.options.length)) continue
    const shared = sites[0].options.find(o => sites.every(s => s.options.some(a => a.spec === o.spec)))
    const columns = sites.map(({ site, options }) => {
      const key = id + site.key
      const spec = selections.value[key] ?? shared?.spec
      const selected = options.find(o => o.spec === spec) ?? options[0]
      return { site, key, options, selected }
    })
    const identical = columns.every(c => c.selected.spec === columns[0].selected.spec)
    result.push({ id, basket, columns, identical, status: identical ? '规格一致' : '规格不同' })
  }
  return result.sort((a, b) => sortText(a.basket.herb, b.basket.herb)
    || sortText(a.basket.market, b.basket.market) || sortText(a.basket.origin, b.basket.origin))
})

function reset() {
  herb.value = ''
  selections.value = {}
}

function exportTable() {
  const headers = sources.flatMap(s => [s.name + '规格', s.name + '报价', s.name + '单位'])
  const entries = rows.value.map(({ basket, columns, status }) => [
    props.day, basket.herb, basket.market, basket.origin, status,
    ...columns.flatMap(({ selected }) => [selected.spec, selected.quotes[props.day], unitText(selected.unit)]),
  ])
  downloadCsv('同产地选规-' + props.day, [['报价日', '药材', '市场', '产地', '规格对照', ...headers], ...entries])
}
</script>

<template>
  <section class="reference" aria-label="同产地选规">
    <div class="filters">
      <label>报价日<select v-model="selectedDay" aria-label="报价日" :disabled="!dates.length">
        <option v-for="d in dates" :key="d">{{ d }}</option>
      </select></label>
      <label>药材<select v-model="herb" aria-label="药材">
        <option value="">全部药材</option><option v-for="h in herbs" :key="h">{{ h }}</option>
      </select></label>
      <button class="reset" @click="reset">重置选规</button>
      <button class="primary" :disabled="!rows.length" @click="exportTable">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
          <path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>
        </svg>导出 CSV
      </button>
    </div>
    <div v-if="rows.length" class="summary">
      <strong role="status">{{ rows.length }} 组同市场、同产地的三站报价</strong>
      <span>优先选择三站同名规格。规格不同的报价仅供参考。</span>
    </div>
    <div v-if="rows.length" :key="day + herb" class="table-wrap" tabindex="0">
      <table aria-label="三站同产地报价与规格">
        <thead><tr>
          <th scope="col">药材 · 市场 · 产地</th>
          <th v-for="site in sources" :key="site.key" scope="col">{{ site.name }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="{ id, basket, columns, status, identical } in rows" :key="id">
            <th scope="row">
              <strong>{{ basket.herb }}</strong>
              <small>{{ basket.market }} · {{ basket.origin }}</small>
              <span class="status" :class="{ different: !identical }">{{ status }}</span>
            </th>
            <td v-for="{ site, key, options, selected } in columns" :key="site.key">
              <div class="source">
                <span class="site">{{ site.name }}</span>
                <label class="picker" :class="{ multiple: options.length > 1 }">
                  <span class="quote" aria-hidden="true">
                    <span>{{ selected.spec }}</span>
                    <strong>{{ prices.format(selected.quotes[day]) }} <small>{{ unitText(selected.unit) }}</small></strong>
                  </span>
                  <select :aria-label="[basket.herb, basket.market, basket.origin, site.name, '规格'].join(' ')"
                    :value="selected.spec" :disabled="options.length === 1"
                    @change="selections[key] = ($event.target as HTMLSelectElement).value">
                    <option v-for="offer in options" :key="offer.spec" :value="offer.spec">
                      {{ offer.spec }} · {{ prices.format(offer.quotes[day]) }} {{ unitText(offer.unit) }}
                    </option>
                  </select>
                </label>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="notice" role="status">当日暂无三站同时报价的同市场、同产地药材，请调整日期或药材。</p>
  </section>
</template>

<style scoped>
.reference { min-width: 0; font-size: 14px; font-variant-numeric: tabular-nums; }
.filters, .summary, .quote { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 14px; }
.filters { align-items: flex-end; }
label { display: grid; min-width: 0; gap: 5px; color: var(--color-muted-strong); font-size: 13px; }
.filters label { flex: 1 1 140px; max-width: 260px; }
select, button { min-width: 0; height: 40px; border: 1px solid var(--color-line-strong); border-radius: var(--radius-control); background: white; cursor: pointer; }
select { width: 100%; padding: 0 10px; color: var(--color-ink); font-size: 14px; }
select:disabled { cursor: default; }
select:hover:enabled, .reset:hover { border-color: var(--color-primary); }
button { color: var(--color-primary); padding: 0 16px; font-weight: 600; }
.primary { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 0 18px; background: var(--color-primary); border-color: transparent; color: white; }
.primary:hover:enabled { background: var(--color-primary-dark); }
.primary:disabled { opacity: .5; cursor: default; }
.summary { margin: 24px 0 12px; justify-content: space-between; }
strong { font-weight: 600; font-size: 15px; }
.summary span, small, .quote span { color: var(--color-muted-strong); font-size: 13px; font-weight: 400; }
.table-wrap { max-height: 68vh; overflow: auto; border: 1px solid var(--color-line); border-radius: var(--radius-card); }
table { width: 100%; table-layout: fixed; border-spacing: 0; text-align: left; }
th, td { padding: 12px; overflow-wrap: anywhere; }
thead th { position: sticky; top: 0; color: var(--color-primary-dark); background: var(--color-primary-soft); font-weight: 600; }
thead th:first-child { width: 18%; }
tbody th small { display: block; margin-top: 3px; }
.status { display: inline-block; margin-top: 6px; font-size: 12px; color: var(--color-primary); background: var(--color-primary-soft); border-radius: 4px; padding: 2px 6px; }
.different { background: var(--color-gold-soft); color: #885727; }
.site { display: none; font-size: 13px; color: var(--color-muted-strong); }
.picker { position: relative; padding: 8px 10px; border: 1px solid transparent; border-radius: var(--radius-control); min-height: 40px; }
.picker select { position: absolute; inset: 0; height: 100%; opacity: 0; }
.multiple { padding-right: 28px; border-color: var(--color-line-strong); background: white; }
.multiple:hover, .multiple:focus-within { border-color: var(--color-primary); }
.multiple:focus-within { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.multiple::after { content: ''; position: absolute; right: 12px; top: calc(50% - 5px); width: 6px; height: 6px; border: solid var(--color-primary); border-width: 0 2px 2px 0; transform: rotate(45deg); pointer-events: none; }
.quote { justify-content: space-between; gap: 3px 6px; }
.quote strong { white-space: nowrap; color: var(--color-ink); }
tbody tr:not(:last-child) > * { border-bottom: 1px solid var(--color-line); }
tbody tr:hover { background: var(--color-surface-soft); }
.notice { margin: 30px 0; padding: 52px 8px; text-align: center; color: var(--color-muted-strong); background: var(--color-surface-soft); }
@media (max-width: 960px) {
  th, td { padding: 10px 7px; }
  select { padding: 0 5px; }
  .filters { gap: 10px; }
}
@media (max-width: 800px) {
  .filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters label { max-width: none; }
  .summary { margin: 20px 0 12px; }
  .summary strong { font-size: 14px; }
  .table-wrap { max-height: none; overflow: visible; }
  table, tbody, .site { display: block; }
  thead { display: none; }
  tbody tr { display: grid; gap: 12px; padding: 14px; }
  tbody tr + tr { border-top: 1px solid var(--color-line); }
  tbody tr:not(:last-child) > * { border: none; }
  th, td { padding: 0; min-width: 0; }
  th { display: grid; grid-template-columns: 1fr auto; align-items: center; }
  .status { grid-area: 1 / 2 / 3 / 3; margin: 0; }
  .source { display: grid; grid-template-columns: 82px minmax(0, 1fr); align-items: center; gap: 5px; }
}
@media (max-width: 370px) {
  tbody tr { padding: 10px; }
  button { padding-inline: 4px; }
  .source { grid-template-columns: 1fr; }
}
</style>
