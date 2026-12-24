import { readFile } from 'node:fs/promises'

import { expect, test, type Page } from '@playwright/test'

interface RecordedRequest {
  pathname: string
  query: Record<string, string>
}

interface MockOptions {
  emptyComparison?: boolean
  singleMarket?: boolean
}

function weeklyForecast(herbId: number) {
  const herb = herbs.find(item => item.id === herbId) ?? herbs[0]
  const history = Array.from({ length: 12 }, (_, index) => ({
    date: new Date(Date.UTC(2026, 7, 16 + index * 7)).toISOString().slice(0, 10),
    price: String(89 + index),
  }))
  return {
    enabled: true, status: 'ready', model_name: 'lstm_price_weather',
    model_version: '20261104T080245193771Z', trained_at: null, generated_at: '2026-11-06T00:00:00Z',
    currency: 'CNY', display_unit: '元',
    points: [{ target_date: '2026-11-08', predicted_price: '100.1200', lower_price: null, upper_price: null }],
    forecast: {
      model_label: 'LSTM（价格＋天气）', data_as_of: '2026-11-01', horizon_weeks: 1,
      is_stale: herbId === 2, baseline_price: '100.0000', weather_complete: false, history,
      context: { source: 'zyctd', herb: herb.name, market: '安国药市', origin: '甘肃', specification: '统货' },
      validation: { sample_count: 6645, mae: 1.6855, baseline_mae: 1.6384, changed_mae: 13.3823, baseline_changed_mae: 13.4082 },
    },
  }
}

const herbs = [
  { id: 1, code: 'dangshen', name: '党参', primary_series_id: 101 },
  { id: 2, code: 'huangqi', name: '黄芪', primary_series_id: 201 },
  { id: 3, code: 'danggui', name: '当归', primary_series_id: 301 },
  { id: 4, code: 'gancao', name: '甘草', primary_series_id: 401 },
  { id: 5, code: 'baizhu', name: '白术', primary_series_id: 501 },
  { id: 6, code: 'fuling', name: '茯苓', primary_series_id: 601 },
  { id: 7, code: 'danshen', name: '丹参', primary_series_id: 701 },
  { id: 8, code: 'maidong', name: '麦冬', primary_series_id: 801 },
  { id: 9, code: 'chuanxiong', name: '川芎', primary_series_id: 901 },
]

const filters = {
  markets: [
    { id: 10, code: 'bozhou', name: '亳州市场' },
    { id: 20, code: 'chengdu', name: '成都市场' },
  ],
  origins: [{ id: 30, code: 'gansu', name: '甘肃' }],
  specifications: [{ id: 50, name: '统货' }],
  combinations: [
    {
      series_id: 101,
      market_id: 10,
      market_code: 'bozhou',
      market_name: '亳州市场',
      origin_id: 30,
      origin_code: 'gansu',
      origin_name: '甘肃',
      specification_id: 50,
      specification_name: '统货',
    },
    {
      series_id: 102,
      market_id: 20,
      market_code: 'chengdu',
      market_name: '成都市场',
      origin_id: 30,
      origin_code: 'gansu',
      origin_name: '甘肃',
      specification_id: 50,
      specification_name: '统货',
    },
  ],
}

const summary = {
  latest_price: '100.00',
  latest_date: '2026-03-01',
  highest_price: '105.00',
  lowest_price: '80.00',
  average_price: '92.50',
  range_change_percent: '25.00',
  change_7d_percent: null,
  change_7d_baseline_date: null,
  change_30d_percent: null,
  change_30d_baseline_date: null,
  currency: 'CNY',
  display_unit: '元',
}

const dailyTrend = {
  points: [
    { date: '2026-02-01', price: '80.00', label: '价格' },
    { date: '2026-03-01', price: '100.00', label: '价格' },
  ],
  currency: 'CNY',
  display_unit: '元',
}

const monthlyTrend = {
  points: [
    { date: '2026-01-01', price: '82.00', label: '月均价格' },
    { date: '2026-03-01', price: '98.00', label: '月均价格' },
  ],
  currency: 'CNY',
  display_unit: '元',
}

