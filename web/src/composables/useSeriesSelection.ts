import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { Herb, HerbFilters, SeriesCombination } from '../api/types'

function positiveInteger(value: unknown): number | null {
  if (typeof value !== 'string' || !/^\d+$/.test(value)) return null
  const parsed = Number(value)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null
}

export interface SeriesSelectionOptions {
  showMarket?: boolean
}

export function useSeriesSelection(options: SeriesSelectionOptions = {}) {
  const route = useRoute()
  const showMarket = options.showMarket ?? true
  const herbs = ref<Herb[]>([])
  const filters = ref<HerbFilters | null>(null)
  const herbId = ref<number | null>(null)
  const marketId = ref<number | null>(null)
  const originId = ref<number | null>(null)
  const specificationId = ref<number | null>(null)
  const linkedCombination = ref<SeriesCombination | null>(null)
  const linkedSeriesId = computed(() => linkedCombination.value?.series_id ?? null)
  const herbsLoading = ref(false)
  const filtersLoading = ref(false)
  const herbsError = ref<string | null>(null)
  const filtersError = ref<string | null>(null)
  let herbController: AbortController | null = null
  let filterController: AbortController | null = null
  let herbRequest = 0
  let filterRequest = 0

  const selectedCombination = computed<SeriesCombination | null>(() => {
    if (linkedCombination.value !== null) return linkedCombination.value
    if (herbId.value === null || originId.value === null || specificationId.value === null) {
      return null
    }
    if (showMarket && marketId.value === null) return null
    return filters.value?.combinations.find((combination) => (
      (!showMarket || combination.market_id === marketId.value)
      && combination.origin_id === originId.value
      && combination.specification_id === specificationId.value
    )) ?? null
  })

  const seriesId = computed(() => selectedCombination.value?.series_id ?? null)

  function clearDimensions(): void {
    linkedCombination.value = null
    marketId.value = null
    originId.value = null
    specificationId.value = null
  }

  function restoreDimensions(): void {
    const combinations = filters.value?.combinations ?? []
    const requestedSeries = positiveInteger(route.query.series)
    if (showMarket && requestedSeries !== null && positiveInteger(route.query.herb) === herbId.value) {
      const primary = filters.value?.primary_combination
      const linked = primary?.series_id === requestedSeries
        ? primary
        : combinations.find(item => item.series_id === requestedSeries)
      if (linked) {
        marketId.value = linked.market_id
        originId.value = linked.origin_id
        specificationId.value = linked.specification_id
        linkedCombination.value = linked
        return
      }
    }
    const requestedMarket = positiveInteger(route.query.market)
    const requestedOrigin = positiveInteger(route.query.origin)
    const requestedSpecification = positiveInteger(route.query.specification)

    if (showMarket && requestedMarket !== null && combinations.some((item) => item.market_id === requestedMarket)) {
      marketId.value = requestedMarket
    }
    const originCandidates = combinations.filter((item) => !showMarket || item.market_id === marketId.value)
    if (requestedOrigin !== null && originCandidates.some((item) => item.origin_id === requestedOrigin)) {
      originId.value = requestedOrigin
    }
    const specificationCandidates = originCandidates.filter((item) => item.origin_id === originId.value)
    if (
      requestedSpecification !== null
      && specificationCandidates.some((item) => item.specification_id === requestedSpecification)
    ) {
      specificationId.value = requestedSpecification
    }
  }

  async function loadFilters(restoreFromRoute = false): Promise<void> {
    const selectedHerbId = herbId.value
    filterController?.abort()
    filters.value = null
    filtersError.value = null
    if (selectedHerbId === null) return

    const requestId = ++filterRequest
    const controller = new AbortController()
    filterController = controller
    filtersLoading.value = true
    try {
      const response = await apiClient.get<HerbFilters>(`/herbs/${selectedHerbId}/filters`, {
        signal: controller.signal,
      })
      if (requestId !== filterRequest) return
      filters.value = response.data
      if (restoreFromRoute) restoreDimensions()
    } catch (requestError: unknown) {
      if (requestId !== filterRequest || isRequestCanceled(requestError)) return
      filtersError.value = normalizeApiFailure(requestError).message
    } finally {
      if (requestId === filterRequest) {
        filtersLoading.value = false
        if (filterController === controller) filterController = null
      }
    }
  }

  async function loadHerbs(): Promise<void> {
    herbController?.abort()
    const requestId = ++herbRequest
    const controller = new AbortController()
    herbController = controller
    herbsLoading.value = true
    herbsError.value = null
    try {
      const response = await apiClient.get<Herb[]>('/herbs', { signal: controller.signal })
      if (requestId !== herbRequest) return
      herbs.value = response.data
      const requestedHerb = positiveInteger(route.query.herb)
      herbId.value = response.data.some((herb) => herb.id === requestedHerb)
        ? requestedHerb
        : (response.data[0]?.id ?? null)
      clearDimensions()
      await loadFilters(true)
    } catch (requestError: unknown) {
      if (requestId !== herbRequest || isRequestCanceled(requestError)) return
      herbsError.value = normalizeApiFailure(requestError).message
    } finally {
      if (requestId === herbRequest) {
        herbsLoading.value = false
        if (herbController === controller) herbController = null
      }
    }
  }

  function selectHerb(value: number | null): void {
    if (value === herbId.value) return
    herbId.value = value
    clearDimensions()
    filterRequest += 1
    filterController?.abort()
    filterController = null
    void loadFilters(false)
  }

  function selectMarket(value: number | null): void {
    linkedCombination.value = null
    marketId.value = value
    originId.value = null
    specificationId.value = null
  }

  function selectOrigin(value: number | null): void {
    linkedCombination.value = null
    originId.value = value
    specificationId.value = null
  }

  function selectSpecification(value: number | null): void {
    linkedCombination.value = null
    specificationId.value = value
  }

  function retryFilters(): void {
    void loadFilters(true)
  }

  onMounted(() => {
    void loadHerbs()
  })

  onBeforeUnmount(() => {
    herbRequest += 1
    filterRequest += 1
    herbController?.abort()
    filterController?.abort()
    herbController = null
    filterController = null
  })

  return {
    herbs,
    filters,
    herbId,
    marketId,
    originId,
    specificationId,
    herbsLoading,
    filtersLoading,
    herbsError,
    filtersError,
    selectedCombination,
    linkedSeriesId,
    seriesId,
    loadHerbs,
    retryFilters,
    selectHerb,
    selectMarket,
    selectOrigin,
    selectSpecification,
  }
}
