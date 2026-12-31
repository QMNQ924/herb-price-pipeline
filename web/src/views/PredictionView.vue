<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { Herb, PredictionSeries } from '../api/types'
import HerbSelector from '../components/HerbSelector.vue'
import PredictionChart from '../components/PredictionChart.vue'
import { compactQuery, queryPage } from '../lib/exploration'
import { formatPrice } from '../lib/format-price'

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
const forecast = computed(() => prediction.value?.enabled ? prediction.value.forecast : undefined)
const sourceLabel = computed(() => ({ zyctd: '中药材天地网' })[forecast.value?.context.source ?? ''] ?? forecast.value?.context.source)
const firstPoint = computed(() => prediction.value?.points[0])
const hasIntervals = computed(() => prediction.value?.points.some(point => point.lower_price !== null && point.upper_price !== null) ?? false)
const difference = computed(() => forecast.value && firstPoint.value
  ? Number(firstPoint.value.predicted_price) - Number(forecast.value.baseline_price) : null)
const generatedAt = computed(() => prediction.value?.enabled
  ? new Intl.DateTimeFormat('zh-CN', {
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
      hour12: false, timeZone: 'Asia/Shanghai',
    }).format(new Date(prediction.value.generated_at)).replaceAll('/', '-')
  : '')
