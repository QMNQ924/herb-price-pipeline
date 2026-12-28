import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

export const routes = [
  {
    path: '/anomalies',
    name: 'anomalies',
    component: () => import('./views/AnomaliesView.vue'),
    meta: { title: '异动检测' },
  },
  {
    path: '/',
    name: 'dashboard',
    component: () => import('./views/DashboardView.vue'),
    meta: { title: '行情总览' },
  },
  {
    path: '/prices',
    name: 'prices',
    component: () => import('./views/PricesView.vue'),
    meta: { title: '历史价格' },
  },
  {
    path: '/comparison',
    name: 'comparison',
    component: () => import('./views/ComparisonView.vue'),
    meta: { title: '市场对比' },
  },
  {
    path: '/source-comparison',
    name: 'source-comparison',
    component: () => import('./views/SourceComparisonView.vue'),
    meta: { title: '跨站报价对照' },
  },
  {
    path: '/data',
    name: 'data',
    component: () => import('./views/DataView.vue'),
    meta: { title: '数据明细' },
  },
  {
    path: '/prediction',
    name: 'prediction',
    component: () => import('./views/PredictionView.vue'),
    meta: { title: '价格预测' },
  },
] satisfies RouteRecordRaw[]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.afterEach((route, _from, failure) => {
  if (!failure && typeof route.meta.title === 'string') {
    document.title = `${route.meta.title} - 中药材价格行情`
  }
})

export default router
