<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { apiClient } from '../api/client'
import '../styles/studio.css'
interface Summary {
  day:string; n:number; index:number|null; up:number; down:number; flat:number; missing:number
  items:{herb:string;herb_id:number;series_id:number;price:number;change:number;market:string;origin:string;specification:string}[]
}
const overview=ref<Summary>()
onMounted(async()=>{
  try{
    const {data}=await apiClient.get<{summary:Summary}>('/research')
    if(data?.summary?.items?.length)overview.value=data.summary
  }catch{
    // The standalone public API may omit local research.
  }
})
</script>

<template>
  <section v-if="overview" class="studio breadth">
    <div class="row between"><h2>市场涨跌分布 · {{overview.day}}</h2>
      <div class="row"><a class="link" href="/research?tab=index">行业指数</a><a class="link" href="/research">月度研究</a><a class="link" href="/workspace">预警中心</a></div>
    </div>
    <div class="group">
      <div class="metric accent"><small>自编 30 日指数</small><b>{{overview.index?.toFixed(2)??'—'}}</b></div>
      <div class="metric"><small>较昨日上涨</small><b>{{overview.up}} 味</b></div>
      <div class="metric"><small>持平</small><b>{{overview.flat}} 味</b></div>
      <div class="metric"><small>较昨日下跌</small><b>{{overview.down}} 味</b></div>
    </div>
    <div class="tiles">
      <a v-for="r in overview.items" :key="r.series_id" :href="'/prices?herb='+r.herb_id+'&series='+r.series_id"
        :title="[r.market,r.origin,r.specification,r.price+' 元'].join(' · ')" :class="{rise:r.change>0,fall:r.change<0}">
        <b>{{r.herb}}</b><span>{{r.change>0?'+':''}}{{r.change.toFixed(2)}}%</span>
      </a>
    </div>
    <small>每味药材取一个主品规。指数以 30 天前为 100，等权平均 {{overview.n}} 个可比品规的价格比值。日涨跌缺报 {{overview.missing}} 味。</small>
  </section>
</template>
<style scoped>
.breadth {gap:16px}
.tiles {display:grid;grid-template-columns:repeat(auto-fit,minmax(102px,1fr));gap:6px}
.tiles a {display:grid;padding:10px;text-align:center;border-radius:8px;background:#f2f5f8;color:#435366;text-decoration:none}
.tiles a:hover {box-shadow:inset 0 0 0 2px #2174be}
.tiles .rise {background:#d9eee2;color:#22634a}
.tiles .fall {background:#dfebff;color:#184f89}
.tiles span {font-size:12px;font-variant-numeric:tabular-nums}
@media(max-width:460px){.tiles{grid-template-columns:repeat(3,minmax(0,1fr))}}
</style>
