import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import {
  apiClient,
  isRequestCanceled,
  normalizeApiFailure,
} from '../api/client'
import type { Herb } from '../api/types'

function parseHerbId(value: string | number | null | undefined): number | null {
  if (typeof value === 'number') {
    return Number.isInteger(value) && value > 0 ? value : null
  }
  if (typeof value !== 'string' || !/^\d+$/.test(value)) {
    return null
  }
  const parsed = Number(value)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null
}

export const useMarketStore = defineStore('market', () => {
  const herbs = ref<Herb[]>([])
  const currentHerbId = ref<number | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  let latestRequest = 0
  let herbLoadController: AbortController | null = null

  const currentHerb = computed(
    () => herbs.value.find((herb) => herb.id === currentHerbId.value) ?? null,
  )

  function setCurrentHerb(value: string | number): boolean {
    const herbId = parseHerbId(value)
    if (herbId === null || !herbs.value.some((herb) => herb.id === herbId)) {
      return false
    }
    currentHerbId.value = herbId
    return true
  }

  function cancelHerbLoad(): void {
    latestRequest += 1
    herbLoadController?.abort()
    herbLoadController = null
    loading.value = false
  }

  async function loadHerbs(preferredHerbId?: string | number | null): Promise<void> {
    const requestId = ++latestRequest
    herbLoadController?.abort()
    const controller = new AbortController()
    herbLoadController = controller
    loading.value = true
    error.value = null
    try {
      const response = await apiClient.get<Herb[]>('/herbs', {
        signal: controller.signal,
      })
      if (requestId !== latestRequest) {
        return
      }
      herbs.value = response.data
      const preferred = parseHerbId(preferredHerbId)
      const validPreferred = preferred !== null && herbs.value.some((herb) => herb.id === preferred)
      const validCurrent = herbs.value.some((herb) => herb.id === currentHerbId.value)
      currentHerbId.value = validPreferred
        ? preferred
        : validCurrent
          ? currentHerbId.value
          : (herbs.value[0]?.id ?? null)
    } catch (requestError: unknown) {
      if (requestId !== latestRequest) {
        return
      }
      if (!isRequestCanceled(requestError)) {
        error.value = normalizeApiFailure(requestError).message
      }
    } finally {
      if (requestId === latestRequest) {
        loading.value = false
        if (herbLoadController === controller) {
          herbLoadController = null
        }
      }
    }
  }

  return {
    herbs,
    currentHerbId,
    currentHerb,
    loading,
    error,
    cancelHerbLoad,
    loadHerbs,
    setCurrentHerb,
  }
})
