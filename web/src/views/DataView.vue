<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { PaginatedPriceDetails } from '../api/types'
import SourceQuotes from '../components/SourceQuotes.vue'
import SeriesFilters from '../components/SeriesFilters.vue'
import { useSeriesSelection } from '../composables/useSeriesSelection'
import { compactQuery, dateRangeIsValid, queryDate, queryPage } from '../lib/exploration'
import { formatPrice } from '../lib/format-price'

const route = useRoute()
const router = useRouter()
const selection = useSeriesSelection()
const {
  herbs, filters, herbId, marketId, originId, specificationId, seriesId,
  herbsLoading, filtersLoading, herbsError, filtersError,
} = selection
const startDate = ref(queryDate(route.query, 'start_date'))
const endDate = ref(queryDate(route.query, 'end_date'))
const page = ref(queryPage(route.query, 'page', 1))
const requestedPageSize = queryPage(route.query, 'page_size', 50)
const pageSize = ref(requestedPageSize <= 200 ? requestedPageSize : 50)
const details = ref<PaginatedPriceDetails | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
let controller: AbortController | null = null
let latestRequest = 0

const invalidDateRange = computed(() => !dateRangeIsValid(startDate.value, endDate.value))
const exportHref = computed(() => `/api/v1/exports/prices.csv?${new URLSearchParams(compactQuery({
  series_id: selection.seriesId.value,
  start_date: startDate.value,
  end_date: endDate.value,
}) as Record<string, string>).toString()}`)

function syncUrl(): void {
  if (route.query.source === 'kmzyw' || route.query.source === 'yt1998') return
  void router.replace({ query: compactQuery({
    herb: selection.herbId.value,
    market: selection.marketId.value,
    origin: selection.originId.value,
    specification: selection.specificationId.value,
    series: selection.linkedSeriesId.value,
    start_date: startDate.value,
    end_date: endDate.value,
    page: page.value,
    page_size: pageSize.value,
  }) })
}

function cancelRequest(): void {
  latestRequest += 1
  controller?.abort()
  controller = null
  loading.value = false
}

async function loadDetails(): Promise<void> {
  cancelRequest()
  details.value = null
  error.value = null
  if (selection.seriesId.value === null || invalidDateRange.value) return
  const requestId = ++latestRequest
  const requestController = new AbortController()
  controller = requestController
  loading.value = true
  try {
    const response = await apiClient.get<PaginatedPriceDetails>('/prices', {
      params: {
        series_id: selection.seriesId.value,
        ...(startDate.value ? { start_date: startDate.value } : {}),
        ...(endDate.value ? { end_date: endDate.value } : {}),
        page: page.value,
        page_size: pageSize.value,
      },
      signal: requestController.signal,
    })
    if (requestId === latestRequest) details.value = response.data
  } catch (requestError: unknown) {
    if (requestId !== latestRequest || isRequestCanceled(requestError)) return
    error.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === latestRequest) {
      loading.value = false
      if (controller === requestController) controller = null
    }
  }
}

function selectionChanged(): void {
  page.value = 1
  syncUrl()
}
function changeHerb(value: number | null): void { selection.selectHerb(value); selectionChanged() }
function changeMarket(value: number | null): void { selection.selectMarket(value); selectionChanged() }
function changeOrigin(value: number | null): void { selection.selectOrigin(value); selectionChanged() }
function changeSpecification(value: number | null): void { selection.selectSpecification(value); selectionChanged() }
function changeDates(): void { page.value = 1; syncUrl(); void loadDetails() }
function previousPage(): void {
  if (!details.value?.has_previous || page.value <= 1) return
  page.value -= 1
  syncUrl()
  void loadDetails()
}
function nextPage(): void {
  if (!details.value?.has_next) return
  page.value += 1
  syncUrl()
  void loadDetails()
}

watch(selection.seriesId, () => {
  cancelRequest()
  syncUrl()
  void loadDetails()
})

onBeforeUnmount(cancelRequest)
</script>

