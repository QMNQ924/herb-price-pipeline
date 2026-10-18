<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch, type ComponentPublicInstance } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const isMenuOpen = ref(false)
const menuButton = ref<HTMLButtonElement | null>(null)
const firstMobileLink = ref<HTMLAnchorElement | null>(null)
const mobileNavigation = ref<HTMLElement | null>(null)

interface BackgroundState {
  bodyOverflow: string
  main: HTMLElement | null
  mainHadInert: boolean
}

let backgroundState: BackgroundState | null = null
let mobileMediaQuery: MediaQueryList | null = null

interface NavigationItem {
  label: string
  path: string
  featured?: boolean
}

const navigation: readonly NavigationItem[] = [
  { label: '行情总览', path: '/' },
  { label: '历史价格', path: '/prices' },
  { label: '市场对比', path: '/comparison' },
  { label: '价格预测', path: '/prediction', featured: true },
  { label: '数据明细', path: '/data' },
]

function setFirstMobileLink(value: Element | ComponentPublicInstance | null) {
  const element = value instanceof Element ? value : value?.$el
  firstMobileLink.value = element instanceof HTMLAnchorElement ? element : null
}

function lockBackground() {
  if (backgroundState) {
    return
  }

  const main = document.querySelector<HTMLElement>('.app-main')
  backgroundState = {
    bodyOverflow: document.body.style.overflow,
    main,
    mainHadInert: main?.hasAttribute('inert') ?? false,
  }
  document.body.style.overflow = 'hidden'
  main?.setAttribute('inert', '')
}

function restoreBackground() {
  if (!backgroundState) {
    return
  }

  document.body.style.overflow = backgroundState.bodyOverflow
  if (backgroundState.main) {
    if (backgroundState.mainHadInert) {
      backgroundState.main.setAttribute('inert', '')
    } else {
      backgroundState.main.removeAttribute('inert')
    }
  }
  backgroundState = null
}

async function openMenu() {
  if (isMenuOpen.value) {
    return
  }

  lockBackground()
  isMenuOpen.value = true
  await nextTick()
  if (isMenuOpen.value) {
    firstMobileLink.value?.focus()
  }
}

async function closeMenu(restoreFocus = true) {
  if (!isMenuOpen.value) {
    return
  }

  isMenuOpen.value = false
  restoreBackground()
  await nextTick()
  if (restoreFocus) {
    menuButton.value?.focus()
  }
}

function toggleMenu() {
  if (isMenuOpen.value) {
    void closeMenu()
  } else {
    void openMenu()
  }
}

function focusableMenuElements(): HTMLElement[] {
  const links = Array.from(
    mobileNavigation.value?.querySelectorAll<HTMLAnchorElement>('a[href]') ?? [],
  )
  return menuButton.value ? [menuButton.value, ...links] : links
}

function onKeydown(event: KeyboardEvent) {
  if (!isMenuOpen.value) {
    return
  }

  if (event.key === 'Escape') {
    event.preventDefault()
    void closeMenu()
    return
  }

  if (event.key !== 'Tab') {
    return
  }

  const focusable = focusableMenuElements()
  const first = focusable[0]
  const last = focusable.at(-1)
  const active = document.activeElement
  if (!first || !last) {
    return
  }

  if (event.shiftKey && (active === first || !focusable.includes(active as HTMLElement))) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (active === last || !focusable.includes(active as HTMLElement))) {
    event.preventDefault()
    first.focus()
  }
}

function onBreakpointChange(event: MediaQueryListEvent) {
  if (!event.matches) {
    void closeMenu(false)
  }
}

watch(
  () => route.fullPath,
  () => void closeMenu(),
)

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  if (typeof window.matchMedia === 'function') {
    mobileMediaQuery = window.matchMedia('(max-width: 767px)')
    mobileMediaQuery.addEventListener('change', onBreakpointChange)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  mobileMediaQuery?.removeEventListener('change', onBreakpointChange)
  mobileMediaQuery = null
  restoreBackground()
})
</script>

