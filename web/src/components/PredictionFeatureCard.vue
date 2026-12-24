<script setup lang="ts">
import { RouterLink } from 'vue-router'

import { formatPrice } from '../lib/format-price'
import type { PredictionSeries } from '../api/types'

defineProps<{ prediction: PredictionSeries | null; herbId?: number | null }>()
</script>

<template>
  <section class="prediction-card" aria-labelledby="prediction-title">
    <h2 id="prediction-title">价格预测</h2>
    <template v-if="prediction?.enabled">
      <span v-if="prediction.forecast?.is_stale">上期预测已过期</span>
      <span v-else-if="prediction.forecast && prediction.points[0]">
        周预测 {{ formatPrice(prediction.points[0].predicted_price) }} 元
        <span v-if="prediction.model_name === 'lstm_price_weather' && !prediction.forecast.weather_complete">（天气输入有缺失）</span>
      </span>
      <RouterLink class="prediction-action" :to="herbId ? `/prediction?herb=${herbId}` : '/prediction'">查看预测</RouterLink>
    </template>
    <button v-else disabled :name="prediction ? '模型准备中' : '预测暂不可用'">
      {{ prediction ? '模型准备中' : '暂不可用' }}
    </button>
  </section>
</template>

<style scoped>
.prediction-card { display: flex; align-items: center; gap: 16px; padding: 16px 0; border-block: 1px solid var(--color-line); }
h2 { margin: 0; font: 700 20px/1.4 var(--font-serif); }
.prediction-action { color: var(--color-primary); margin-left: auto; }
button { border: 0; background: transparent; color: inherit; padding: 0; }
@media (max-width: 500px) {
  .prediction-card { gap: 8px; font-size: 13px; flex-wrap: wrap; }
  h2 { font-size: 17px; }
}
</style>
