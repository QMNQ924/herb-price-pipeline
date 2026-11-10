<script setup lang="ts">
import AppHeader from './components/AppHeader.vue'
import { useRoute } from 'vue-router'

const route = useRoute()
</script>

<template>
  <AppHeader />
  <main class="app-main" :class="{ 'app-main--home': route.name === 'dashboard' }">
    <RouterView v-slot="{ Component }">
      <component :is="Component" :key="route.name === 'prices' ? String(route.query.series ?? '') : undefined" />
    </RouterView>
  </main>
</template>