function dashboard(herbId: number) {
  const herb = herbs.find((item) => item.id === herbId) ?? herbs[0]
  return {
    herb,
    summary: {
      ...summary,
      latest_price: herbId === 2 ? '36.00' : '100.00',
      change_7d_percent: null,
      change_30d_percent: null,
    },
    trend: {
      range: '1y',
      ...dailyTrend,
    },
    market_comparison: {
      comparison_date: '2026-03-01',
      markets: [
        { market_id: 10, market_code: 'bozhou', market_name: '亳州市场', series_id: 101, price: '100.00' },
        { market_id: 20, market_code: 'chengdu', market_name: '成都市场', series_id: 102, price: '95.00' },
      ],
      highest_price: '100.00',
      lowest_price: '95.00',
      spread: '5.00',
      reason: null,
      currency: 'CNY',
      display_unit: '元',
    },
    ranking: {
      period: '30d',
      items: [
        {
          herb_id: 1,
          herb_code: 'dangshen',
          herb_name: '党参',
          series_id: 101,
          latest_price: '100.00',
          latest_date: '2026-03-01',
          baseline_date: '2026-02-01',
          change_percent: '4.00',
          currency: 'CNY',
          display_unit: '元',
        },
      ],
      missing_count: 0,
      currency: 'CNY',
      display_unit: '元',
    },
    herb_overview: herbs.map((item, index) => ({
      herb_id: item.id,
      herb_code: item.code,
      herb_name: item.name,
      series_id: item.primary_series_id,
      series_context: {
        market_name: '亳州市场', origin_name: '甘肃', specification_name: '统货',
      },
      latest_price: index === 5 ? null : `${30 + index}.00`,
      latest_date: index === 5 ? null : '2026-03-01',
      change_30d_percent: null,
      change_30d_baseline_date: null,
      currency: 'CNY',
      display_unit: '元',
    })),
    prediction: {
      enabled: false,
      status: 'preparing',
      message: '预测模型正在准备中',
      points: [],
    },
    data_as_of: '2026-03-01',
  }
}

