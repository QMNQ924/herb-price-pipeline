<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { Herb, PredictionSeries } from '../api/types'
import HerbSelector from '../components/HerbSelector.vue'
import PredictionChart from '../components/PredictionChart.vue'
import { compactQuery, queryPage } from '../lib/exploration'

const route = useRoute()
const router = useRouter()
const herbs = ref<Herb[]>([])
const herbId = ref<number | null>(null)
const prediction = ref<PredictionSeries | null>(null)
const herbsLoading = ref(false)
const predictionLoading = ref(false)
const error = ref<string | null>(null)
let herbController: AbortController | null = null
let predictionController: AbortController | null = null
let herbRequest = 0
let predictionRequest = 0

const currentHerb = computed(() => herbs.value.find((herb) => herb.id === herbId.value) ?? null)
const historyHref = computed(() => `/prices?${new URLSearchParams(compactQuery({ herb: herbId.value }) as Record<string, string>).toString()}`)

function syncUrl(): void {
  void router.replace({ query: compactQuery({ herb: herbId.value }) })
}

function cancelPrediction(): void {
  predictionRequest += 1
  predictionController?.abort()
  predictionController = null
  predictionLoading.value = false
}

async function loadPrediction(): Promise<void> {
  cancelPrediction()
  prediction.value = null
  error.value = null
  if (!currentHerb.value) return
  const requestId = ++predictionRequest
  const controller = new AbortController()
  predictionController = controller
  predictionLoading.value = true
  try {
    const response = await apiClient.get<PredictionSeries>(`/predictions/${currentHerb.value.primary_series_id}`, {
      signal: controller.signal,
    })
    if (requestId === predictionRequest) prediction.value = response.data
  } catch (requestError: unknown) {
    if (requestId !== predictionRequest || isRequestCanceled(requestError)) return
    error.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === predictionRequest) {
      predictionLoading.value = false
      if (predictionController === controller) predictionController = null
    }
  }
}

async function loadHerbs(): Promise<void> {
  herbController?.abort()
  const requestId = ++herbRequest
  const controller = new AbortController()
  herbController = controller
  herbsLoading.value = true
  error.value = null
  let shouldLoadPrediction = false
  try {
    const response = await apiClient.get<Herb[]>('/herbs', { signal: controller.signal })
    if (requestId !== herbRequest) return
    herbs.value = response.data
    const requested = queryPage(route.query, 'herb', 0)
    herbId.value = response.data.some((herb) => herb.id === requested)
      ? requested
      : (response.data[0]?.id ?? null)
    syncUrl()
    shouldLoadPrediction = true
  } catch (requestError: unknown) {
    if (requestId !== herbRequest || isRequestCanceled(requestError)) return
    error.value = normalizeApiFailure(requestError).message
  } finally {
    if (requestId === herbRequest) {
      herbsLoading.value = false
      if (herbController === controller) herbController = null
    }
  }
  if (shouldLoadPrediction) void loadPrediction()
}

function selectHerb(value: number | null): void {
  if (value === null || value === herbId.value || !herbs.value.some((herb) => herb.id === value)) return
  herbId.value = value
  syncUrl()
  void loadPrediction()
}

onMounted(() => { void loadHerbs() })
onBeforeUnmount(() => {
  herbRequest += 1
  herbController?.abort()
  herbController = null
  cancelPrediction()
})
</script>