const historyHref = computed(() => {
  const herb = currentHerb.value
  return herb ? `/prices?herb=${herb.id}&series=${herb.primary_series_id}` : '/prices'
})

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
    const response = await apiClient.get<PredictionSeries>('/predictions/' + currentHerb.value.primary_series_id, {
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
    <header class="page-hero">
      <div class="hero-left">
        <div class="hero-badge">核心功能</div>
        <h1>价格预测</h1>
        <p>结合历史行情，查看价格预测及其验证表现</p>
        <div class="research-links">
          <a :href="herbId ? '/research?herb='+herbId : '/research'">两阶段月度预测</a>
          <a href="/research?tab=factors">特征重要性</a>
          <a href="/research?tab=compare">模型对比</a>
        </div>
      </div>
      <HerbSelector :model-value="herbId" :herbs="herbs" :loading="herbsLoading" @update:model-value="selectHerb" />
    </header>

    <div v-if="error" class="state-card" role="alert">
      <div class="state-icon state-icon--error" aria-hidden="true">⚠</div>
      <p class="state-msg">{{ error }}</p>
      <button class="btn-retry" type="button" name="重新加载价格预测" aria-label="重新加载价格预测" @click="herbs.length ? loadPrediction() : loadHerbs()">重新加载</button>
    </div>
    <div v-else-if="herbsLoading || predictionLoading" class="state-card" role="status" aria-live="polite" aria-atomic="true">
      <div class="loading-spinner" aria-hidden="true">
        <div class="ring r1"></div>
        <div class="ring r2"></div>
      </div>
      <p class="state-msg">预测数据加载中</p>
    </div>
    <div v-else-if="!herbs.length" class="state-card" role="status">
      <p class="state-msg">暂无可查询药材</p>
    </div>

    <article v-else-if="prediction && !prediction.enabled" class="preparing-card">
      <div class="preparing-left">
        <div class="preparing-icon" aria-hidden="true">
          <span>等</span>
        </div>
        <div class="preparing-labels">
          <p class="preparing-eyebrow">发布进度</p>
          <h2>{{ prediction.message }}</h2>
          <p class="preparing-desc">结果发布后，可按日期查看该药材的预测价格；预测区间以模型实际提供为准。</p>
        </div>
      </div>
      <dl class="preparing-meta">
        <div class="meta-item">
          <dt>预测日期</dt>
          <dd>每个预测值对应的日期</dd>
        </div>
        <div class="meta-item">
          <dt>预测价格</dt>
          <dd>以元展示预测走势</dd>
        </div>
        <div class="meta-item">
          <dt>预测区间</dt>
          <dd>以模型实际提供为准</dd>
        </div>
      </dl>
    </article>

    <article v-else-if="prediction && prediction.enabled" class="ready-card">
      <header class="ready-header">
        <div>
          <p class="ready-eyebrow">{{ forecast?.is_stale ? '旧数据推算结果' : '已发布结果' }}</p>
          <h2>{{ forecast ? '周度价格预测' : '未来价格预测' }}</h2>
          <p class="ready-desc">{{ currentHerb?.name }}{{ forecast ? ' · 数据截止后第 1 周的预测结果' : '预测价格' }}</p>
        </div>
        <span v-if="forecast?.is_stale" class="forecast-status" role="status">已过期 · 等待数据更新</span>
      </header>
      <template v-if="forecast">
        <div class="model-heading">
          <h3>{{ forecast.model_label }}</h3>
          <span>版本 {{ prediction.model_version }}</span>
        </div>
        <dl class="forecast-meta">
          <div><dt>数据截止（周）</dt><dd>{{ forecast.data_as_of }}</dd></div>
          <div><dt>预测日期</dt><dd>{{ firstPoint?.target_date ?? '暂无预测点' }}</dd></div>
          <div><dt>生成时间（北京时间）</dt><dd>{{ generatedAt }}</dd></div>
          <div><dt>数据来源</dt><dd>{{ sourceLabel }}</dd></div>
          <div><dt>药材 / 市场</dt><dd>{{ forecast.context.herb }} · {{ forecast.context.market }}</dd></div>
          <div><dt>产地 / 规格</dt><dd>{{ forecast.context.origin }} · {{ forecast.context.specification }}</dd></div>
        </dl>
        <p v-if="forecast.is_stale" class="forecast-note">基于旧数据的推算，目标日期已过；等待数据更新后生成新预测。</p>
        <div v-if="firstPoint" class="forecast-prices">
          <div class="forecast-price forecast-price--model">
            <span>{{ forecast.is_stale ? '数据截止后第 1 周预测价格' : '下一周预测价格' }}</span>
            <strong>{{ formatPrice(firstPoint.predicted_price) }} <small>元</small></strong>
            <p v-if="difference !== null">较最近值 {{ difference > 0 ? '+' : '' }}{{ formatPrice(difference) }} 元</p>
          </div>
          <div class="forecast-price">
            <span>最近值基线</span>
            <strong>{{ formatPrice(forecast.baseline_price) }} <small>元</small></strong>
            <p>基线为最近价格不变的预测</p>
          </div>
        </div>
        <p v-if="prediction.model_name === 'lstm_price_weather' && !forecast.weather_complete" class="forecast-note">天气输入含缺失，按模型缺失标记处理。</p>
      </template>
      <p v-if="prediction.points.length && !hasIntervals" class="forecast-note">该模型暂未提供预测区间。</p>
      <PredictionChart :points="prediction.points" :forecast="forecast" />
      <section v-if="forecast" class="validation-card" aria-labelledby="validation-title">
        <h3 id="validation-title">2025年验证集 MAE（元）</h3>
        <p class="validation-caption">平均绝对误差越低越好；验证结果不代表本次预测的准确度。</p>
        <dl class="validation-values">
          <div><dt>模型</dt><dd>{{ formatPrice(forecast.validation.mae) }}</dd></div>
          <div><dt>最近值基线</dt><dd>{{ formatPrice(forecast.validation.baseline_mae) }}</dd></div>
          <div><dt>验证样本数</dt><dd>{{ forecast.validation.sample_count }}</dd></div>
        </dl>
        <p v-if="forecast.validation.mae > forecast.validation.baseline_mae" class="forecast-note">模型误差高于最近值基线，请同时参考基线结果。</p>
        <p v-if="forecast.validation.changed_mae !== null && forecast.validation.baseline_changed_mae !== null" class="validation-caption">
          价格变化样本 MAE：模型 {{ formatPrice(forecast.validation.changed_mae) }} 元，最近值基线 {{ formatPrice(forecast.validation.baseline_changed_mae) }} 元。
        </p>
      </section>
    </article>

    <nav class="page-nav" aria-label="预测相关入口">
      <a href="/research" class="nav-link">月度预测与模型对比</a>
      <a href="/" class="nav-link" name="返回行情总览">返回行情总览</a>
      <a :href="historyHref" class="nav-link nav-link--primary" name="查看历史价格">查看历史价格</a>
    </nav>
  </section>
</template>

<style scoped>
.prediction-page { display: grid; gap: var(--space-8); }
.research-links { display:flex; flex-wrap:wrap; gap:8px 18px; margin-top:16px; font-size:14px; }
.research-links a { color:var(--color-primary); font-weight:600; text-underline-offset:4px; }

/* Hero */
.page-hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-6);
  padding: clamp(var(--space-7), 5vw, var(--space-10));
  border: 1px solid var(--color-line);
  border-radius: var(--radius-2xl);
  background: var(--color-surface);
  color: var(--color-ink);
  position: relative;
  overflow: hidden;
}
.page-hero::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  width: 5px;
  height: 100%;
  background: var(--color-primary-600);
}
.page-hero::after {
  content: '';
  position: absolute;
  top: -40%;
  right: -10%;
  width: 420px;
  height: 420px;
  border: 1px solid var(--color-line);
  border-radius: 50%;
  pointer-events: none;
}
.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
  padding: 5px 10px;
  border: 1px solid var(--color-primary-100);
  border-radius: var(--radius-md);
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  letter-spacing: normal;
  background: var(--color-primary-50);
  color: var(--color-primary-dark);
}
.hero-left h1 {
  margin: 0 0 var(--space-4);
  font-family: var(--font-serif);
  font-size: clamp(2.2rem, 4vw, 3.35rem);
  font-weight: 500;
  letter-spacing: normal;
  line-height: 1.12;
}
.hero-left p {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-muted-strong);
}

