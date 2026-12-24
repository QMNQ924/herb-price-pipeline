<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { Herb } from '../api/types'

const props = withDefaults(defineProps<{
  title?: string
  catalog?: readonly Herb[]
  pick?: boolean
}>(), { title: '搜索药材' })
const emit = defineEmits<{ open: []; select: [id: number] }>()
const router = useRouter()
const dialog = ref<HTMLDialogElement | null>(null)
const loadedHerbs = ref<Herb[] | null>(null)
const query = ref('')
const loading = ref(false)
const error = ref<string | null>(null)
let controller: AbortController | null = null

const herbs = computed(() => props.catalog?.length ? props.catalog : loadedHerbs.value)
const results = computed(() => {
  const name = query.value.trim()
  return (herbs.value ?? []).filter(herb => herb.name.includes(name))
})

async function loadHerbs(): Promise<void> {
  if (loading.value || herbs.value !== null) return
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = null
  try {
    const response = await apiClient.get<Herb[]>('/herbs', { signal: request.signal })
    loadedHerbs.value = response.data
  } catch (failure: unknown) {
    if (!isRequestCanceled(failure)) error.value = normalizeApiFailure(failure).message
  } finally {
    controller = null
    loading.value = false
  }
}

function openSearch(): void {
  query.value = ''
  emit('open')
  dialog.value?.showModal()
  void loadHerbs()
}

function closeSearch(): void {
  dialog.value?.close()
}

function priceHref(herb: Herb): string {
  return `/prices?herb=${herb.id}&series=${herb.primary_series_id}`
}

function choose(herb: Herb): void {
  closeSearch()
  if (props.pick) emit('select', herb.id)
  else void router.push(priceHref(herb))
}

function openFirstResult(event: KeyboardEvent): void {
  if (event.isComposing || !results.value[0]) return
  event.preventDefault()
  choose(results.value[0])
}

onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <slot name="trigger" :open="openSearch">
    <button class="search-toggle" type="button" :aria-label="title" aria-haspopup="dialog" :title="title" @click="openSearch">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">
        <circle cx="10.5" cy="10.5" r="6.5" />
        <path d="m15.5 15.5 4.5 4.5" />
      </svg>
      <span>试试搜：党参 / 黄芪</span>
    </button>
  </slot>
  <Teleport to="body">
    <dialog ref="dialog" class="search-dialog" :aria-label="title" @click.self="closeSearch">
      <div class="search-content">
        <div class="search-heading">
          <h2>{{ title }}</h2>
          <button type="button" class="close-search" aria-label="关闭搜索" @click="closeSearch">×</button>
        </div>
        <input v-model="query" type="search" aria-label="药材名称" placeholder="试试搜：党参 / 黄芪" autofocus @keydown.enter="openFirstResult" />
        <p v-if="loading" role="status">正在加载药材</p>
        <div v-else-if="error" role="status">
          <p>{{ error }}</p>
          <button class="retry-search" type="button" @click="loadHerbs">重新加载</button>
        </div>
        <p v-else-if="!results.length" role="status">{{ query.trim() ? '未找到匹配的药材' : '暂无可查询的药材' }}</p>
        <ul v-else class="search-results" aria-label="药材搜索结果">
          <li v-for="herb in results" :key="herb.id">
            <button v-if="pick" type="button" @click="choose(herb)">{{ herb.name }}</button>
            <RouterLink v-else :to="priceHref(herb)" @click="closeSearch">
              {{ herb.name }} <span aria-hidden="true">›</span>
            </RouterLink>
          </li>
        </ul>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.search-toggle { display: grid; place-items: center; width: 36px; height: 36px; padding: 0; border: 0; background: transparent; color: var(--color-ink); cursor: pointer; }
.search-toggle span { display: none; }
@media (min-width: 1001px) {
  .search-toggle { display: flex; gap: 8px; width: 184px; padding: 0 12px; background: #f5f6f4; border-radius: 6px; }
  .search-toggle span { display: inline; color: var(--color-muted-strong); font-size: 13px; }
}
.search-toggle:hover { color: var(--color-primary); }
.search-toggle svg { width: 18px; height: 18px; }
.search-dialog { width: min(480px, calc(100% - 32px)); max-height: calc(100dvh - 32px); padding: 0; border: 1px solid var(--color-line); border-radius: var(--radius-xl); color: var(--color-ink); background: var(--color-surface); box-shadow: var(--shadow-lg); }
.search-dialog::backdrop { background: rgb(29 29 31 / 35%); }
.search-content { display: grid; gap: 12px; padding: 20px; }
.search-heading { display: flex; justify-content: space-between; align-items: center; }
.search-heading h2 { margin: 0; font-size: 19px; }
.close-search { width: 36px; height: 36px; border: 0; border-radius: 50%; background: var(--color-canvas-deep); font-size: 22px; line-height: 1; cursor: pointer; }
input { width: 100%; padding: 10px 12px; border: 1px solid var(--color-line-strong); border-radius: var(--radius-md); background: var(--color-surface); font-size: 16px; }
p { margin: 0; color: var(--color-muted-strong); }
.retry-search { margin-top: 8px; border: 0; padding: 0; color: var(--color-primary-dark); background: none; cursor: pointer; }
.search-results { max-height: min(280px, 40dvh); overflow-y: auto; margin: 0; padding: 3px; list-style: none; }
.search-results button { border: 0; font: inherit; background: transparent; width: 100%; cursor: pointer; }
.search-results button, .search-results a { display: flex; justify-content: space-between; padding: 9px 10px; border-radius: var(--radius-md); color: inherit; text-decoration: none; }
.search-results button:hover, .search-results button:focus-visible, .search-results a:hover, .search-results a:focus-visible { background: var(--color-primary-soft); color: var(--color-primary-dark); }
</style>
