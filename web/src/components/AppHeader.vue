<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch, type ComponentPublicInstance } from 'vue'
import { useRoute } from 'vue-router'
import leaf from '../market-leaf.svg?raw'
import HerbSearch from './HerbSearch.vue'

const route = useRoute()
const isMenuOpen = ref(false)
const menuButton = ref<HTMLButtonElement | null>(null)
const firstMobileLink = ref<HTMLAnchorElement | null>(null)
const mobileNavigation = ref<HTMLElement | null>(null)
const isScrolled = ref(false)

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
}

const navigation: readonly NavigationItem[] = [
  { label: '行情总览', path: '/' },
  { label: '行情问答', path: '/assistant' },
  { label: '历史价格', path: '/prices' },
  { label: '市场对比', path: '/comparison' },
  { label: '跨站报价对照', path: '/source-comparison' },
  { label: '价格预测', path: '/prediction' },
  { label: '异动检测', path: '/anomalies' },
  { label: '关联分析', path: '/mining' },
  { label: '数据明细', path: '/data' },
]

function setFirstMobileLink(value: Element | ComponentPublicInstance | null) {
  const el = value instanceof Element ? value : (value as ComponentPublicInstance | null)?.$el
  firstMobileLink.value = el instanceof HTMLAnchorElement ? el : null
}

function lockBackground() {
  if (backgroundState) return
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
  if (!backgroundState) return
  document.body.style.overflow = backgroundState.bodyOverflow
  if (backgroundState.main) {
    if (backgroundState.mainHadInert) backgroundState.main.setAttribute('inert', '')
    else backgroundState.main.removeAttribute('inert')
  }
  backgroundState = null
}

async function openMenu() {
  if (isMenuOpen.value) return
  lockBackground()
  isMenuOpen.value = true
  await nextTick()
  if (isMenuOpen.value) firstMobileLink.value?.focus()
}

async function closeMenu(restoreFocus = true) {
  if (!isMenuOpen.value) return
  isMenuOpen.value = false
  restoreBackground()
  await nextTick()
  if (restoreFocus) menuButton.value?.focus()
}

function toggleMenu() {
  if (isMenuOpen.value) void closeMenu()
  else void openMenu()
}

function focusableMenuElements(): HTMLElement[] {
  const links = Array.from(mobileNavigation.value?.querySelectorAll<HTMLAnchorElement>('a[href]') ?? [])
  return menuButton.value ? [menuButton.value, ...links] : links
}

function onKeydown(event: KeyboardEvent) {
  if (!isMenuOpen.value) return
  if (event.key === 'Escape') { event.preventDefault(); void closeMenu(); return }
  if (event.key !== 'Tab') return
  const focusable = focusableMenuElements()
  const first = focusable[0]
  const last = focusable.at(-1)
  const active = document.activeElement
  if (!first || !last) return
  if (event.shiftKey && (active === first || !focusable.includes(active as HTMLElement))) {
    event.preventDefault(); last.focus()
  } else if (!event.shiftKey && (active === last || !focusable.includes(active as HTMLElement))) {
    event.preventDefault(); first.focus()
  }
}

function onBreakpointChange(event: MediaQueryListEvent) {
  if (!event.matches) void closeMenu(false)
}

function onScroll() {
  isScrolled.value = window.scrollY > 8
}

watch(() => route.fullPath, () => void closeMenu())

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  window.addEventListener('scroll', onScroll, { passive: true })
  onScroll()
  if (typeof window.matchMedia === 'function') {
    mobileMediaQuery = window.matchMedia('(max-width: 767px)')
    mobileMediaQuery.addEventListener('change', onBreakpointChange)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  window.removeEventListener('scroll', onScroll)
  mobileMediaQuery?.removeEventListener('change', onBreakpointChange)
  mobileMediaQuery = null
  restoreBackground()
})
</script>

