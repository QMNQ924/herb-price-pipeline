<script setup lang="ts">
import type { marketNews } from '../data/market-news'

defineProps<{ items: typeof marketNews }>()
</script>

<template>
  <article class="market-news-panel" aria-labelledby="market-news-title">
    <h2 id="market-news-title">药材市场资讯</h2>
    <ul v-if="items.length">
      <li v-for="item in items" :key="item.url">
        <a :href="item.url" target="_blank" rel="noopener noreferrer">{{ item.title }}</a>
        <div>{{ item.source }} <time :datetime="item.publishedAt">{{ item.publishedAt.slice(5) }}</time></div>
      </li>
    </ul>
    <p v-else>暂无已收录资讯</p>
  </article>
</template>

<style scoped>
h2 { margin: 0; font: 700 24px/1.4 var(--font-serif); }
ul { margin: 0; padding: 0; list-style: none; }
li { padding: 16px 0; border-bottom: 1px solid var(--color-line); }
a { color: inherit; text-decoration: none; }
a:hover { text-decoration: underline; color: var(--color-primary); }
li div { display: flex; justify-content: space-between; margin-top: 4px; font-size: 13px; color: var(--color-muted-strong); }
@media (max-width: 767px) { h2 { font-size: 21px; } }
</style>
