<script setup lang="ts">
import { computed } from 'vue'
import type { Herb, HerbOverviewItem, PredictionStatus } from '../api/types'
import { formatPrice } from '../lib/format-price'
import HerbMotif from './HerbMotif.vue'
import HerbSearch from './HerbSearch.vue'

const props = defineProps<{
  herbs: Herb[]
  overview: HerbOverviewItem[]
  predictionStatus: PredictionStatus['status'] | null
  predictionHerbId: number | null
}>()

const featureCards = [
  { name: '历史价格', caption: '回看每一次价格变化', path: '/prices', code: '' },
  { name: '市场对比', caption: '发现不同市场的价差', path: '/comparison', code: '' },
  { name: '本草行情', caption: '从一味本草，读懂行情', path: '/prices', code: '' },
  { name: '价格预测', caption: '了解价格预测功能', path: '/prediction', code: '' },
  { name: '数据明细', caption: '查询与导出历史记录', path: '/data', code: '' },
]

const cards = computed(() => {
  if (!props.herbs.length) return featureCards.map(card => ({ ...card, context: null, price: null }))
  return props.herbs.slice(0, 5).map(herb => {
    const quote = props.overview.find(item => item.herb_id === herb.id)
    const context = quote?.series_context
    return {
      name: herb.name,
      code: herb.code,
      caption: quote?.latest_date ? `${quote.latest_date} 报价` : '查看历史价格与走势',
      path: `/prices?herb=${herb.id}&series=${quote?.series_id ?? herb.primary_series_id}`,
      context: context ? [context.market_name, context.origin_name, context.specification_name].join(' · ') : null,
      price: quote?.latest_price == null ? null : formatPrice(quote.latest_price),
    }
  })
})

const shortcuts = computed(() => props.herbs.slice(0, 8).map(herb => ({
  name: herb.name,
  code: herb.code,
  path: `/prices?herb=${herb.id}&series=${herb.primary_series_id}`,
})))

const latestQuoteDate = computed(() => props.overview
  .map(item => item.latest_date)
  .filter((date): date is string => date !== null)
  .sort()
  .at(-1))
</script>

<template>
  <section class="home-showcase" aria-labelledby="home-title">
    <div class="ambient-glow" aria-hidden="true"></div>
    <div class="showcase-copy">
      <p class="showcase-eyebrow">本草行情 · 中药材数据平台</p>
      <h1 id="home-title">中药材行情，<br />一站看清。</h1>
      <p class="showcase-description">
        从历史价格，到市场趋势。<br />
        关注每一味本草，让数据为你提供参考。
      </p>
      <div class="showcase-actions">
        <RouterLink class="primary-action" to="/prices">立即查看行情</RouterLink>
        <RouterLink class="secondary-action" :to="{ path: '/prediction', query: { herb: predictionHerbId ?? undefined } }">
          <span>{{ predictionStatus === 'ready' ? '查看价格预测' : '了解价格预测' }}</span>
          <span v-if="predictionStatus === 'preparing'" class="prediction-status">准备中</span>
          <span class="action-chevron" aria-hidden="true">›</span>
        </RouterLink>
      </div>
    </div>

    <div class="card-stage" aria-label="精选药材行情">
      <RouterLink
        v-for="(card, index) in cards"
        :key="card.name"
        :to="card.path"
        class="herb-pass"
        :class="'pass-' + index"
        :style="{ '--position': index - (cards.length - 1) / 2 }"
        :aria-label="card.name + '，查看行情'"
      >
        <div class="pass-rings" aria-hidden="true"></div>
        <div class="pass-brand">
          <HerbMotif :code="card.code" />
          <span>本草行情</span>
        </div>
        <div class="pass-name">{{ card.name }}</div>
        <div v-if="card.context" class="pass-context" :title="card.context">{{ card.context }}</div>
        <div class="pass-bottom">
          <span class="pass-caption">{{ card.caption }}</span>
          <strong v-if="card.price !== null" class="pass-price">¥{{ card.price }}</strong>
          <span v-else class="pass-arrow" aria-hidden="true">↗</span>
        </div>
      </RouterLink>
    </div>

    <nav class="herb-dock" aria-label="药材快捷入口">
      <div class="dock-shortcuts">
        <RouterLink
          v-for="(item, index) in shortcuts.length ? shortcuts : featureCards"
          :key="item.code || item.name"
          :to="item.path"
          class="dock-item"
        >
          <span class="dock-icon" :class="'dock-color-' + index % 6" aria-hidden="true">
            <HerbMotif v-if="item.code" :code="item.code" />
            <span v-else>{{ item.name.slice(0, 1) }}</span>
          </span>
          <span class="dock-label">{{ item.name }}</span>
        </RouterLink>
      </div>
      <div class="dock-catalog">
        <HerbSearch :catalog="herbs" title="全部药材">
          <template #trigger="{ open }">
            <button type="button" class="dock-item dock-all" aria-haspopup="dialog" @click="open">
              <span class="dock-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7">
                  <rect x="3" y="3" width="6" height="6" rx="1.5" /><rect x="15" y="3" width="6" height="6" rx="1.5" />
                  <rect x="3" y="15" width="6" height="6" rx="1.5" /><rect x="15" y="15" width="6" height="6" rx="1.5" />
                </svg>
              </span>
              <span class="dock-label">全部药材</span>
            </button>
          </template>
        </HerbSearch>
      </div>
    </nav>

    <div class="showcase-footnote">
      <span v-if="herbs.length">{{ herbs.length }} 味药材</span>
      <span>公开市场数据</span>
      <span v-if="latestQuoteDate">最新报价日期 {{ latestQuoteDate }}</span>
      <a href="#market-details">查看行情总览 <span aria-hidden="true">›</span></a>
    </div>
  </section>
