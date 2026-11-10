<script setup lang="ts">
import { RouterLink } from 'vue-router'

import type { PredictionSeries } from '../api/types'

defineProps<{ prediction: PredictionSeries | null; herbId?: number | null }>()
</script>

<template>
  <section class="prediction-card" aria-labelledby="prediction-title">
    <div>
      <p class="eyebrow">趋势研判</p>
      <h2 id="prediction-title">价格预测</h2>
      <p class="description">基于历史行情分析未来价格变化趋势</p>
    </div>
    <RouterLink v-if="prediction?.enabled" class="prediction-action" :to="herbId ? `/prediction?herb=${herbId}` : '/prediction'">
      查看预测
    </RouterLink>
    <button
      v-else
      class="prediction-action"
      type="button"
      :name="prediction ? '模型准备中' : '预测暂不可用'"
      disabled
    >
      {{ prediction ? '模型准备中' : '暂不可用' }}
    </button>
  </section>
</template>

<style scoped>
.prediction-card {
  position: relative;
  display: flex;
  min-height: 176px;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-8);
  overflow: hidden;
  padding: clamp(var(--space-6), 4vw, var(--space-10));
  border-radius: var(--radius-card);
  background:
    radial-gradient(circle at 83% 20%, rgba(255, 255, 255, 0.2), transparent 32%),
    linear-gradient(120deg, var(--color-primary-dark), var(--color-primary));
  box-shadow: var(--shadow-card);
  color: #fff;
}

.prediction-card::after {
  position: absolute;
  right: -38px;
  bottom: -72px;
  width: 210px;
  height: 210px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 50%;
  content: '';
}

.eyebrow,
.description,
h2 {
  position: relative;
  z-index: 1;
  margin: 0;
}

.eyebrow {
  margin-bottom: var(--space-2);
  color: #f7e3d8;
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

h2 {
  font-family: var(--font-serif);
  font-size: clamp(1.75rem, 4vw, 2.4rem);
  font-weight: 500;
  letter-spacing: -.025em;
  line-height: 1.2;
}

.description {
  margin-top: var(--space-3);
  color: #fbece5;
}

.prediction-action {
  position: relative;
  z-index: 1;
  flex: 0 0 auto;
  min-width: 112px;
  padding: 0.72rem var(--space-5);
  border: 1px solid rgba(255, 255, 255, 0.7);
  border-radius: 999px;
  background: #fff;
  color: var(--color-primary-dark);
  font-weight: 700;
  text-align: center;
  text-decoration: none;
}

button.prediction-action:disabled {
  border-color: rgba(255, 255, 255, 0.35);
  background: rgba(255, 255, 255, 0.14);
  color: #fff;
  cursor: not-allowed;
}

@media (max-width: 560px) {
  .prediction-card {
    align-items: flex-start;
    flex-direction: column;
  }

  .prediction-action {
    width: 100%;
  }
}
</style>
