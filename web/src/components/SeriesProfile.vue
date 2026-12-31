<script setup lang="ts">
import {ref} from 'vue'
import {apiClient} from '../api/client'
import '../styles/studio.css'

interface Profile {
  identity:{herb:string;market:string;origin:string;specification:string;source:string}
  comparison:{comparison_date:string;markets:{market_id:number;market_name:string;price:string}[]}
  seasonality:{month:string;mean_price:number;years:number}[]
  events:{date:string;change_percent:string}[]
  weekly:{points?:{target_date:string;predicted_price:string}[];forecast?:{weather_complete:boolean;is_stale:boolean}}
  monthly:{target:string;forecast:{lstm_multivariate:number;last_value:number}}[]
}
const props=defineProps<{seriesId:number}>()
const result=ref<Profile>()
const loading=ref(false),error=ref(false)
async function load(){
  if(result.value||loading.value)return
  loading.value=true
  error.value=false
  try{result.value=(await apiClient.get<Profile>('/profile/'+props.seriesId)).data}
  catch{error.value=true}
  finally{loading.value=false}
}
</script>
<template>
<details class="studio" @toggle="($event.target as HTMLDetailsElement).open && load()">
  <summary>品规详情 · 同日比价、季节规律、异动与预测</summary>
  <p v-if="loading">正在汇总该品规数据…</p>
  <p v-if="error">详情暂不可用。<button @click="load">重试</button></p>
  <section v-if="result" class="box">
    <h2>{{result.identity.herb}} · {{result.identity.market}} · {{result.identity.origin}} · {{result.identity.specification}}</h2>
    <p class="sub">以下内容以已入库的全部历史为准，不受上方查询日期限制。报价单位按来源显示为元。</p>
    <template v-if="result.comparison.markets.length">
      <b>{{result.comparison.comparison_date}} 同产地、同规格报价</b>
      <div class="group"><div class="metric" v-for="m in result.comparison.markets" :key="m.market_id"><small>{{m.market_name}}</small><b>{{Number(m.price).toFixed(2)}} 元</b></div></div>
    </template>
    <p v-else>暂无同日可比市场。</p>
    <template v-if="result.seasonality.length">
      <b>各自然月的历年月均价 · 元</b>
      <div class="season">
        <div v-for="s in result.seasonality" :key="s.month">
          <span>{{s.month}} 月</span><b>{{s.mean_price.toFixed(2)}}</b>
          <meter min="0" :max="Math.max(...result.seasonality.map(i=>i.mean_price))" :value="s.mean_price"></meter>
          <small>{{s.years}} 年</small>
        </div>
      </div>
      <small>只纳入每天都有报价的完整月份，各年份等权，历史均价会受到长期趋势影响。</small>
    </template>
    <b>最近 90 天 · {{result.events.length}} 次异动</b>
    <div v-if="result.events.length" class="row"><span v-for="e in result.events" :key="e.date" class="pill">{{e.date}} · {{e.change_percent}}%</span></div>
    <p v-for="r in result.weekly.points" :key="r.target_date">{{r.target_date}} 周预测 {{Number(r.predicted_price).toFixed(2)}} 元{{result.weekly.forecast?.is_stale?'（已过期）':''}}{{result.weekly.forecast?.weather_complete===false?' · 天气特征不完整':''}}</p>
    <p v-for="r in result.monthly" :key="r.target">{{r.target}} 多品种模型推算 {{r.forecast.lstm_multivariate.toFixed(2)}} 元 · 最近值基线 {{r.forecast.last_value.toFixed(2)}} 元</p>
    <a v-if="result.monthly.length" :href="'/research?tab=classic&series='+seriesId">查看该品规的六种模型与回测结果 →</a>
    <small v-else>该品规未纳入固定的八品规月度研究。</small>
  </section>
</details>
</template>
<style scoped>
summary{cursor:pointer;padding:16px 20px;background:#f2f7fd;color:#14578d;border-radius:12px;font-weight:600}
.season{display:grid;grid-template-columns:repeat(auto-fit,minmax(77px,1fr));gap:8px}
.season div{display:grid;gap:3px;text-align:center;border:1px solid #e6eaf1;border-radius:10px;padding:10px 4px}
meter{width:80%;margin:auto}
</style>
