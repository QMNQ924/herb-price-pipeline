<script setup lang="ts">
import { computed, ref } from 'vue'
import { pct, type IndustryPoint } from './lab'
import TrendChart from './TrendChart.vue'
const props=defineProps<{points:IndustryPoint[]; month:string}>()
const span=ref(24)
const latest=computed(()=>props.points.at(-1)!)
const observations=computed(()=>new Map(props.points.map(p=>[p.as_of.slice(0,7),p])))
const months=computed(()=>{
  const result:string[]=[]
  const d = new Date(props.points[0].as_of.slice(0,7)+'-01T00:00:00Z')
  while(d.toISOString().slice(0,7)<=latest.value.as_of.slice(0,7)){
    result.push(d.toISOString().slice(0,7))
    d.setUTCMonth(d.getUTCMonth()+1)
  }
  return result.slice(-span.value)
})
const values=computed(()=>months.value.map(m=>observations.value.get(m)?.value??null))
function change(lag:number) {
  const key=months.value.at(-1-lag)
  const prev=key && observations.value.get(key)
  return prev?pct(latest.value.value,prev.value):'—'
}
</script>

<template>
<section class="box">
  <div class="row between">
    <h2>天地网综合 200 指数</h2>
    <select v-model.number="span" aria-label="指数区间"><option :value="24">近 24 个月</option><option :value="36">近 36 个月</option><option :value="0">全部月份</option></select>
  </div>
  <div class="group">
    <div class="metric accent"><small>归档最新值 · 点</small><b>{{latest.value.toFixed(2)}}</b></div>
    <div class="metric"><small>环比</small><b>{{change(1)}}</b></div>
    <div class="metric"><small>同比</small><b>{{change(12)}}</b></div>
    <div class="metric"><small>观测日</small><b>{{latest.as_of}}</b></div>
  </div>
  <TrendChart :months="months" :values="values" label="天地网综合 200 指数" unit="点"/>
  <div class="row between">
    <small>共归档 {{points.length}} 期月报 · 2020-09 缺报，曲线留空</small>
    <a :href="latest.url" target="_blank" rel="noopener noreferrer">{{latest.published}} 发布 · 查看原文 ↗</a>
  </div>
  <p class="sub">行业点位来自中药材天地网月报，与首页自编 30 日指数口径不同。模型按公开日期截断，只用起点月底前已发布的前两个月报告。{{month}} 月报在起点后发布，未用于本批预测。</p>
</section>
<details class="box">
  <summary>逐月查看观测日、发布日期和原文</summary>
  <div class="scroll"><table>
    <thead><tr><th>月份</th><th>点位</th><th>观测日</th><th>发布日期</th><th>来源</th></tr></thead>
    <tbody><tr v-for="m of months.slice().reverse()" :key="m">
      <td>{{m}}</td><td>{{observations.get(m)?.value.toFixed(2)??'缺报'}}</td>
      <td>{{observations.get(m)?.as_of??'—'}}</td><td>{{observations.get(m)?.published??'—'}}</td>
      <td><a v-if="observations.has(m)" :href="observations.get(m)?.url" target="_blank" rel="noopener noreferrer">原文 ↗</a></td>
    </tr></tbody>
  </table></div>
</details>
</template>