async function mockPublicApi(page: Page, options: MockOptions = {}): Promise<RecordedRequest[]> {
  const requests: RecordedRequest[] = []
  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url())
    const query = Object.fromEntries(url.searchParams.entries())
    requests.push({ pathname: url.pathname, query })

    if (url.pathname === '/api/v1/herbs') {
      await route.fulfill({ json: herbs })
      return
    }
    if (/^\/api\/v1\/herbs\/\d+\/filters$/u.test(url.pathname)) {
      const herbId = Number(url.pathname.split('/')[4])
      const primarySeriesId = herbs.find(herb => herb.id === herbId)?.primary_series_id
      await route.fulfill({
        json: options.singleMarket
          ? {
              ...filters,
              markets: filters.markets.slice(0, 1),
              combinations: filters.combinations.slice(0, 1),
            }
          : primarySeriesId && primarySeriesId !== 101
            ? { ...filters, primary_combination: { ...filters.combinations[0], series_id: primarySeriesId } }
            : filters,
      })
      return
    }
    if (url.pathname === '/api/v1/dashboard') {
      await route.fulfill({ json: dashboard(Number(url.searchParams.get('herb_id') ?? 1)) })
      return
    }
    if (url.pathname === '/api/v1/prices/summary') {
      await route.fulfill({ json: summary })
      return
    }
    if (url.pathname === '/api/v1/prices/trend') {
      const isMonthly = url.searchParams.get('granularity') === 'month'
      const seriesId = Number(url.searchParams.get('series_id'))
      const payload = isMonthly
        ? monthlyTrend
        : {
            ...dailyTrend,
            points: dailyTrend.points.map((point) => ({
              ...point,
              price: seriesId === 102 ? `${Number(point.price) - 5}.00` : point.price,
            })),
          }
      await route.fulfill({ json: payload })
      return
    }
    if (url.pathname === '/api/v1/prices/market-comparison') {
      await route.fulfill({
        json: options.emptyComparison
          ? {
              comparison_date: null,
              markets: [],
              highest_price: null,
              lowest_price: null,
              spread: null,
              reason: 'NO_COMMON_DATE',
              currency: 'CNY',
              display_unit: '元',
            }
          : {
              comparison_date: '2026-03-01',
              markets: [
                { market_id: 10, market_code: 'bozhou', market_name: '亳州市场', series_id: 101, price: '100.00' },
                { market_id: 20, market_code: 'chengdu', market_name: '成都市场', series_id: 102, price: '95.00' },
              ],
              highest_price: '100.00',
              lowest_price: '95.00',
              spread: '5.00',
              reason: null,
              currency: 'CNY',
              display_unit: '元',
            },
      })
      return
    }
    if (url.pathname === '/api/v1/prices') {
      const currentPage = Number(url.searchParams.get('page') ?? 1)
      await route.fulfill({
        json: {
          items: [
            {
              date: '2026-03-01',
              herb: '党参',
              market: '亳州市场',
              origin: '甘肃',
              specification: '统货',
              price: '100.00',
              display_unit: '元',
            },
          ],
          page: currentPage,
          page_size: Number(url.searchParams.get('page_size') ?? 50),
          has_previous: currentPage > 1,
          has_next: currentPage === 1,
        },
      })
      return
    }
    if (url.pathname === '/api/v1/exports/prices.csv') {
      await route.fulfill({
        status: 200,
        headers: {
          'Content-Disposition': 'attachment; filename="herb-prices.csv"',
          'Content-Type': 'text/csv; charset=utf-8',
        },
        body: '\uFEFF日期,药材,市场,产地,规格,价格,价格单位\r\n2026-03-01,党参,亳州市场,甘肃,统货,100.00,元\r\n',
      })
      return
    }
    if (/^\/api\/v1\/predictions\/\d+$/u.test(url.pathname)) {
      await route.fulfill({
        json: {
          enabled: false,
          status: 'preparing',
          message: '预测模型正在准备中',
          points: [],
        },
      })
      return
    }
    await route.fulfill({
      status: 404,
      json: { code: 'NOT_FOUND', message: '测试接口不存在' },
    })
  })
  return requests
}

async function expectVisibleLabelsAreChinese(page: Page): Promise<void> {
  const visibleText = await page.locator('body').innerText()
  expect(visibleText).not.toMatch(/[A-Za-z]+/u)
}

