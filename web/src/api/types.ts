export type DateString = string
export type DateTimeString = string
export type DecimalString = string
export type Currency = 'CNY'
export type DisplayUnit = '元'

export interface AnomalyEvent {
  date: string
  price: string
  previous_price: string
  change_percent: string
  reference_count: number
  rules: Array<'3sigma' | 'iqr'>
  sigma_lower: number
  sigma_upper: number
  iqr_lower: number
  iqr_upper: number
}

export interface AnomalyResponse {
  series_id: number
  context: { herb: string; market: string; origin: string; specification: string }
  start_date: string
  end_date: string
  data_as_of: string | null
  rule_version: string
  reference_days: number
  min_reference_count: number
  min_change_percent: number
  evaluated_days: number
  skipped_gap_days: number
  skipped_reference_days: number
  points: Array<{ date: string; price: string }>
  items: AnomalyEvent[]
}

export interface Herb {
  id: number
  code: string
  name: string
  primary_series_id: number
}

export interface DimensionOption {
  id: number
  code: string
  name: string
}

export interface SpecificationOption {
  id: number
  name: string
}

export interface SeriesCombination {
  series_id: number
  market_id: number
  market_code: string
  market_name: string
  origin_id: number
  origin_code: string
  origin_name: string
  specification_id: number
  specification_name: string
}

export interface HerbFilters {
  markets: DimensionOption[]
  origins: DimensionOption[]
  specifications: SpecificationOption[]
  combinations: SeriesCombination[]
  primary_combination?: SeriesCombination
}

export interface PricePoint {
  date: DateString
  price: DecimalString
  label: string
}

export interface PriceTrend {
  points: PricePoint[]
  currency: Currency
  display_unit: DisplayUnit
}

export interface MultiMarketTrendSeries {
  series_id: number
  market_id: number
  market_name: string
  points: PricePoint[]
}

export interface PriceSummary {
  latest_price: DecimalString | null
  latest_date: DateString | null
  highest_price: DecimalString | null
  lowest_price: DecimalString | null
  average_price: DecimalString | null
  range_change_percent: DecimalString | null
  change_7d_percent: DecimalString | null
  change_7d_baseline_date: DateString | null
  change_30d_percent: DecimalString | null
  change_30d_baseline_date: DateString | null
  currency: Currency
  display_unit: DisplayUnit
}

export interface MarketComparisonItem {
  market_id: number
  market_code: string
  market_name: string
  series_id: number
  price: DecimalString
}

export interface MarketComparison {
  comparison_date: DateString | null
  markets: MarketComparisonItem[]
  highest_price: DecimalString | null
  lowest_price: DecimalString | null
  spread: DecimalString | null
  reason: string | null
  currency: Currency
  display_unit: DisplayUnit
}

export type RankingPeriod = '7d' | '30d'

export interface RankingItem {
  herb_id: number
  herb_code: string
  herb_name: string
  series_id: number
  latest_price: DecimalString
  latest_date: DateString
  baseline_date: DateString
  change_percent: DecimalString
  currency: Currency
  display_unit: DisplayUnit
}

export interface RankingResponse {
  period: RankingPeriod
  items: RankingItem[]
  missing_count: number
  currency: Currency
  display_unit: DisplayUnit
}

export type TrendRange = '1m' | '3m' | '1y' | 'all'

export interface DashboardTrend {
  range: TrendRange
  points: PricePoint[]
  currency: Currency
  display_unit: DisplayUnit
}

export interface HerbOverviewItem {
  herb_id: number
  herb_code: string
  herb_name: string
  series_id: number
  series_context?: Pick<SeriesCombination, 'market_name' | 'origin_name' | 'specification_name'> | null
  latest_price: DecimalString | null
  latest_date: DateString | null
  change_30d_percent: DecimalString | null
  change_30d_baseline_date: DateString | null
  currency: Currency
  display_unit: DisplayUnit
}

export interface PredictionPoint {
  target_date: DateString
  predicted_price: DecimalString
  lower_price: DecimalString | null
  upper_price: DecimalString | null
}

export interface PredictionForecast {
  model_label: string
  data_as_of: DateString
  horizon_weeks: 1
  is_stale: boolean
  baseline_price: DecimalString
  weather_complete: boolean
  history: Array<{ date: DateString; price: DecimalString }>
  context: { source: string; herb: string; market: string; origin: string; specification: string }
  validation: {
    sample_count: number
    mae: number
    baseline_mae: number
    changed_mae: number | null
    baseline_changed_mae: number | null
  }
}

export interface PredictionPreparingStatus {
  enabled: false
  status: 'preparing'
  message: '预测模型正在准备中'
}

export interface PredictionReadyStatus {
  enabled: true
  status: 'ready'
  model_name: string
  model_version: string
  trained_at: DateTimeString | null
  generated_at: DateTimeString
}

export type PredictionStatus = PredictionPreparingStatus | PredictionReadyStatus

export interface PredictionSeriesPreparing extends PredictionPreparingStatus {
  points: PredictionPoint[]
}

export interface PredictionSeriesReady extends PredictionReadyStatus {
  points: PredictionPoint[]
  forecast?: PredictionForecast
  currency: Currency
  display_unit: DisplayUnit
}

export type PredictionSeries = PredictionSeriesPreparing | PredictionSeriesReady

export interface DashboardPayload {
  herb: Herb
  summary: PriceSummary
  trend: DashboardTrend
  market_comparison: MarketComparison
  ranking: RankingResponse
  herb_overview: HerbOverviewItem[]
  prediction: PredictionSeries | null
  data_as_of: DateString | null
}

export interface PriceDetailItem {
  date: DateString
  herb: string
  market: string
  origin: string
  specification: string
  price: DecimalString
  display_unit: DisplayUnit
}

export interface PaginatedPriceDetails {
  items: PriceDetailItem[]
  page: number
  page_size: number
  has_previous: boolean
  has_next: boolean
}
