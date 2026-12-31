<script setup lang="ts">
import { computed, ref } from 'vue'
import { groups, signed, type Comparison, type Group } from './lab'
const props=defineProps<{results:Comparison[]; initialGroup:Group}>()
const group=ref<Group>(props.initialGroup)
const h=ref(1)
const period=ref('replay')
const fixed=computed(()=>period.value.startsWith('fixed'))
const matched=computed(()=>period.value.endsWith('matched'))
const metrics={mape:'MAPE ↓',da:'方向准确率 ↑',mae:'MAE ↓',rmse:'RMSE ↓'}
const metric=ref<keyof typeof metrics>('mape')
const remaining=computed(()=>(Object.keys(metrics) as (keyof typeof metrics)[]).filter(k=>k!==metric.value))
const names:Record<string,string>={
  both:'两阶段 · 日价 + 类别平衡',daily:'两阶段 · 仅加日价',balanced:'两阶段 · 仅加类别平衡',
  monthly:'两阶段 · 初版',soft:'两阶段 · 软加权',conditional:'仅变价估值',gate_only:'初版判别 + 完整 LSTM',
  full:'完整 LSTM',local:'自身特征 LSTM',last_value:'最近值',ridge:'岭回归',mean3:'近三月均价',seasonal:'去年同期',
  no_sources:'移除跨站报价',no_index:'移除行业指数',no_peers:'移除关联品种',
  frozen_arima:'ARIMA',frozen_xgboost:'XGBoost',frozen_lstm_univariate:'原单变量 LSTM',
  frozen_lstm_multivariate:'原多品种 LSTM',frozen_lstm_peer_ablation:'原零通道对照',
}
const study=computed(()=>props.results.filter(r=>r.group===group.value&&r.period===period.value))
const rows=computed(()=>study.value.filter(r=>r.h===h.value)
  .sort((a,b)=>(metric.value==='da'?-1:1)*(a[metric.value]-b[metric.value])))
const across=computed(()=>['both','full','last_value','frozen_arima','frozen_xgboost','frozen_lstm_univariate']
  .map(model=>study.value.filter(r=>r.model===model).sort((a,b)=>a.h-b.h)).filter(rs=>rs.length===3))
const peak=computed(()=>Math.max(...rows.value.map(r=>r[metric.value]),0.00001))
const primary=computed(()=>rows.value.find(r=>r.model==='both'))
const baseline=computed(()=>rows.value.find(r=>r.model==='last_value'))
function format(r:Comparison,key:keyof typeof metrics) {
  return r[key].toFixed(2)+(['da','mape'].includes(key)?'%':'')
}
</script>

<template>
<div class="fields">
  <label>样本组<select aria-label="样本组" v-model="group"><option v-for="(name,k) in groups" :key="k" :value="k">{{name}}</option></select></label>
  <label>预测步长<select aria-label="预测步长" v-model.number="h"><option v-for="n in 3" :key="n" :value="n">第 {{n}} 个月</option></select></label>
  <label>评估区间<select aria-label="评估区间" v-model="period">
    <option value="replay">滚动回测 · 至 2026-10</option>
    <option value="matched">滚动回测 · 相同目标月</option>
    <option value="fixed">固定参数 · 至 2026-10</option>
    <option value="fixed_matched">固定参数 · 相同目标月</option>
    <option value="november">单月复核 · 2026-11</option>
  </select></label>
  <label>排序指标<select aria-label="排序指标" v-model="metric"><option v-for="(name,k) in metrics" :key="k" :value="k">{{name}}</option></select></label>
</div>
<section class="box" v-if="primary && baseline">
  <div class="row between">
    <h2>两阶段 · 日价 + 类别平衡</h2>
    <span class="pill">历史样本 {{primary.n}} 条</span>
  </div>
  <div class="group">
    <div class="metric accent"><small>MAPE</small><b>{{format(primary,'mape')}}</b></div>
    <div class="metric"><small>方向准确率</small><b>{{format(primary,'da')}}</b></div>
    <div class="metric"><small>最近值 MAPE</small><b>{{format(baseline,'mape')}}</b></div>
    <div class="metric"><small>误差差值 · 百分点</small><b>{{signed(primary.mape-baseline.mape,3)}}</b></div>
  </div>
  <p v-if="primary.tp!=null">第一阶段识别出 {{primary.tp}} 次变价和 {{primary.tn}} 次持平，误报 {{primary.fp}} 次，漏报 {{primary.fn}} 次。</p>
  <p v-if="fixed">参数与标准化统计量固定在 2025-12。2026 年只更新各起点可见的输入和时间序列状态。该时段已在此前研究中使用。</p>
  <small>方向准确率区分涨、平、跌。误差差值为两阶段 MAPE 减最近值 MAPE，负值代表两阶段误差更低。留出组未参与模型拟合，与核心组共享历史时段。两组均为回顾性比较。</small>
</section>
<section v-if="across.length" class="box">
  <div class="row between"><h2>不同预测步长 · {{metrics[metric]}}</h2><small>每列为对应目标月的单月均价预测</small></div>
  <div class="scroll" tabindex="0" aria-label="跨步长指标表"><table>
    <thead><tr><th>方案</th><th v-for="r in across[0]" :key="r.h">第 {{r.h}} 个月 · {{r.n}} 条</th></tr></thead>
    <tbody><tr v-for="rs in across" :key="rs[0].model">
      <td>{{names[rs[0].model]}}</td>
      <td v-for="r in rs" :key="r.h" :class="{selected:r.h===h}">{{format(r,metric)}}</td>
    </tr></tbody>
  </table></div>
  <small v-if="matched">三个步长均使用 2026 年 4—10 月同一批品规和目标月，预测起点随步长变化。</small>
  <small v-else-if="period==='november'">仅含 2026 年 11 月的历史实价，单个月份不能代表长期表现。</small>
  <small v-else>三个步长的首个目标月依次为 2026 年 2、3、4 月。切换到“相同目标月”可控制月份构成差异。</small>
</section>
<section v-if="rows.length" class="box">
  <div class="row between"><h2>同样本对比 · {{rows.length}} 种方案</h2><small>按 {{metrics[metric]}} 排列，条长表示数值大小</small></div>
  <div class="scroll" tabindex="0" aria-label="模型指标表">
    <table>
      <thead><tr><th>方案</th><th>{{metrics[metric]}}</th>
        <th v-for="k in remaining" :key="k">{{metrics[k]}}</th>
        <th>R²</th><th>样本</th>
      </tr></thead>
      <tbody><tr v-for="r of rows" :key="r.model" :class="{selected:r.model==='both'}">
        <td>{{names[r.model]??r.model}}</td>
        <td><div class="rank"><div class="track"><div :style="{width:(100*r[metric]/peak)+'%'}"></div></div><b>{{format(r,metric)}}</b></div></td>
        <td v-for="key in remaining" :key="key">{{format(r,key)}}</td>
        <td>{{r.r2?.toFixed(3)??'—'}}</td><td>{{r.n}}</td>
      </tr></tbody>
    </table>
  </div>
  <small>仅列出该组、步长和区间内可比的方案。MAE、RMSE 沿用原始报价数值，重量单位未核实。品种间价格水平差异会影响 R²，跨品种建议优先看 MAPE。</small>
</section>
<div v-else class="notice">所选条件暂无可比结果。</div>
</template>
