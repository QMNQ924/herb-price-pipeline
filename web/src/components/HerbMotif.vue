<script setup lang="ts">
defineProps<{ code: string }>()

const defaultMotif = 'M16 28V13m0 8C8 21 4 16 4 10c7 0 12 4 12 11Zm0-4c0-7 5-12 12-12 0 7-5 12-12 12Z'
const motifs = new Map([
  ['dangshen', 'M16 14c-1 5-5 8-4 15 4-3 8-8 6-15m-5 9-4 2m8-4 4 2M16 15V6m0 5C9 12 7 8 7 5c5 0 8 2 9 6Zm0-2c1-5 5-6 9-6-1 5-4 7-9 6Z'],
  ['huangqi', 'M8 28C12 22 17 16 23 7m-9 14c-6 0-8-4-7-7 5 1 7 3 7 7Zm3-5c-5-1-6-4-5-7 4 1 6 3 5 7Zm0 1c3-4 7-4 11-3-2 4-6 5-11 3Zm4-6c0-4 2-7 6-8 1 4-2 7-6 8Z'],
  ['danggui', 'M16 29V13m0 9c-4-4-7-4-11-3 3 5 7 6 11 3Zm0 2c4-5 8-6 12-5-2 5-7 7-12 5Zm0-11L7 8m9 5 9-5m-9 5V5M4 8l3-3 3 3m3-3 3-3 3 3m3 3 3-3 3 3'],
  ['gancao', 'M16 14v5m0-2c-5 1-7 4-9 10m9-10c0 6-2 9-4 12m4-12c3 4 3 8 2 12m-2-12c6 1 8 5 9 10M16 14V7m0 4C11 12 7 9 6 5c5-1 9 1 10 6Zm0-2c2-4 6-5 11-5-2 5-6 7-11 5Z'],
  ['baizhu', 'M16 29V14m0 11c-6-1-9-4-10-8 6 0 9 3 10 8Zm0-5c3-5 7-6 11-6-1 5-5 8-11 6ZM12 13c0 4 8 4 8 0l2-4H10l2 4Zm-2-4L9 5m5 4-1-6m5 6 1-6m3 6 2-4'],
  ['fuling', 'M7 16c0-6 4-11 9-11s9 5 9 11H7Zm7 0v5c-5 0-9 2-9 5 0 2 5 3 11 3s11-1 11-3c0-3-4-5-9-5v-5m-5-5h.01m6 1h.01'],
  ['danshen', 'M16 22V5m0 17-5 7m5-7 4 7m-4-4-1 4m1-10c-6 0-9-3-10-7 6 0 9 3 10 7Zm0-4c2-5 6-6 10-6-1 5-5 7-10 6Zm0-5c-4 0-6-2-6-5 4 0 6 2 6 5Zm0-3c1-3 4-4 7-4-1 3-4 5-7 4Z'],
  ['maidong', 'M16 22C16 13 13 7 8 4c0 7 3 14 8 18Zm0 0C18 12 21 6 27 3c-1 9-5 15-11 19Zm0 0C13 17 8 15 4 15c2 6 7 8 12 7Zm0 0c1-4 4-6 9-7-2 5-5 7-9 7Zm0 0c-4 2-5 5-3 7 3 1 6-3 3-7Zm1 1c5 0 7 2 6 5-3 2-5 0-6-5Z'],
])
</script>

<template>
  <svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="motifs.get(code) ?? defaultMotif" />
  </svg>
</template>
