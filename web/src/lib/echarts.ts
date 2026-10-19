import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([LineChart, BarChart, GridComponent, TooltipComponent, CanvasRenderer])

export type MarketChart = ReturnType<typeof echarts.init>

export function initChart(element: HTMLElement): MarketChart {
  return echarts.init(element)
}