<template>
  <section class="data-page">
    <header class="page-heading">
      <p class="eyebrow">公开行情</p>
      <h1>数据明细</h1>
      <p>按来源查看日度报价与来源提供的月度报价</p>
    </header>
    <SourceQuotes :current-herb="herbs.find(h => h.id === herbId)?.name">

    <div v-if="herbsError" class="state-card" role="alert">
      <span>{{ herbsError }}</span>
      <button type="button" name="重新加载药材" @click="selection.loadHerbs">重新加载</button>
    </div>
    <SeriesFilters
      v-else
      :herbs="herbs"
      :filters="filters"
      :herb-id="herbId"
      :market-id="marketId"
      :origin-id="originId"
      :specification-id="specificationId"
      :loading="herbsLoading || filtersLoading"
      :error="filtersError"
      @update:herb-id="changeHerb"
      @update:market-id="changeMarket"
      @update:origin-id="changeOrigin"
      @update:specification-id="changeSpecification"
      @retry="selection.retryFilters"
    />

    <section class="data-tools" aria-label="明细日期范围与导出">
      <label>开始日期<input v-model="startDate" name="开始日期" type="date" @change="changeDates" /></label>
      <label>结束日期<input v-model="endDate" name="结束日期" type="date" @change="changeDates" /></label>
      <a v-if="seriesId !== null && !invalidDateRange" :href="exportHref" name="导出当前数据">导出当前数据</a>
      <a v-if="seriesId !== null && !invalidDateRange" :href="exportHref.replace('prices.csv','prices.xlsx')" title="Excel (.xlsx)">导出电子表格</a>
    </section>

    <p v-if="invalidDateRange" class="state-card" role="alert">开始日期不能晚于结束日期</p>
    <p v-else-if="seriesId === null" class="state-card" role="status">请选择完整的市场、产地和规格</p>
    <div v-else-if="error" class="state-card" role="alert">
      <span>{{ error }}</span>
      <button type="button" name="重新加载数据明细" @click="loadDetails">重新加载</button>
    </div>
    <p v-else-if="loading" class="state-card" role="status">数据明细加载中</p>
    <template v-else-if="details">
      <p v-if="details.items.length === 0" class="state-card" role="status">当前条件暂无价格记录</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th scope="col">日期</th><th scope="col">药材</th><th scope="col">市场</th><th scope="col">产地</th><th scope="col">规格</th><th scope="col">价格</th></tr></thead>
          <tbody>
            <tr v-for="item in details.items" :key="`${item.date}-${item.market}-${item.specification}`">
              <td>{{ item.date }}</td><td>{{ item.herb }}</td><td>{{ item.market }}</td><td>{{ item.origin }}</td><td>{{ item.specification }}</td><td>{{ formatPrice(item.price) }} 元</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav
        v-if="details.items.length > 0 || details.has_previous || details.has_next"
        class="pagination"
        aria-label="数据明细分页"
      >
        <button type="button" name="上一页" :disabled="!details.has_previous" @click="previousPage">上一页</button>
        <span>第 {{ details.page }} 页</span>
        <button type="button" name="下一页" :disabled="!details.has_next" @click="nextPage">下一页</button>
      </nav>
    </template>
    </SourceQuotes>
  </section>
</template>

<style scoped>
.data-page { display: grid; gap: var(--space-6); }
.page-heading h1, .page-heading p { margin: 0; }
.page-heading h1 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: clamp(1.8rem, 5vw, 2.6rem); }
.page-heading p:last-child { margin-top: var(--space-2); color: var(--color-muted-strong); }
.eyebrow { color: var(--color-primary-dark); font-size: var(--text-sm); letter-spacing: normal; }
.data-tools { display: flex; align-items: end; flex-wrap: wrap; gap: var(--space-4); padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); }
.data-tools label { display: grid; gap: var(--space-2); color: var(--color-muted-strong); font-size: var(--text-sm); font-weight: 600; }
.data-tools input { min-height: 42px; padding: 0 var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-control); }
.data-tools a { margin-left: auto; padding: var(--space-2) var(--space-5); border-radius: var(--radius-control); background: var(--color-primary-dark); color: #fff; text-decoration: none; }
.state-card { display: flex; min-height: 86px; align-items: center; justify-content: center; flex-wrap: wrap; gap: var(--space-4); margin: 0; padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); color: var(--color-muted-strong); text-align: center; }
.state-card button { padding: var(--space-2) var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
.table-wrap { overflow-x: auto; border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); box-shadow: var(--shadow-card); }
table { width: 100%; border-collapse: collapse; min-width: 700px; }
th, td { padding: var(--space-4); border-bottom: 1px solid var(--color-line); text-align: left; }
th { color: var(--color-muted-strong); font-size: var(--text-sm); }
tbody tr:last-child td { border-bottom: 0; }
.pagination { display: flex; align-items: center; justify-content: center; gap: var(--space-4); }
.pagination button { min-height: 40px; padding: 0 var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
.pagination button:disabled { border-color: var(--color-line); color: var(--color-muted-strong); cursor: not-allowed; }
@media (max-width: 560px) { .data-tools { align-items: stretch; flex-direction: column; } .data-tools input { width: 100%; } .data-tools a { margin-left: 0; text-align: center; } }
</style>
