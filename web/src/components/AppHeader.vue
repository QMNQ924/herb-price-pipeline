<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const isMenuOpen = ref(false)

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

function closeMenu() {
  isMenuOpen.value = false
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    closeMenu()
  }
}

watch(() => route.fullPath, closeMenu)
onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <header class="app-header">
    <div class="header-inner">
      <RouterLink class="brand" to="/" aria-label="本草行情首页" @click="closeMenu">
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
        class="menu-toggle"
        type="button"
        aria-controls="mobile-navigation"
        :aria-expanded="isMenuOpen"
        :aria-label="isMenuOpen ? '关闭导航菜单' : '打开导航菜单'"
        @click="isMenuOpen = !isMenuOpen"
      >
        <span aria-hidden="true" />
        <span aria-hidden="true" />
        <span aria-hidden="true" />
      </button>
    </div>
  </header>

  <div v-show="isMenuOpen" class="mobile-layer">
    <button class="mobile-backdrop" type="button" aria-label="关闭导航菜单" @click="closeMenu" />
    <nav id="mobile-navigation" class="mobile-navigation" aria-label="移动导航">
      <RouterLink
        v-for="item in navigation"
        :key="item.path"
        :to="item.path"
        class="mobile-nav-link"
        :class="{ 'mobile-nav-link--featured': item.featured }"
        active-class="mobile-nav-link--active"
        exact-active-class="mobile-nav-link--active"
        @click="closeMenu"
      >
        {{ item.label }}
      </RouterLink>
    </nav>
  </div>
</template>

<style scoped>
.app-header {
  position: sticky;
  z-index: 20;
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