/* State cards */
.state-card {
  display: grid;
  place-items: center;
  gap: var(--space-4);
  min-height: 200px;
  padding: var(--space-10) var(--space-6);
  border: 1.5px dashed var(--color-line-strong);
  border-radius: var(--radius-xl);
  background: var(--color-surface);
  text-align: center;
}
.state-icon { font-size: 2.5rem; }
.state-icon--error { color: var(--color-primary); }
.state-msg { margin: 0; font-size: var(--text-sm); color: var(--color-muted-strong); }
.loading-spinner {
  position: relative;
  width: 48px;
  height: 48px;
}
.ring {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  border: 2px solid transparent;
  animation: spin linear infinite;
}
.r1 { border-top-color: var(--color-primary); animation-duration: .9s; }
.r2 { inset: 10px; border-top-color: var(--color-gold); animation-duration: 1.3s; animation-direction: reverse; }
@keyframes spin { to { transform: rotate(360deg); } }
.btn-retry {
  padding: var(--space-2) var(--space-6);
  border: 1.5px solid var(--color-primary);
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--color-primary-dark);
  font-size: var(--text-sm);
  font-weight: var(--font-semibold);
  cursor: pointer;
  transition: background var(--duration-fast), color var(--duration-fast);
}
.btn-retry:hover { background: var(--color-primary); color: #fff; }

/* Preparing card */
.preparing-card {
  display: grid;
  grid-template-columns: 1fr minmax(240px, 0.6fr);
  gap: var(--space-8);
  align-items: center;
  padding: clamp(var(--space-6), 4vw, var(--space-8));
  border: 1px solid var(--color-line);
  border-radius: var(--radius-2xl);
  background: var(--color-surface);
  color: var(--color-ink);
  box-shadow: var(--shadow-sm);
  position: relative;
  overflow: hidden;
}
.preparing-left { display: flex; align-items: flex-start; gap: var(--space-5); }
.preparing-icon {
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--color-primary-100);
  background: var(--color-primary-50);
  color: var(--color-primary-700);
  font-family: var(--font-serif);
  font-size: var(--text-xl);
  font-weight: 600;
  flex-shrink: 0;
}
.preparing-eyebrow {
  margin: 0 0 var(--space-2);
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  letter-spacing: normal;
  color: var(--color-primary-700);
  text-transform: uppercase;
}
.preparing-labels h2 {
  margin: 0 0 var(--space-3);
  font-family: var(--font-serif);
  font-size: var(--text-2xl);
  font-weight: 500;
  line-height: 1.3;
  letter-spacing: normal;
}
.preparing-desc {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-muted-strong);
  line-height: 1.65;
}
.preparing-meta {
  display: grid;
  gap: 0;
  margin: 0;
  padding: var(--space-5) var(--space-6);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-xl);
  background: var(--color-canvas-deep);
}
.meta-item { display: flex; justify-content: space-between; gap: var(--space-4); padding: var(--space-3) 0; border-bottom: 1px solid var(--color-line); }
.meta-item:first-child { padding-top: 0; }
.meta-item:last-child { padding-bottom: 0; border-bottom: 0; }
dt { font-size: var(--text-sm); font-weight: var(--font-medium); color: var(--color-muted-strong); }
dd { margin: 0; font-size: var(--text-sm); font-weight: var(--font-medium); color: var(--color-ink); text-align: right; }