</template>

<style scoped>
.home-showcase {
  position: relative;
  isolation: isolate;
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 0;
  min-height: calc(100svh - var(--header-h));
  overflow: clip;
  padding: 36px 24px 34px;
  background: linear-gradient(#fff 70%, #fafafc);
}
.ambient-glow {
  position: absolute;
  z-index: -1;
  top: 200px;
  left: 50%;
  width: min(1040px, 100%);
  height: 660px;
  transform: translateX(-50%);
  background:
    radial-gradient(ellipse at 63% 32%, #e9e0ff 0, transparent 42%),
    radial-gradient(ellipse at 35% 45%, #dfedff 0, transparent 44%),
    radial-gradient(ellipse at 59% 78%, #f5e1d4 0, transparent 36%),
    radial-gradient(ellipse at 35% 78%, #e5ebd9 0, transparent 32%);
  filter: blur(40px);
  opacity: .8;
  pointer-events: none;
}
.showcase-copy { position: relative; z-index: 2; text-align: center; }
.showcase-eyebrow {
  display: inline-block;
  margin: 0 0 17px;
  background: linear-gradient(95deg, #1681f8 8%, #8f5bea 45%, #ec598d 72%, #ef872c);
  background-clip: text;
  -webkit-text-fill-color: transparent;
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -.5px;
}
h1 {
  margin: 0;
  color: #1d1d1f;
  font-size: clamp(52px, 5.2vw, 80px);
  font-weight: 800;
  line-height: 1.12;
  letter-spacing: -4px;
}
.showcase-description { margin: 22px 0 0; color: #73737b; font-size: 21px; line-height: 1.55; letter-spacing: -.3px; }
.showcase-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 12px 30px; margin-top: 28px; }
.showcase-actions a { font-size: 17px; text-decoration: none; }
.primary-action { padding: 12px 28px; border-radius: 999px; background: #0071e3; color: #fff; transition: background .2s, box-shadow .2s; }
.primary-action:hover { background: #0077ed; box-shadow: 0 5px 18px #0071e328; }
.secondary-action { display: inline-flex; align-items: center; gap: 7px; color: #006bd6; }
.secondary-action:hover > :first-child { text-decoration: underline; }
.action-chevron { font-size: 23px; line-height: 1; }
.prediction-status {
  padding: 2px 7px;
  border-radius: 999px;
  background: #fbefdc;
  color: #794711;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.card-stage { position: relative; width: min(1280px, 100%); height: 285px; margin-top: 44px; }
.herb-pass {
  position: absolute;
  top: 0;
  left: calc(50% - 125px);
  display: flex;
  flex-direction: column;
  width: 250px;
  height: 174px;
  padding: 16px;
  overflow: hidden;
  border: 1px solid #ffffff35;
  border-radius: 16px;
  color: #fff;
  text-decoration: none;
  box-shadow: 0 24px 30px -12px #1a242a45, inset 0 1px 0 #ffffff18;
  transform: translate(calc(var(--position) * 254px), var(--lift)) rotate(var(--angle));
  transition: transform .3s ease, box-shadow .3s ease;
}
.herb-pass:hover, .herb-pass:focus-visible { z-index: 3; transform: translate(calc(var(--position) * 254px), calc(var(--lift) - 12px)) rotate(0deg); box-shadow: 0 30px 40px -12px #1a242a55; }
.pass-0 { --lift: 76px; --angle: -12deg; background: linear-gradient(120deg, #1c1d20, #54565d); }
.pass-1 { --lift: 24px; --angle: -6deg; background: linear-gradient(120deg, #21358f, #5055b3 62%, #6849a3); }
.pass-2 { --lift: 0px; --angle: 1deg; background: linear-gradient(120deg, #082e29, #0e6755); }
.pass-3 { --lift: 24px; --angle: 6deg; background: linear-gradient(120deg, #75341f, #a2452b 62%, #af5434); }
.pass-4 { --lift: 76px; --angle: 12deg; background: linear-gradient(120deg, #f3f3ef, #d9dad3); border-color: #deded8; color: #242529; }
.pass-rings { position: absolute; inset: 0; background: repeating-radial-gradient(circle at 112% 125%, transparent 0 17px, #ffffff10 18px, transparent 19px); pointer-events: none; }
.pass-4 .pass-rings { background: repeating-radial-gradient(circle at 112% 125%, transparent 0 17px, #00000008 18px, transparent 19px); }
.pass-brand { display: flex; align-items: center; gap: 7px; font-size: 12px; font-weight: 600; }
.pass-brand svg { flex-shrink: 0; width: 25px; height: 25px; }
.pass-name { margin-top: 8px; font-size: 24px; line-height: 1.25; font-weight: 700; letter-spacing: -.5px; }
.pass-context { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; margin-top: 3px; overflow: hidden; font-size: 13px; line-height: 1.35; }
.pass-bottom { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-top: auto; }
.pass-caption { font-size: 12px; line-height: 1.4; }
.pass-price { font-size: 16px; font-variant-numeric: tabular-nums; line-height: 1.4; white-space: nowrap; }
.pass-arrow { font-size: 22px; line-height: 1; }
.herb-dock {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  width: max-content;
  min-width: 0;
  max-width: 100%;
  margin-top: 5px;
  padding: 7px 12px;
  border: 1px solid #e5e5e9;
  border-radius: 25px;
  background: #ffffffb8;
  box-shadow: 0 18px 35px -18px #2d344c55, inset 0 1px 0 #fff;
  backdrop-filter: blur(16px);
}
.dock-shortcuts { display: flex; gap: 10px; min-width: 0; padding: 5px; overflow-x: auto; scrollbar-width: thin; }
.dock-catalog { flex: 0 0 auto; padding: 5px 0 5px 10px; border-left: 1px solid var(--color-line); }
.dock-item { display: flex; flex: 0 0 auto; align-items: center; flex-direction: column; gap: 5px; width: 56px; color: var(--color-ink-2); text-decoration: none; }
.dock-icon { display: grid; place-items: center; width: 48px; height: 48px; border: 1px solid #00000008; border-radius: 13px; background: #fff; box-shadow: 0 3px 5px #17243814; color: #3a6b56; font-size: 25px; font-weight: 600; transition: transform .2s; }
.dock-item:hover .dock-icon { transform: translateY(-3px); }
.dock-color-0 { background: linear-gradient(145deg, #d7e8c6, #f6f8eb); color: #486c35; }
.dock-color-1 { background: linear-gradient(145deg, #a66142, #d6956b); color: #fff; }
.dock-color-2 { background: linear-gradient(145deg, #dfebff, #f4f1ff); color: #4359a3; }
.dock-color-3 { background: linear-gradient(145deg, #143e35, #3e7d68); color: #fff; }
.dock-color-4 { background: linear-gradient(145deg, #f7e6bd, #fff7e6); color: #7a5516; }
.dock-color-5 { background: linear-gradient(145deg, #8f4c59, #c18494); color: #fff; }
.dock-label { font-size: 12px; font-weight: 600; white-space: nowrap; }
.dock-all { width: 66px; padding: 0; border: 0; background: transparent; cursor: pointer; }
.dock-all .dock-icon { background: var(--color-primary-soft); color: var(--color-primary-dark); }
.dock-icon svg { width: 29px; height: 29px; }
.dock-all .dock-icon svg { width: 23px; height: 23px; }
.showcase-footnote { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px 24px; margin-top: 21px; color: #777780; font-size: 12px; }
.showcase-footnote a { color: #006bd6; text-decoration: none; }
.showcase-footnote a:hover { text-decoration: underline; }
@media (min-width: 1600px) {
  .home-showcase { padding-top: 38px; }
  .card-stage { margin-top: 46px; height: 290px; }
}
@media (max-width: 1320px) and (min-width: 761px) {
  .herb-pass { width: 18.5%; left: 40.75%; height: 172px; padding: 12px; transform: translate(calc(var(--position) * 104%), var(--lift)) rotate(var(--angle)); }
  .herb-pass:hover, .herb-pass:focus-visible { transform: translate(calc(var(--position) * 104%), calc(var(--lift) - 10px)) rotate(0deg); }
  .pass-name { font-size: 22px; }
  .pass-context { font-size: 12px; }
  .pass-bottom { flex-wrap: wrap; gap: 3px; }
}
@media (max-width: 760px) {
  .home-showcase { min-height: auto; padding: 35px 20px 30px; }
  .showcase-eyebrow { font-size: 16px; margin-bottom: 18px; }
  h1 { font-size: clamp(44px, 8.5vw, 62px); letter-spacing: -2px; }
  .showcase-description { font-size: 15px; margin-top: 20px; }
  .showcase-actions { column-gap: 17px; margin-top: 25px; }
  .showcase-actions a { font-size: 14px; }
  .primary-action { padding: 11px 17px; }
  .card-stage { display: flex; align-items: center; gap: 16px; width: calc(100% + 40px); height: 220px; margin: 22px -20px 0; padding: 15px 24px 30px; overflow-x: auto; scroll-snap-type: x mandatory; scrollbar-width: none; }
  .card-stage::-webkit-scrollbar { display: none; }
  .herb-pass { position: relative; left: auto; top: auto; flex: 0 0 230px; height: 166px; transform: rotate(-3deg); scroll-snap-align: center; }
  .herb-pass:nth-child(even) { transform: rotate(3deg); }
  .herb-pass:hover, .herb-pass:focus-visible { transform: translateY(-5px); }
  .herb-dock { gap: 6px; padding: 5px 8px; border-radius: 20px; margin-top: 0; }
  .dock-shortcuts { gap: 6px; }
  .dock-catalog { padding-left: 6px; }
  .dock-icon { width: 43px; height: 43px; font-size: 22px; }
  .dock-item { width: 48px; }
  .dock-all { width: 62px; }
  .showcase-footnote { gap: 8px 16px; font-size: 11px; margin-top: 20px; }
  .ambient-glow { top: 180px; height: 430px; }
}
</style>