<template>
  <section class="prediction-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">核心功能</p>
        <h1>价格预测</h1>
        <p>基于历史行情分析未来价格变化趋势</p>
      </div>
      <HerbSelector :model-value="herbId" :herbs="herbs" :loading="herbsLoading" @update:model-value="selectHerb" />
    </header>

    <div v-if="error" class="state-card" role="alert">
      <span>{{ error }}</span>
      <button type="button" name="重新加载价格预测" @click="herbs.length ? loadPrediction() : loadHerbs()">重新加载</button>
    </div>
    <p v-else-if="predictionLoading" class="state-card" role="status">价格预测加载中</p>

    <article v-else-if="prediction && !prediction.enabled" class="preparing-card">
      <div class="status-mark" aria-hidden="true">筹</div>
      <div>
        <p class="status-label">模型准备状态</p>
        <h2>{{ prediction.message }}</h2>
        <p>当前页面已预留预测结果展示能力，模型发布后将直接读取真实预测结果。</p>
      </div>
      <dl>
        <div><dt>预测周期</dt><dd>模型发布后展示</dd></div>
        <div><dt>预测曲线</dt><dd>不展示虚假数值</dd></div>
        <div><dt>可信区间</dt><dd>随真实结果提供</dd></div>
      </dl>
    </article>

    <article v-else-if="prediction && prediction.enabled" class="ready-card">
      <header>
        <p class="status-label">已发布结果</p>
        <h2>未来价格预测</h2>
        <p>{{ currentHerb?.name }}预测价格与可信区间</p>
      </header>
      <PredictionChart :points="prediction.points" />
    </article>

    <nav class="page-actions" aria-label="价格预测相关入口">
      <a href="/" name="返回行情总览">返回行情总览</a>
      <a :href="historyHref" name="查看历史价格">查看历史价格</a>
    </nav>
  </section>
</template>

<style scoped>
.prediction-page { display: grid; gap: var(--space-6); }
.page-heading { display: flex; align-items: end; justify-content: space-between; gap: var(--space-6); }
.page-heading h1, .page-heading p, .preparing-card h2, .preparing-card p, .ready-card h2, .ready-card p { margin: 0; }
.page-heading h1 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: clamp(1.8rem, 5vw, 2.6rem); }
.page-heading p:last-child { margin-top: var(--space-2); color: var(--color-muted-strong); }
.eyebrow, .status-label { color: var(--color-primary-dark); font-size: var(--text-sm); letter-spacing: .08em; }
.state-card { display: flex; min-height: 120px; align-items: center; justify-content: center; flex-wrap: wrap; gap: var(--space-4); margin: 0; padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); color: var(--color-muted-strong); text-align: center; }
.state-card button { padding: var(--space-2) var(--space-4); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-primary-dark); cursor: pointer; }
.preparing-card { display: grid; grid-template-columns: auto minmax(0, 1fr) minmax(260px, .8fr); align-items: center; gap: var(--space-6); padding: var(--space-8); border-radius: var(--radius-card); background: linear-gradient(125deg, var(--color-primary-dark), var(--color-primary)); color: #fff; box-shadow: var(--shadow-card); }
.preparing-card .status-label, .preparing-card p { color: rgba(255,255,255,.84); }
.preparing-card h2 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: var(--text-2xl); }
.preparing-card p:last-child { margin-top: var(--space-2); }
.status-mark { display: grid; width: 64px; height: 64px; place-items: center; border: 1px solid rgba(255,255,255,.5); border-radius: 50%; background: rgba(255,255,255,.12); font-family: var(--font-serif); font-size: var(--text-xl); }
dl { display: grid; gap: var(--space-3); margin: 0; }
dl div { display: flex; justify-content: space-between; gap: var(--space-4); padding-bottom: var(--space-2); border-bottom: 1px solid rgba(255,255,255,.25); }
dt { font-weight: 700; } dd { margin: 0; color: rgba(255,255,255,.84); text-align: right; }
.ready-card { padding: var(--space-6); border: 1px solid var(--color-line); border-radius: var(--radius-card); background: var(--color-surface); box-shadow: var(--shadow-card); }
.ready-card header { margin-bottom: var(--space-5); }
.ready-card h2 { margin-top: var(--space-1); font-family: var(--font-serif); font-size: var(--text-2xl); }
.ready-card header p:last-child { margin-top: var(--space-2); color: var(--color-muted-strong); }
.page-actions { display: flex; flex-wrap: wrap; gap: var(--space-3); }
.page-actions a { padding: var(--space-3) var(--space-5); border: 1px solid var(--color-primary-dark); border-radius: var(--radius-control); color: var(--color-primary-dark); text-decoration: none; }
.page-actions a:last-child { background: var(--color-primary-dark); color: #fff; }
@media (max-width: 760px) { .page-heading { align-items: stretch; flex-direction: column; } .preparing-card { grid-template-columns: minmax(0, 1fr); padding: var(--space-6); } .status-mark { width: 52px; height: 52px; } }
</style>
