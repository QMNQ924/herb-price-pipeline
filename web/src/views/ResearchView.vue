<script setup lang="ts">
import { computed, defineAsyncComponent, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { apiClient } from '../api/client'
import ForecastPanel from '../components/research/ForecastPanel.vue'
import IndustryPanel from '../components/research/IndustryPanel.vue'
import FactorPanel from '../components/research/FactorPanel.vue'
import ComparisonPanel from '../components/research/ComparisonPanel.vue'
import type { Lab } from '../components/research/lab'
import '../styles/studio.css'
import '../styles/research.css'

const ClassicResearch = defineAsyncComponent(() => import('./ClassicResearch.vue'))
const tabs = {forecast:'两阶段预测',index:'行业指数',factors:'特征重要性',compare:'模型对比',classic:'经典回测'}
const route = useRoute()
const router = useRouter()
const tab = computed(() => Object.hasOwn(tabs,String(route.query.tab)) ? route.query.tab : 'forecast')
const lab = shallowRef<Lab>()
const error = ref(false)
const loading = ref(false)
const selected = computed(() => {
  const rows = lab.value?.series
  if (route.query.series != null) return rows?.find(s=>s.series_id===Number(route.query.series))
  if (route.query.herb != null) return rows?.find(s=>s.herb_id===Number(route.query.herb))
  return rows?.[0]
})
const comparisonGroup = computed(() => {
  const {series,herb,group}=route.query
  if(series!=null || herb!=null) return selected.value?.group ?? 'core'
  return group==='transfer'?'transfer':'core'
})
function select(event:Event) {
  const series = (event.target as HTMLSelectElement).value
  void router.replace({query:{...route.query, series, herb:undefined, group:undefined}})
}
async function load(){
  if(loading.value || lab.value || tab.value==='classic') return
  loading.value = true
  error.value = false
  try{
    const {data} = await apiClient.get<Lab>('/research/lab')
    if(!data?.series || !data.industry?.length || !data.comparison?.length || !data.factors?.length || !data.context?.length) throw Error()
    lab.value = data
  }catch{ error.value = true }
  finally{ loading.value = false }
}
watch(tab,load,{immediate:true})
</script>

<template>
<section class="studio research">
  <header class="row between">
    <h1>月度研究</h1>
    <div class="row">
      <a href="/prediction">周度预测</a>
      <a href="/mining">关联分析</a>
    </div>
  </header>
  <nav aria-label="月度研究栏目">
    <RouterLink v-for="(label,key) in tabs" :key="key" :to="{query:{...route.query,tab:key}}"
      :aria-current="tab===key?'page':undefined" :class="{current:tab===key}">{{label}}</RouterLink>
  </nav>
  <ClassicResearch v-if="tab==='classic'" />
  <div v-else-if="error" role="alert" class="notice">月度实验数据暂不可用，可切换至经典回测。 <button @click="load">重试</button></div>
  <p v-else-if="!lab" role="status">正在加载月度实验数据…</p>
  <template v-else-if="tab==='forecast'">
    <div class="row between">
      <label>研究品规 · {{lab.series.length}} 个
        <select :value="selected?.series_id ?? ''" aria-label="研究品规" @change="select">
          <option v-if="!selected" value="" disabled>请选择已纳入的品规</option>
          <option v-for="s in lab.series" :value="s.series_id" :key="s.code">{{s.herb}} · {{s.market}} · {{s.origin}} · {{s.specification}}</option>
        </select>
      </label>
      <p class="sub">输入截至 {{lab.month}}　·　{{lab.issued.slice(0,10)}} 封存</p>
    </div>
    <ForecastPanel v-if="selected" :item="selected" :month="lab.month" />
    <div v-else class="notice">该药材或品规未纳入当前可展示的两阶段预测，请从列表中另选。</div>
  </template>
  <IndustryPanel v-else-if="tab==='index'" :points="lab.industry" :month="lab.month" />
  <FactorPanel v-else-if="tab==='factors'" :data="lab" />
  <ComparisonPanel v-else :results="lab.comparison" :initial-group="comparisonGroup" />
</section>
</template>
