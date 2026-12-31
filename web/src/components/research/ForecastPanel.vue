<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import TrendChart from './TrendChart.vue'
import { gates, groups, pct, type Gate, type Series } from './lab'

const props = defineProps<{item:Series; month:string}>()
const route = useRoute()
const gate = ref<Gate>('both')
const base = computed(()=>props.item.history.at(-1)!.price)
const forecasts = computed(()=>props.item.forecasts.filter(f=>f.model===gate.value).sort((a,b)=>a.h-b.h))
</script>

<template>
<div class="forecast-grid">
  <section class="box">
    <div class="row between">
      <h2>{{item.herb}} · 月均价</h2>
      <span class="pill">{{groups[item.group]}}</span>
    </div>
    <div><small>{{month}} 起点价</small><strong class="big">{{base.toFixed(2)}} <small>元</small></strong></div>
    <TrendChart :months="item.history.map(r=>r.month)" :values="item.history.map(r=>r.price)" label="实际月均价" unit="元" />
    <div class="row between">
      <small>最近 {{item.history.length}} 个完整月 · 重量单位未核实</small>
      <a :href="'/prices?herb='+item.herb_id+'&series='+item.series_id">查看日价 →</a>
    </div>
  </section>
  <section class="box forecast">
    <div class="row between">
      <h2>两阶段预测</h2>
      <select v-model="gate" aria-label="判别方案">
        <option v-for="(name,id) in gates" :key="id" :value="id">{{name}}</option>
      </select>
    </div>
    <article v-for="f in forecasts" :key="f.target">
      <div class="row between">
        <b>{{f.target}} · 第 {{f.h}} 个月</b>
        <span class="pill">{{f.actual==null?'待验证':'已验证'}}</span>
      </div>
      <div class="row">
        <strong class="big">{{f.price.toFixed(2)}} <small>元</small></strong>
        <span :class="f.price>base?'rise':'fall'">{{f.price===base?'与起点持平':pct(f.price,base)}}</span>
      </div>
      <p>① 变价分数 {{f.score.toFixed(3)}}　{{f.score>=0.5?'变价':'持平'}}</p>
      <p>② {{f.score>=0.5?'采用 LSTM 变价估值':'沿用起点价，跳过变价估值'}}</p>
      <p v-if="f.actual!=null">实价 {{f.actual.toFixed(2)}} 元 · 绝对误差 {{Math.abs(f.price-f.actual).toFixed(2)}} 元</p>
    </article>
    <RouterLink :to="{query:{...route.query,tab:'compare',group:item.group}}">查看{{groups[item.group]}}的历史模型对比 →</RouterLink>
  </section>
</div>
<p class="sub">第一阶段用逻辑回归判断是否变价，分数达到 0.5 时才采用第二阶段的 LSTM 估值。分数未经概率校准。封存时第 1 个月已开始，仅展示当时尚未开始的目标月。目标月结束且日价完整后核验。</p>
</template>
