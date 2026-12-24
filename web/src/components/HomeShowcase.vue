<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { Herb, HerbOverviewItem } from '../api/types'
import { formatPrice } from '../lib/format-price'
import HerbSearch from './HerbSearch.vue'
import leaf from '../market-leaf.svg'

const props = defineProps<{ herbs: Herb[]; overview: HerbOverviewItem[]; activeId: number | null }>()
const emit = defineEmits<{ select: [id: number] }>()
const palette = ['#1f4d3a', '#344858', '#805632', '#813b33', '#4d4134']
const index = computed(() => props.herbs.findIndex(h => h.id === props.activeId))
const cards = computed(() => {
  const count = props.herbs.length
  if (index.value < 0) return []
  return (count === 1 ? [0] : [-1, 0, 1]).map(offset => {
    const position = (index.value + offset + count) % count
    const herb = props.herbs[position]
    const quote = props.overview.find(q => q.herb_id === herb.id)
    const context = quote?.series_context
    return {
      key: count === 2 ? offset : herb.id,
      herb, quote, offset, color: palette[position % palette.length],
      details: context ? [context.market_name, context.origin_name, context.specification_name].join(' · ') : '',
      path: '/prices?herb=' + herb.id + '&series=' + (quote?.series_id ?? herb.primary_series_id),
    }
  })
})
const current = computed(() => cards.value.find(c => !c.offset))
const rail = ref<HTMLElement>()
watch([rail, () => props.activeId], () => {
  const list = rail.value
  const item = list?.querySelector<HTMLElement>('[aria-pressed="true"]')
  if (!list || !item) return
  const left = item.offsetLeft - (list.clientWidth - item.offsetWidth) / 2
  list.scrollTo?.({ left, behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
}, { flush: 'post' })

function step(direction: number) {
  const target = cards.value.find(card => card.offset === direction)
  if (target) emit('select', target.herb.id)
}

async function stepWithKeyboard(event: KeyboardEvent, direction: number) {
  const stage = event.currentTarget as HTMLElement
  step(direction)
  await nextTick()
  stage.querySelector<HTMLElement>('.current .pass-hit')?.focus({ preventScroll: true })
}

const drag = ref(0)
let start: { id: number; x: number; y: number } | undefined
let swiped = false

function begin(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0) return
  swiped = false
  start = { id: event.pointerId, x: event.clientX, y: event.clientY }
}

function move(event: PointerEvent) {
  if (!start || event.pointerId !== start.id || cards.value.length < 2) return
  const dx = event.clientX - start.x
  if (!swiped && (Math.abs(dx) < 6 || Math.abs(dx) < Math.abs(event.clientY - start.y))) return
  if (!event.buttons) { start = undefined; drag.value = 0; return }
  if (!swiped) (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  swiped = true
  drag.value = Math.max(-180, Math.min(dx, 180))
}

function finish(event: PointerEvent) {
  if (!start || event.pointerId !== start.id) return
  if (event.type === 'pointerup' && Math.abs(drag.value) >= 38) step(drag.value < 0 ? 1 : -1)
  start = undefined
  drag.value = 0
}

function preventDragClick(event: MouseEvent) {
  if (swiped && event.detail) {
    event.preventDefault()
    event.stopPropagation()
  }
}
</script>

<template>
  <section class="home-showcase" aria-labelledby="home-title">
    <h1 id="home-title">中药材行情，一站看清。</h1>
    <p>安国、亳州、荷花池、玉林四市报价，滑动卡片看看。</p>
    <div class="showcase-actions">
      <RouterLink class="primary-action" :to="current?.path ?? '/prices'">查看行情</RouterLink>
      <RouterLink class="secondary-action" :to="{ path: '/prediction', query: { herb: activeId ?? undefined } }">
        价格预测 <span aria-hidden="true">→</span>
      </RouterLink>
    </div>
    <div class="card-stage" role="group" aria-label="药材报价" aria-roledescription="轮播"
      :class="{ dragging: drag !== 0 }" :style="{ '--shift': drag + 'px' }"
      @pointerdown="begin" @pointermove="move" @pointerup="finish" @pointercancel="finish"
      @lostpointercapture.self="finish" @dragstart.prevent @click.capture="preventDragClick"
      @keydown.left.prevent="stepWithKeyboard($event, -1)" @keydown.right.prevent="stepWithKeyboard($event, 1)">
      <article v-for="card in cards" :key="card.key"
        class="herb-pass" :class="['previous','current','next'][card.offset + 1]"
        :style="{ backgroundColor: card.color }">
        <svg class="contours" viewBox="0 0 620 260" preserveAspectRatio="none" fill="none" aria-hidden="true">
          <path v-for="n in 26" :key="n" :transform="'translate(' + (n*6) + ',' + (n*2) + ')'"
            d="M35 300 C270 260 173 143 346 125 S454 8 633 -39" stroke="currentColor" stroke-width=".9"/>
        </svg>
        <span class="pass-brand"><img :src="leaf" alt="" />本草行情</span>
        <strong class="pass-name">{{ card.herb.name }}</strong>
        <span class="pass-context">{{ card.details }}</span>
        <div class="pass-bottom">
          <span v-if="!card.offset" class="pass-date">{{ card.quote?.latest_date }}</span>
          <span v-if="card.quote?.latest_price != null" class="pass-price">
            {{ formatPrice(card.quote.latest_price) }} <small>{{ card.quote.display_unit }}</small>
          </span>
          <span v-else-if="card.quote">暂无报价</span>
        </div>
        <button v-if="card.offset" type="button" class="pass-hit" :aria-label="'切换到' + card.herb.name"
          @click="emit('select', card.herb.id)"></button>
        <RouterLink v-else class="pass-hit" :to="card.path" :aria-label="card.herb.name + '，查看行情'" />
      </article>
    </div>
    <nav v-if="herbs.length" class="herb-dock" aria-label="药材快捷入口">
      <div ref="rail" class="dock-shortcuts">
        <button v-for="herb in herbs" :key="herb.id" type="button" class="dock-item"
          :aria-pressed="herb.id === activeId" @click="emit('select', herb.id)">{{ herb.name }}</button>
      </div>
      <HerbSearch :catalog="herbs" title="全部药材" pick @select="emit('select', $event)">
        <template #trigger="{ open }">
          <button type="button" class="dock-all" aria-haspopup="dialog" @click="open">
            <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
              <path d="M1 1h5v5H1zM10 1h5v5h-5zM1 10h5v5H1zM10 10h5v5h-5z" />
            </svg>全部药材
          </button>
        </template>
      </HerbSearch>
    </nav>
  </section>
</template>

<style scoped>
.home-showcase { padding-top: clamp(32px, 5vh, 56px); text-align: center; }
h1 { font-size: clamp(30px, 3.5vw, 48px); line-height: 1.3; margin: 0; }
p { margin: 12px 0 0; font-size: 16px; }
.showcase-actions { display: flex; align-items: center; justify-content: center; gap: 28px; margin: 22px 0 32px; }
.showcase-actions a { text-decoration: none; font-size: 15px; font-weight: 600; }
.primary-action { border-radius: 6px; color: white; background: var(--color-primary); padding: 9px 24px; }
.primary-action:hover { background: var(--color-primary-dark); }
.secondary-action { color: var(--color-primary); }
.secondary-action:hover { text-decoration: underline; }
.card-stage {
  --gap: 20px;
  position: relative;
  max-width: var(--content-max);
  width: calc(100% - 48px);
  height: clamp(232px, 30vh, 288px);
  margin: auto;
  overflow: clip;
  touch-action: pan-y pinch-zoom;
  user-select: none;
}
.herb-pass {
  position: absolute;
  top: 0;
  left: 50%;
  width: min(61%, 680px);
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  overflow: hidden;
  padding: 24px 34px;
  border-radius: 8px;
  color: #fff;
  text-align: left;
  transform: translateX(calc(-50% + var(--shift)));
  animation: reveal .32s ease-out;
  transition: transform .4s var(--ease-out), opacity .3s;
}
.pass-hit { position: absolute; inset: 0; width: 100%; height: 100%; padding: 0; background: transparent; border: 0; cursor: pointer; }
.pass-hit:focus-visible { outline-offset: -5px; outline-color: white; }
.previous { transform: translateX(calc(-150% - var(--gap) + var(--shift))) scaleY(.88); }
.next { transform: translateX(calc(50% + var(--gap) + var(--shift))) scaleY(.88); }
.previous, .next { opacity: .86; }
.previous .pass-brand, .previous .pass-name { align-self: flex-end; }
.next .pass-price { margin-left: 0; }
.herb-pass:not(.current) .pass-context { visibility: hidden; }
.herb-pass:not(.current) .pass-name { font-size: clamp(23px, 2.5vw, 32px); }
.herb-pass:not(.current) .pass-price { font-size: 26px; }
.previous:hover, .next:hover { opacity: 1; }
.dragging .herb-pass { transition: none; }
.contours { position: absolute; inset: 0; width: 100%; height: 100%; opacity: .14; pointer-events: none; }
.pass-brand { display: flex; align-items: center; gap: 7px; font-size: 15px; font-weight: 600; }
.pass-brand img { width: 23px; height: 23px; filter: brightness(0) invert(1); }
.pass-name { margin-top: auto; font-size: clamp(32px, 3.3vw, 48px); line-height: 1.35; }
.pass-context { font-size: 16px; margin: 4px 0 auto; min-height: 1.6em; }
.pass-bottom { display: flex; justify-content: space-between; align-items: baseline; width: 100%; font-variant-numeric: tabular-nums; }
.pass-date { font-size: 14px; }
.pass-price { margin-left: auto; font-size: 38px; font-weight: 600; line-height: 1.2; }
.pass-price small { font-size: 16px; font-weight: 400; }
.herb-dock { display: flex; max-width: 960px; width: calc(100% - 48px); margin: 24px auto 0; }
.dock-shortcuts { display: flex; position: relative; gap: 6px; overflow-x: auto; scrollbar-width: thin; scrollbar-color: transparent transparent; }
.dock-shortcuts:hover { scrollbar-color: var(--color-line-strong) transparent; }
.herb-dock button { border: none; background: transparent; font: inherit; font-size: 15px; cursor: pointer; flex: none; padding: 8px 16px; white-space: nowrap; }
.dock-item { border-radius: 6px; }
.dock-item:hover { background: var(--color-primary-soft); }
.dock-item[aria-pressed="true"] { background: var(--color-primary); color: white; }
.herb-dock .dock-all { display: flex; align-items: center; gap: 8px; color: var(--color-primary); border-left: 1px solid var(--color-line-strong); font-weight: 600; padding-right: 0; margin-left: 12px; }
@keyframes reveal { from { opacity: 0; } }
@media (max-width: 960px) {
  .herb-pass:not(.current) > :not(.contours, .pass-hit) { visibility: hidden; }
}
@media (max-width: 767px) {
  .home-showcase { padding-top: 36px; }
  h1 { font-size: clamp(23px, 7vw, 31px); }
  p { margin: 10px auto 0; width: calc(100% - 32px); font-size: 13px; text-wrap: balance; }
  .showcase-actions { margin: 20px 0 28px; }
  .card-stage { --gap: 10px; width: 100%; height: 220px; }
  .herb-pass { width: 80%; padding: 20px; }
  .pass-context { font-size: 14px; }
  .pass-price { font-size: 29px; }
  .pass-date { font-size: 12px; }
  .herb-dock { width: calc(100% - 32px); margin-top: 16px; }
  .dock-shortcuts { mask-image: linear-gradient(to left, transparent, black 18px); padding-right: 12px; }
  .herb-dock button { padding: 8px 12px; font-size: 14px; }
  .herb-dock .dock-all { gap: 6px; margin-left: 6px; }
}
</style>
