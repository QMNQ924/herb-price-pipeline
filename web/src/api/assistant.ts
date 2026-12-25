export interface Coverage {
  herbs: string[]
  markets: number
  series: number
  as_of: string | null
}

export interface QuoteRow {
  herb: string
  herb_id: number
  series_id: number
  market: string
  specification: string
  origin: string
  price: number | null
  base?: number | null
  change?: number | null
  date?: string
  rules?: string[]
  points?: (number | null)[]
}

export interface Answer {
  intent: 'up' | 'down' | 'market' | 'anomaly' | 'trend' | 'help'
  mode?: 'local' | 'rules'
  notice?: string
  as_of?: string
  start?: string
  answer: string
  note?: string
  rows: QuoteRow[]
}