<template>
  <header class="app-header" :class="{ 'is-scrolled': isScrolled }">
    <div class="header-inner">
      <RouterLink class="brand" to="/" aria-label="本草行情首页" @click="closeMenu()">
        <span class="brand-mark" data-brand-mark aria-hidden="true" v-html="leaf"></span>
        <span class="brand-name" data-brand-name>本草行情</span>
      </RouterLink>

      <nav class="desktop-nav" aria-label="主要导航">
        <RouterLink
          v-for="item in navigation"
          :key="item.path"
          :to="item.path"
          class="nav-link"
          data-nav-link
          active-class="nav-link--active"
          exact-active-class="nav-link--active"
        >
          {{ item.label }}
        </RouterLink>
      </nav>

      <div class="header-actions">
        <HerbSearch @open="closeMenu(false)" />
        <RouterLink class="account" to="/workspace" aria-label="个人工作台">工作台</RouterLink>
        <button
          ref="menuButton"
          class="menu-toggle"
          type="button"
          aria-controls="mobile-navigation"
          :aria-expanded="isMenuOpen"
          :aria-label="isMenuOpen ? '关闭导航菜单' : '打开导航菜单'"
          @click="toggleMenu"
        >
          <span class="hamburger" :class="{ 'is-open': isMenuOpen }" aria-hidden="true">
            <span></span><span></span><span></span>
          </span>
        </button>
      </div>
    </div>
  </header>

  <Teleport to="body">
    <Transition name="mobile">
      <div v-show="isMenuOpen" class="mobile-layer">
        <button
          class="mobile-backdrop"
          type="button"
          tabindex="-1"
          aria-label="关闭导航菜单"
          @click="closeMenu()"
        />
        <nav
          id="mobile-navigation"
          ref="mobileNavigation"
          class="mobile-panel"
          aria-label="移动导航"
        >
          <p class="mobile-heading">导航</p>
          <ul class="mobile-list">
            <li v-for="(item, index) in navigation" :key="item.path">
              <RouterLink
                :ref="index === 0 ? setFirstMobileLink : undefined"
                :to="item.path"
                class="mobile-link"
                active-class="mobile-link--active"
                exact-active-class="mobile-link--active"
                @click="closeMenu()"
              >
                <span>{{ item.label }}</span>
                <span class="mobile-arrow" aria-hidden="true">&rarr;</span>
              </RouterLink>
            </li>
          </ul>
        </nav>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.app-header {
  position: sticky;
  z-index: var(--z-header);
  top: 0;
  border-bottom: 1px solid var(--color-line);
  background: rgba(255, 255, 255, .96);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  transition:
    background var(--duration-base) var(--ease-out),
    border-color var(--duration-base) var(--ease-out);
}
.app-header.is-scrolled {
  border-bottom-color: var(--color-line);
  background: rgba(255, 255, 255, .98);
}

.header-inner {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
  gap: 14px;
  width: min(calc(100% - 48px), var(--content-max));
  height: var(--header-h);
  margin: 0 auto;
}

/* --- 品牌 --- */
.brand {
  display: inline-flex;
  align-items: center;
  justify-self: start;
  gap: 8px;
  color: var(--color-ink);
  text-decoration: none;
}
.brand-mark { display: flex; width: 38px; height: 38px; }
.brand-name {
  font: 700 30px/1.2 var(--font-serif);
  letter-spacing: .08em;
  white-space: nowrap;
  color: var(--color-ink);
}

/* --- 桌面导航 --- */
.desktop-nav {
  display: flex;
  align-items: center;
  gap: 12px;
}
.nav-link {
  padding: 18px 0;
  color: var(--color-ink);
  font-size: 15px;
  font-weight: 400;
  text-decoration: none;
  white-space: nowrap;
  transition: color var(--duration-fast) var(--ease-out);
}
.nav-link--active { font-weight: 650; box-shadow: inset 0 -2px var(--color-primary); }
.nav-link:hover,
.nav-link--active {
  color: var(--color-primary);
}

/* --- 右侧动作 --- */
.header-actions {
  display: flex;
  justify-self: end;
  align-items: center;
  gap: 10px;
}
.account { font-size: 13px; white-space: nowrap; color: var(--color-primary-dark); text-decoration: none; }
.account:hover { text-decoration: underline; }