/* Ready card */
.ready-card {
  min-width: 0;
  padding: var(--space-7);
  border: 1px solid var(--color-line);
  border-radius: var(--radius-xl);
  background: var(--color-surface);
  box-shadow: var(--shadow-md);
}
.ready-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-6);
  padding-bottom: var(--space-5);
  border-bottom: 1px solid var(--color-line);
}
.ready-eyebrow {
  margin: 0 0 var(--space-2);
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  color: var(--color-primary);
  letter-spacing: normal;
  text-transform: uppercase;
}
.ready-header h2 {
  margin: 0 0 var(--space-1);
  font-family: var(--font-serif);
  font-size: var(--text-2xl);
  color: var(--color-ink);
}
.ready-desc {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--color-muted-strong);
}
.model-heading { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-4); align-items: baseline; margin-bottom: var(--space-5); }
.model-heading h3 { margin: 0; font-size: var(--text-lg); color: var(--color-ink); }
.model-heading span { font-size: var(--text-xs); color: var(--color-muted-strong); overflow-wrap: anywhere; }
.forecast-status { flex-shrink: 0; padding: var(--space-2) var(--space-3); border-radius: var(--radius-md); background: var(--color-primary-50); color: var(--color-primary-dark); font-size: var(--text-xs); }
.forecast-meta { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin: 0 0 var(--space-6); gap: var(--space-5); }
.forecast-meta > div { min-width: 0; }
.forecast-meta dt { margin-bottom: var(--space-2); font-size: var(--text-xs); }
.forecast-meta dd { text-align: left; overflow-wrap: anywhere; line-height: 1.6; }
.forecast-prices { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-4); margin-bottom: var(--space-4); }
.forecast-price { padding: var(--space-5); border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-canvas-deep); }
.forecast-price--model { background: var(--color-primary-50); border-color: var(--color-primary-100); }
.forecast-price > span { display: block; font-size: var(--text-sm); color: var(--color-muted-strong); }
.forecast-price strong { display: block; margin: var(--space-3) 0; font-size: clamp(1.7rem, 4vw, 2.5rem); font-weight: var(--font-semibold); font-variant-numeric: tabular-nums; color: var(--color-ink); overflow-wrap: anywhere; }
.forecast-price strong small { font-size: var(--text-sm); font-weight: var(--font-medium); }
.forecast-price p, .forecast-note, .validation-caption { font-size: var(--text-sm); line-height: 1.7; color: var(--color-muted-strong); }
.forecast-price p { margin: 0; }
.forecast-note { padding-left: var(--space-3); border-left: 2px solid var(--color-primary-100); }
.validation-card { margin-top: var(--space-7); padding: var(--space-5); background: var(--color-canvas-deep); border-radius: var(--radius-lg); }
.validation-card h3 { margin: 0; font-size: var(--text-base); }
.validation-values { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-4); margin: var(--space-5) 0; }
.validation-values dd { text-align: left; margin-top: var(--space-2); font-size: var(--text-lg); font-variant-numeric: tabular-nums; }
/* Nav */
.page-nav { display: flex; flex-wrap: wrap; gap: var(--space-3); }
.nav-link {
  padding: var(--space-3) var(--space-5);
  border: 1.5px solid var(--color-primary);
  border-radius: var(--radius-md);
  color: var(--color-primary-dark);
  font-size: var(--text-sm);
  font-weight: var(--font-semibold);
  text-decoration: none;
  transition: background var(--duration-fast), color var(--duration-fast);
}
.nav-link:hover { background: var(--color-primary-soft); }
.nav-link--primary { background: var(--color-primary); color: #fff; }
.nav-link--primary:hover { background: var(--color-primary-dark); border-color: var(--color-primary-dark); }

@media (max-width: 860px) {
  .forecast-meta { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .preparing-card { grid-template-columns: 1fr; }
  .preparing-left { flex-direction: column; }
}
@media (max-width: 640px) {
  .ready-card { padding: var(--space-4); }
  .forecast-prices { grid-template-columns: 1fr; }
  .forecast-meta { gap: var(--space-4); }
  .validation-card { padding: var(--space-4); }
  .validation-values { gap: var(--space-2); }
  .page-hero { flex-direction: column; align-items: stretch; }
  .ready-header { flex-direction: column; }
  .page-nav { flex-direction: column; }
  .nav-link { text-align: center; }
}
</style>
