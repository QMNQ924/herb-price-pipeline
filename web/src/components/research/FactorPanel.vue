<script setup lang="ts">
import { computed } from 'vue'
import { signed, type Lab } from './lab'
const props = defineProps<{data:Lab}>()
const labels:Record<string,string> = {own:'自身价格与季节',industry:'行业指数',quotes:'跨站报价',weather:'产区天气',policy:'政策信号',
  legacy:'原始因素',expanded:'扩展因素',minus_policy:'移除政策',minus_weather:'移除天气',minus_area:'移除面积'}
const factors=computed(()=>props.data.factors.slice().sort((a,b)=>b.delta_mae_pp-a.delta_mae_pp))
const top=computed(()=>factors.value[0])
const expanded=computed(()=>props.data.context.find(x=>x.setting==='expanded')!)
</script>

<template>
<section class="box">
  <div class="row between">
    <h2>特征重要性 · 随机森林</h2>
    <span class="pill">训练 {{top.train}} 条　测试 {{top.test}} 条</span>
  </div>
  <p>将每组特征按月循环错位，观察次月对数价格变化的平均绝对误差（MAE）增加多少。原始 MAE 为 {{top.base_mae_pp.toFixed(3)}} 个百分点。</p>
  <div class="effects">
    <div v-for="r of factors" :key="r.group" class="effect">
      <span>{{labels[r.group]}}</span>
      <div class="track"><div :style="{width:100*r.delta_mae_pp/top.delta_mae_pp+'%'}"></div></div>
      <b>{{signed(r.delta_mae_pp,3)}}</b>
      <small>范围 {{signed(r.min_delta,4)}} 至 {{signed(r.max_delta,4)}}</small>
    </div>
  </div>
  <p class="sub">单位为百分点。平均增量越大，说明模型越依赖该组信息。范围表示不同错位月份下的最小值和最大值。这里衡量随机森林的依赖程度，不能解释为 LSTM 权重或因果效应。</p>
</section>
<section class="box">
  <div class="row between"><h2>扩展产区因素 · 移除特征后重新训练</h2><span class="pill">{{expanded.test_n}} 条测试样本</span></div>
  <p>在 {{data.coverage.total}} 味药材中，天气覆盖 {{data.coverage.weather}} 味，政策覆盖 {{data.coverage.policy}} 味，种植面积覆盖 {{data.coverage.area}} 味。</p>
  <div class="scroll"><table>
    <thead><tr><th>输入方案</th><th>特征数</th><th>MAE ↓</th><th>RMSE ↓</th><th>相对扩展方案的 MAE 差值</th></tr></thead>
    <tbody><tr v-for="r in data.context" :key="r.setting" :class="{selected:r===expanded}">
      <td>{{labels[r.setting]}}</td><td>{{r.features}}</td><td>{{r.mae_pp.toFixed(4)}}</td><td>{{r.rmse_pp.toFixed(4)}}</td>
      <td>{{r===expanded?'基准':signed(r.mae_pp-expanded.mae_pp,4)}}</td>
    </tr></tbody>
  </table></div>
  <small>测试起点 {{expanded.first_test_origin}} 至 {{expanded.last_test_origin}}。误差单位为百分点。本表重新拟合各方案，和上面的错位实验分开解读。</small>
</section>
</template>