.menu-toggle {
  display: none;
  width: 40px;
  height: 40px;
  padding: 0;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  transition: background var(--duration-fast) var(--ease-out);
}
.menu-toggle:hover { background: var(--color-canvas-deep); }
.hamburger { display: flex; flex-direction: column; gap: 4px; width: 17px; }
.hamburger span {
  display: block;
  height: 1.5px;
  border-radius: 2px;
  background: var(--color-ink);
  transition: transform var(--duration-base) var(--ease-inout), opacity var(--duration-fast) var(--ease-out);
}
.hamburger.is-open span:nth-child(1) { transform: translateY(5.5px) rotate(45deg); }
.hamburger.is-open span:nth-child(2) { opacity: 0; }
.hamburger.is-open span:nth-child(3) { transform: translateY(-5.5px) rotate(-45deg); }

/* --- 移动抽屉 --- */
.mobile-layer {
  position: fixed;
  z-index: var(--z-drawer);
  inset: 0;
}
.mobile-backdrop {
  position: absolute;
  inset: 0;
  width: 100%;
  border: 0;
  background: rgba(0, 0, 0, .16);
  backdrop-filter: blur(2px);
  cursor: pointer;
}
.mobile-panel {
  position: absolute;
  top: var(--header-h);
  max-height: calc(100dvh - var(--header-h));
  overflow-y: auto;
  left: 0;
  right: 0;
  padding: var(--space-5) var(--space-5) var(--space-4);
  border-bottom: 1px solid var(--color-line);
  background: var(--color-surface);
  box-shadow: 0 12px 24px rgba(0, 0, 0, .06);
}
.mobile-heading {
  margin: 0 0 var(--space-2);
  padding: 0 var(--space-2);
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  letter-spacing: normal;
  text-transform: uppercase;
  color: var(--color-muted);
}
.mobile-list {
  display: grid;
  gap: 2px;
  margin: 0 0 var(--space-3);
  padding: 0;
  list-style: none;
}
.mobile-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-2);
  border-bottom: 1px solid var(--color-line);
  color: var(--color-ink);
  font-size: var(--text-base);
  font-weight: var(--font-medium);
  text-decoration: none;
  transition: background var(--duration-fast) var(--ease-out), color var(--duration-fast) var(--ease-out);
}
.mobile-link:hover { background: var(--color-canvas-deep); }
.mobile-link--active {
  color: var(--color-primary);
  font-weight: var(--font-semibold);
}
.mobile-arrow {
  font-size: var(--text-sm);
  color: var(--color-muted);
  transition: transform var(--duration-fast) var(--ease-out);
}
.mobile-link:hover .mobile-arrow { transform: translateX(3px); }


.mobile-enter-active { transition: opacity var(--duration-base) var(--ease-out); }
.mobile-leave-active { transition: opacity var(--duration-fast) var(--ease-in); }
.mobile-enter-from,
.mobile-leave-to { opacity: 0; }

@media (max-width: 1160px) {
  .brand-name { font-size: 28px; }
  .header-inner { grid-template-columns: auto minmax(0, 1fr) auto; gap: 20px; }
  .desktop-nav { justify-content: center; gap: 14px; }
}
@media (max-width: 1032px) {
  .header-inner { gap: 12px; }
  .desktop-nav { gap: 10px; }
  .nav-link { font-size: 14px; }
  .header-actions { gap: 4px; }
}
@media (min-width: 768px) and (max-width: 916px) {
  .brand-name { font-size: 22px; }
  .brand-mark { width: 30px; height: 30px; }
  .header-inner { width: calc(100% - 24px); gap: 6px; }
  .desktop-nav { gap: 7px; }
  .nav-link { font-size: 13px; }
}
@media (min-width: 768px) and (max-width: 815px) {
  .desktop-nav { gap: 6px; }
  .brand-name { font-size: 19px; }
  .brand-mark { width: 26px; height: 26px; }
  .brand { gap: 4px; }
  .nav-link { font-size: 12px; }
}
@media (max-width: 767px) {
  .header-inner { grid-template-columns: 1fr auto; width: calc(100% - 32px); }
  .desktop-nav { display: none; }
  .brand-name { font-size: 26px; }
  .brand-mark { width: 32px; height: 32px; }
  .menu-toggle { display: flex; }
}
</style>