test('周预测展示真实点预测结构并支持切换药材与窄屏', async ({ page }) => {
  await mockPublicApi(page)
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/v1/predictions/*', async route => {
    const series = new URL(route.request().url()).pathname.split('/').at(-1)
    await route.fulfill({ json: weeklyForecast(series === '201' ? 2 : 1) })
  })
  await page.goto('/prediction?herb=1')
  await expect(page.getByRole('heading', { name: '周度价格预测' })).toBeVisible()
  await expect(page.getByText('中药材天地网', { exact: true })).toBeVisible()
  await expect(page.getByText('该模型暂未提供预测区间。')).toBeVisible()
  await expect(page.getByRole('region', { name: '预测数据明细' })).toContainText('100.12')
  await expect(page.getByRole('img', { name: '周度历史与预测价格图' }).locator('canvas')).toBeVisible()
  await expect(page.getByText('模型误差高于最近值基线，请同时参考基线结果。')).toBeVisible()
  for (const width of [320, 375, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
  await page.getByLabel('选择药材').selectOption('2')
  await expect(page).toHaveURL(/herb=2/u)
  await expect(page.getByText('已过期 · 等待数据更新')).toBeVisible()
  await expect(page.getByText('基于旧数据的推算，目标日期已过；等待数据更新后生成新预测。')).toBeVisible()
  await expect(page.getByText('黄芪 · 安国药市')).toBeVisible()
  await expect(page.getByRole('link', { name: '查看历史价格' })).toHaveAttribute('href', '/prices?herb=2&series=201')
  expect(errors).toEqual([])
})

test('用户可以切换药材、查看月均价格并进入同条件明细', async ({ page }) => {
  const requests = await mockPublicApi(page)

  await page.goto('/')
  await expect(page.getByRole('heading', { name: '党参 · 核心指标' })).toBeVisible()
  await expect(
    page.locator('[data-testid="price-metric"]').filter({ hasText: '近7日涨跌' }).getByText('暂无数据'),
  ).toBeVisible()
  await expect(
    page.locator('[data-testid="price-metric"]').filter({ hasText: '近30日涨跌' }).getByText('暂无数据'),
  ).toBeVisible()
  await expectVisibleLabelsAreChinese(page)
  await page.getByLabel('选择药材').selectOption('2')
  await expect(page.getByText('黄芪 · 核心指标')).toBeVisible()
  await expect.poll(() => requests.some((request) => (
    request.pathname === '/api/v1/dashboard' && request.query.herb_id === '2'
  ))).toBe(true)

  await page.getByRole('link', { name: '历史价格', exact: true }).click()
  await expect(page.getByRole('heading', { name: '历史价格' })).toBeVisible()
  await page.getByLabel('选择市场').selectOption('10')
  await page.getByLabel('选择产地').selectOption('30')
  await page.getByLabel('选择规格').selectOption('50')
  await expect(page.getByText('实际报价日期 2026年3月1日')).toBeVisible()

  await page.getByRole('button', { name: '月度' }).click()
  await expect(page.getByText('月均价格', { exact: true })).toBeVisible()
  await expectVisibleLabelsAreChinese(page)
  await expect.poll(() => requests.some((request) => (
    request.pathname === '/api/v1/prices/trend'
    && request.query.series_id === '101'
    && request.query.granularity === 'month'
  ))).toBe(true)

  await page.getByLabel('开始日期').fill('2026-01-01')
  await page.getByLabel('结束日期').fill('2026-03-31')
  await page.getByLabel('结束日期').press('Tab')
  await expect(page).toHaveURL(/start_date=2026-01-01/u)
  await expect(page).toHaveURL(/end_date=2026-03-31/u)

  await page.getByRole('link', { name: '查看同条件数据明细' }).click()
  await expect(page.getByRole('heading', { name: '数据明细' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: '价格' })).toBeVisible()
  const exportLink = page.getByRole('link', { name: '导出当前数据' })
  await expect(exportLink).toHaveAttribute(
    'href',
    '/api/v1/exports/prices.csv?series_id=101&start_date=2026-01-01&end_date=2026-03-31',
  )
  await expect.poll(() => requests.some((request) => (
    request.pathname === '/api/v1/prices'
    && request.query.series_id === '101'
    && request.query.page === '1'
    && request.query.page_size === '50'
  ))).toBe(true)
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    exportLink.click(),
  ])
  expect(download.suggestedFilename()).toBe('herb-prices.csv')
  const downloadPath = await download.path()
  expect(downloadPath).not.toBeNull()
  expect(await readFile(downloadPath as string, 'utf8')).toBe(
    '\uFEFF日期,药材,市场,产地,规格,价格,价格单位\r\n2026-03-01,党参,亳州市场,甘肃,统货,100.00,元\r\n',
  )
  expect(
    requests.filter((request) => request.pathname === '/api/v1/exports/prices.csv').map((request) => request.query),
  ).toEqual([{ series_id: '101', start_date: '2026-01-01', end_date: '2026-03-31' }])

  await page.getByRole('button', { name: '下一页' }).click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  await expect(page).toHaveURL(/page=2/u)
  await expect.poll(() => requests.some((request) => (
    request.pathname === '/api/v1/prices'
    && request.query.series_id === '101'
    && request.query.start_date === '2026-01-01'
    && request.query.end_date === '2026-03-31'
    && request.query.page === '2'
  ))).toBe(true)
  await expectVisibleLabelsAreChinese(page)
})

test('首页报价标明口径并打开同一条价格序列', async ({ page }) => {
  const requests = await mockPublicApi(page)
  await page.goto('/')
  await page.locator('.herb-pass.next').waitFor()
  const stage = (await page.locator('.card-stage').boundingBox())!
  await page.mouse.click(stage.x + stage.width - 25, stage.y + stage.height / 2)
  await expect(page.getByLabel('选择药材')).toHaveValue('2')
  const card = page.getByRole('link', { name: '黄芪，查看行情' })
  await expect(page.locator('.herb-pass.current')).toContainText('亳州市场 · 甘肃 · 统货')
  await card.click()
  await expect(page.getByLabel('选择药材')).toHaveValue('2')
  await expect(page.getByLabel('选择市场')).toHaveValue('10')
  await expect(page.getByLabel('选择产地')).toHaveValue('30')
  await expect(page.getByLabel('选择规格')).toHaveValue('50')
  await page.getByRole('button', { name: '月度' }).click()
  await expect.poll(() => requests.some(request => (
    request.pathname === '/api/v1/prices/trend'
    && request.query.series_id === '201' && request.query.granularity === 'month'
  ))).toBe(true)
  await page.getByRole('link', { name: '查看同条件数据明细' }).click()
  await expect.poll(() => requests.some(request => (
    request.pathname === '/api/v1/prices' && request.query.series_id === '201'
  ))).toBe(true)
})

test('按药材名搜索并在历史价格页切换到另一味药材的走势', async ({ page }) => {
  const requests = await mockPublicApi(page)
  await page.goto('/prices?herb=1&market=10&origin=30&specification=50')
  await expect(page.getByLabel('选择药材')).toHaveValue('1')
  await page.getByRole('button', { name: '搜索药材' }).click()
  const dialog = page.getByRole('dialog', { name: '搜索药材' })
  const input = dialog.getByRole('searchbox')
  await expect(input).toBeFocused()
  await input.fill('不存在的药材')
  await expect(dialog.getByText('未找到匹配的药材')).toBeVisible()
  await input.fill('芪')
  await expect(dialog.getByRole('link')).toHaveCount(1)
  await input.press('Enter')
  await expect(dialog).toBeHidden()
  await expect(page.getByLabel('选择药材')).toHaveValue('2')
  await expect.poll(() => requests.some(request => (
    request.pathname === '/api/v1/prices/trend' && request.query.series_id === '201'
  ))).toBe(true)
})

test('拖拽和触屏横滑切换报价，同步下方指标且不误入详情', async ({ page }) => {
  await mockPublicApi(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  const card = page.locator('.herb-pass.current')
  await expect(card).toContainText('党参')
  const box = (await card.boundingBox())!
  const x = box.x + box.width / 2
  const y = box.y + box.height / 2
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x - 100, y, { steps: 6 })
  await page.mouse.up()
  await expect(page.getByRole('heading', { name: '黄芪 · 核心指标' })).toBeVisible()
  await expect(card).toContainText('黄芪')
  const client = await page.context().newCDPSession(page)
  await client.send('Emulation.setTouchEmulationEnabled', { enabled: true })
  await client.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] })
  for (const dx of [20, 50, 100]) {
    await client.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x + dx, y }] })
  }
  await client.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  await expect(card).toContainText('党参')
  await expect(page.getByLabel('选择药材')).toHaveValue('1')
  await expect(page.locator('.market-pulse h2').first()).toBeInViewport()
})

test('手机端从固定的全部药材入口找到目标药材', async ({ page }) => {
  const requests = await mockPublicApi(page)
  await page.setViewportSize({ width: 375, height: 800 })
  await page.goto('/')
  const dock = page.getByRole('navigation', { name: '药材快捷入口' })
  await expect(dock.locator('[aria-pressed]')).toHaveCount(9)
  await dock.getByRole('button', { name: '黄芪' }).click()
  await expect(page.getByLabel('选择药材')).toHaveValue('2')
  await dock.scrollIntoViewIfNeeded()
  const allHerbs = dock.getByRole('button', { name: '全部药材' })
  await expect(allHerbs).toBeInViewport({ ratio: 1 })
  await dock.getByRole('button', { name: '麦冬' }).focus()
  await expect(allHerbs).toBeInViewport({ ratio: 1 })
  await allHerbs.click()

  const catalog = page.getByRole('dialog', { name: '全部药材' })
  const input = catalog.getByRole('searchbox')
  await expect(input).toBeFocused()
  await expect(catalog.locator('.search-results button')).toHaveCount(9)
  await input.fill('芎')
  await catalog.getByRole('button', { name: '川芎' }).click()
  await expect(page.locator('.herb-pass.current')).toContainText('川芎')
  await page.locator('.primary-action').click()
  await expect(page.getByLabel('选择药材')).toHaveValue('9')
  await expect.poll(() => requests.some(request => (
    request.pathname === '/api/v1/prices/trend' && request.query.series_id === '901'
  ))).toBe(true)
})

test('首页显示所选药材的预测状态并带入预测页', async ({ page }) => {
  const requests = await mockPublicApi(page)
  await page.goto('/')
  await page.getByLabel('选择药材').selectOption('2')
  const predictionLink = page.locator('.secondary-action')
  await expect(predictionLink).toHaveAttribute('href', '/prediction?herb=2')
  await predictionLink.click()
  await expect(page.getByLabel('选择药材')).toHaveValue('2')
  await expect(page.getByRole('heading', { name: '预测模型正在准备中' })).toBeVisible()
  await expect(page.getByRole('link', { name: '查看历史价格' })).toHaveAttribute('href', '/prices?herb=2&series=201')
  expect(requests.some(request => request.pathname === '/api/v1/predictions/201')).toBe(true)
})

test('同产地同规格仅一个市场系列时不请求多市场趋势', async ({ page }) => {
  const requests = await mockPublicApi(page, { emptyComparison: true, singleMarket: true })

  await page.goto('/comparison?herb=1&origin=30&specification=50')
  await expect(page.getByRole('heading', { level: 1, name: '市场对比' })).toBeVisible()
  await expect(page.getByText('暂无同规格跨市场数据', { exact: true })).toBeVisible()
  await expect(page.getByText('暂无同规格跨市场趋势数据', { exact: true })).toBeVisible()
  await expect.poll(() => requests.some((request) => (
    request.pathname === '/api/v1/prices/market-comparison'
  ))).toBe(true)
  expect(requests.filter((request) => request.pathname === '/api/v1/prices/trend')).toEqual([])
})

test('无共同日期时展示真实空态且预测未启用时不展示虚假结果', async ({ page }) => {
  await mockPublicApi(page, { emptyComparison: true })

  await page.goto('/comparison?herb=1&origin=30&specification=50')
  await expect(page.getByRole('heading', { level: 1, name: '市场对比' })).toBeVisible()
  await expect(page.getByText('暂无同规格跨市场数据', { exact: true })).toBeVisible()
  await expect(page.getByText('当前筛选下暂无法形成可比市场')).toBeVisible()
  await expect(page.getByText('NO_COMMON_DATE')).toHaveCount(0)
  await expectVisibleLabelsAreChinese(page)

  await page.getByRole('link', { name: '价格预测', exact: true }).click()
  await expect(page.getByRole('heading', { name: '价格预测' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '预测模型正在准备中' })).toBeVisible()
  await expect(page.getByText('结果发布后，可按日期查看该药材的预测价格；预测区间以模型实际提供为准。')).toBeVisible()
  await expect(page.getByLabel('预测价格读屏明细')).toHaveCount(0)
  await expectVisibleLabelsAreChinese(page)
})

test('手机宽度下五个公开页面都没有页面级横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await mockPublicApi(page)
  const pages = [
    { path: '/', heading: '中药材行情，一站看清。' },
    { path: '/prices?herb=1&market=10&origin=30&specification=50', heading: '历史价格' },
    { path: '/comparison?herb=1&origin=30&specification=50', heading: '市场对比' },
    { path: '/data?herb=1&market=10&origin=30&specification=50', heading: '数据明细' },
    { path: '/prediction?herb=1', heading: '价格预测' },
  ]

  for (const current of pages) {
    await page.goto(current.path)
    await page.waitForLoadState('networkidle')
    await expect(page.getByRole('heading', { level: 1, name: current.heading })).toBeVisible()
    const overflow = await page.evaluate(() => ({
      body: document.body.scrollWidth - document.body.clientWidth,
      document: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    }))
    expect(overflow, current.path).toEqual({ body: 0, document: 0 })
  }
})
