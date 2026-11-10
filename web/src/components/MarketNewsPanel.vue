<script setup lang="ts">
defineProps<{
  items: Array<{
    title: string
    url: string
    source: string
    publishedAt: string
    summary: string
  }>
}>()
</script>

<template>
  <article class="market-news-panel" aria-labelledby="market-news-title">
    <header class="news-header">
      <div>
        <p class="news-eyebrow">资讯精选</p>
        <h2 id="market-news-title">药材市场资讯</h2>
      </div>
      <span class="news-mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
          <rect x="4" y="4" width="16" height="16" rx="3" />
          <path d="M8 8h8M8 12h8M8 16h5" />
        </svg>
      </span>
    </header>
    <p class="news-description">关注市场动态，了解价格背后的变化。</p>
    <ul v-if="items.length" class="news-list">
      <li v-for="item in items" :key="item.url" class="news-item">
        <a :href="item.url" target="_blank" rel="noopener noreferrer" class="news-link">
          <div class="news-meta">
            <span class="news-source">{{ item.source }}</span>
            <time :datetime="item.publishedAt">{{ item.publishedAt }}</time>
          </div>
          <div class="news-title-row">
            <h3>{{ item.title }}</h3>
            <span class="news-arrow" aria-hidden="true">↗</span>
          </div>
          <p class="news-summary">{{ item.summary }}</p>
          <span class="news-read">阅读原文<span class="sr-only">，在新窗口打开</span></span>
        </a>
      </li>
    </ul>
    <p v-else class="news-empty">暂无已收录资讯</p>
    <p class="news-footnote">公开来源精选，发布日期见原文。</p>
  </article>
</template>

<style scoped>
.market-news-panel { min-width: 0; padding: var(--space-6); border: 1px solid var(--color-line); border-radius: var(--radius-xl); background: var(--color-surface); box-shadow: var(--shadow-card); }
.news-header { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); }
.news-eyebrow { margin: 0 0 var(--space-2); color: var(--color-primary-700); font-size: var(--text-xs); font-weight: var(--font-semibold); letter-spacing: .12em; }
.news-header h2 { margin: 0; color: var(--color-ink); font-family: var(--font-serif); font-size: var(--text-xl); font-weight: 500; letter-spacing: -.01em; }
.news-mark { display: grid; place-items: center; width: 36px; height: 36px; border-radius: var(--radius-md); color: var(--color-primary-dark); background: var(--color-primary-soft); }
.news-mark svg { width: 22px; height: 22px; }
.news-description { margin: 12px 0 6px; color: var(--color-muted); font-size: var(--text-xs); line-height: 1.6; }
.news-list { margin: 0; padding: 0; list-style: none; }
.news-item + .news-item { border-top: 1px solid var(--color-line); }
.news-link { display: block; padding: 16px 0; color: inherit; text-decoration: none; }
.news-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; font-size: var(--text-xs); color: var(--color-muted); }
.news-source { color: var(--color-primary-dark); font-weight: var(--font-semibold); }
.news-meta time { font-variant-numeric: tabular-nums; }
.news-title-row { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-4); margin-top: 8px; }
.news-title-row h3 { margin: 0; color: var(--color-ink); font-size: var(--text-sm); font-weight: var(--font-semibold); line-height: 1.65; overflow-wrap: anywhere; transition: color var(--duration-fast); }
.news-arrow { color: var(--color-muted); font-size: 17px; }
.news-link:hover h3, .news-link:hover .news-arrow { color: var(--color-primary-dark); }
.news-summary { margin: 7px 0 0; color: var(--color-muted-strong); font-size: var(--text-xs); line-height: 1.8; overflow-wrap: anywhere; }
.news-read { display: inline-block; margin-top: 9px; color: var(--color-primary-dark); font-size: var(--text-xs); }
.news-footnote { margin: 2px 0 0; padding-top: 12px; border-top: 1px solid var(--color-line); color: var(--color-muted); font-size: 11px; line-height: 1.6; }
.news-empty { padding: var(--space-6) 0; color: var(--color-muted); font-size: var(--text-sm); text-align: center; }
@media (max-width: 620px) { .market-news-panel { padding: var(--space-5); } }
</style>