<template>
  <header class="app-header">
    <div class="header-inner">
      <RouterLink class="brand" to="/" aria-label="本草行情首页" @click="closeMenu()">
        <span class="brand-mark" data-brand-mark aria-hidden="true">药</span>
        <span class="brand-name" data-brand-name>本草行情</span>
      </RouterLink>

      <nav class="desktop-navigation" aria-label="主要导航">
        <RouterLink
          v-for="item in navigation"
          :key="item.path"
          :to="item.path"
          class="nav-link"
          :class="{ 'nav-link--featured': item.featured }"
          active-class="nav-link--active"
          exact-active-class="nav-link--active"
          data-nav-link
        >
          {{ item.label }}
        </RouterLink>
      </nav>

      <button
        ref="menuButton"
        class="menu-toggle"
        type="button"
        aria-controls="mobile-navigation"
        :aria-expanded="isMenuOpen"
        :aria-label="isMenuOpen ? '关闭导航菜单' : '打开导航菜单'"
        @click="toggleMenu"
      >
        <span aria-hidden="true" />
        <span aria-hidden="true" />
        <span aria-hidden="true" />
      </button>
    </div>
  </header>

  <div v-show="isMenuOpen" class="mobile-layer">
    <button
      class="mobile-backdrop"
      type="button"
      tabindex="-1"
      aria-label="关闭导航菜单"
      @click="closeMenu()"
    />
    <nav id="mobile-navigation" ref="mobileNavigation" class="mobile-navigation" aria-label="移动导航">
      <RouterLink
        v-for="(item, index) in navigation"
        :key="item.path"
        :ref="index === 0 ? setFirstMobileLink : undefined"
        :to="item.path"
        class="mobile-nav-link"
        :class="{ 'mobile-nav-link--featured': item.featured }"
        active-class="mobile-nav-link--active"
        exact-active-class="mobile-nav-link--active"
        @click="closeMenu()"
      >
        {{ item.label }}
      </RouterLink>
    </nav>
  </div>
</template>

<style scoped>
.app-header {
  position: sticky;
  z-index: var(--z-header);
  top: 0;
  border-bottom: 1px solid color-mix(in srgb, var(--color-line) 88%, transparent);
  background: color-mix(in srgb, var(--color-canvas) 92%, transparent);
  backdrop-filter: blur(16px);
}

.header-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: min(calc(100% - 2 * var(--space-6)), var(--content-max));
  min-height: 72px;
  margin: 0 auto;
}

.brand {
  display: inline-flex;
  gap: var(--space-3);
  align-items: center;
  flex: none;
  color: var(--color-ink);
  text-decoration: none;
}

.brand-mark {
  display: inline-grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 50% 50% 46% 54%;
  background: var(--color-primary);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.24);
  color: var(--color-surface);
  font-family: var(--font-serif);
  font-size: 1.25rem;
  font-weight: 700;
}

.brand-name {
  font-family: var(--font-serif);
  font-size: var(--text-xl);
  font-weight: 700;
  letter-spacing: 0.08em;
}

.desktop-navigation {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.nav-link {
  position: relative;
  padding: var(--space-3) var(--space-4);
  border-radius: 999px;
  color: var(--color-muted-strong);
  font-size: var(--text-sm);
  font-weight: 600;
  text-decoration: none;
  transition: color var(--duration-fast) ease, background-color var(--duration-fast) ease;
}

.nav-link::after {
  position: absolute;
  right: var(--space-4);
  bottom: 4px;
  left: var(--space-4);
  height: 2px;
  border-radius: 999px;
  background: var(--color-primary);
  content: '';
  opacity: 0;
  transform: scaleX(0.35);
  transition: opacity var(--duration-fast) ease, transform var(--duration-fast) ease;
}

.nav-link:hover,
.nav-link--active {
  background: var(--color-primary-soft);
  color: var(--color-primary-dark);
}

.nav-link--active::after {
  opacity: 1;
  transform: scaleX(1);
}

.nav-link--featured:not(.nav-link--active) {
  color: var(--color-primary);
}

.nav-link--featured:not(.nav-link--active)::before {
  position: absolute;
  top: 5px;
  right: 8px;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--color-gold);
  content: '';
}

.menu-toggle {
  display: none;
  width: 44px;
  height: 44px;
  padding: 10px;
  border: 1px solid var(--color-line);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  cursor: pointer;
}

.menu-toggle span {
  display: block;
  width: 100%;
  height: 2px;
  margin: 4px 0;
  border-radius: 2px;
  background: var(--color-ink);
}

.mobile-layer {
  display: none;
}

@media (max-width: 767px) {
  .header-inner {
    width: min(calc(100% - 2 * var(--space-4)), var(--content-max));
    min-height: 64px;
  }

  .desktop-navigation {
    display: none;
  }

  .menu-toggle {
    display: block;
  }

  .mobile-layer {
    position: fixed;
    z-index: var(--z-drawer);
    inset: 64px 0 0;
    display: block;
  }

  .mobile-backdrop {
    position: absolute;
    inset: 0;
    width: 100%;
    border: 0;
    background: rgba(36, 35, 33, 0.3);
  }

  .mobile-navigation {
    position: relative;
    display: grid;
    gap: var(--space-2);
    padding: var(--space-4);
    border-bottom: 1px solid var(--color-line);
    background: var(--color-surface);
    box-shadow: var(--shadow-card);
  }

  .mobile-nav-link {
    padding: var(--space-3) var(--space-4);
    border-left: 3px solid transparent;
    border-radius: var(--radius-control);
    color: var(--color-ink);
    font-weight: 600;
    text-decoration: none;
  }

  .mobile-nav-link--active {
    border-left-color: var(--color-primary);
    background: var(--color-primary-soft);
    color: var(--color-primary-dark);
  }

  .mobile-nav-link--featured:not(.mobile-nav-link--active) {
    color: var(--color-primary);
  }
}
</style>
