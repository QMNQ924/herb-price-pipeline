<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { initChart, type MarketChart } from '../lib/echarts'
import { apiClient } from '../api/client'
import '../styles/studio.css'

const labels: Record<string,string> = {last_value:'最近值', arima:'ARIMA', xgboost:'XGBoost', lstm_univariate:'单变量 LSTM',lstm_multivariate:'多品种 LSTM',lstm_peer_ablation:'零通道对照'}
type Item = {code:string;herb:string;market:string;origin:string;specification:string;series_id:number;herb_id:number}
type Row = {code:string;horizon:number;month:string;target:string;forecast:Record<string,number>;metrics:{model:string;mae:number;rmse:number;r2:number|null;mape_pct:number;direction_accuracy_pct:number;n:number}[];history:({target_month:string;actual:number}&Record<string,number|string>)[]}
interface Research {
  evaluation?:{model:string;code:string;horizon:number;count:number;mae:number}[]
  monthly:Row[]; mapping:Item[];version:string;as_of:string;created:string;month:string
  exploration:{n:number;importance:Record<string,number>;variance:number;points:{code:string;x:number;y:number;flag:boolean}[]}|null
}
const data=ref<Research>(),error=ref(''),code=ref(''),h=ref(1),model=ref('lstm_multivariate')
const unlisted=ref(false)
const chartElement=ref<HTMLDivElement>()
let chart:MarketChart|undefined
const active=computed(()=>data.value?.monthly.find(r=>r.code===code.value&&r.horizon===h.value))
const choices=computed(()=>data.value?.mapping.filter(i=>data.value?.monthly.some(r=>r.code===i.code))??[])
const name=(id:string)=>data.value?.mapping.find(i=>i.code===id)?.herb??''
const fmt=(v:number|null)=>v==null?'—':v.toFixed(2)
const exploration=computed(()=>data.value?.exploration)
const scored=computed(()=>data.value?.evaluation?.filter(r=>r.code===code.value&&r.horizon===h.value)??[])
const bounds=computed(()=>Math.max(1,...(exploration.value?.points.flatMap(p=>[Math.abs(p.x),Math.abs(p.y)])??[])))
async function load(){
  error.value=''
  try{
    const r=(await apiClient.get<Research>('/research')).data
    if(!r.monthly?.length)throw Error()
    data.value=r
    const params=new URLSearchParams(location.search)
    const match=choices.value.find(i=>params.has('series')?i.series_id===Number(params.get('series')):i.herb_id===Number(params.get('herb')))
    unlisted.value=!match && (params.has('series')||params.has('herb'))
    code.value=match?.code??r.monthly[0].code
  }catch{error.value='月度研究尚未发布，或当前品规与分析批次不一致。'}
}
watch([active,model,chartElement],()=>{
  if(!active.value||!chartElement.value)return
  chart??=initChart(chartElement.value)
  const rows=active.value.history
  chart.setOption({
    tooltip:{trigger:'axis',valueFormatter:(v:number)=>Number(v).toFixed(2)+' 元'},
    legend:{top:4},grid:{top:58,bottom:38,left:54,right:28},
    xAxis:{type:'category',data:rows.map(r=>r.target_month)},
    yAxis:{type:'value',scale:true},
    series:[{name:'实际月均价',type:'line',color:'#147265',data:rows.map(r=>r.actual)},
      {name:labels[model.value],type:'line',color:'#1671d4',lineStyle:{type:'dashed'},data:rows.map(r=>r[model.value])}]
  },true)
},{flush:'post'})
const resize=()=>chart?.resize()
onMounted(()=>{void load();window.addEventListener('resize',resize)})
onBeforeUnmount(()=>{window.removeEventListener('resize',resize);chart?.dispose()})
</script>

<template>
<section class="studio">
  <h2>六模型回测与多维异常筛查</h2>
  <div v-if="error" class="notice">{{error}} <button @click="load">重试</button></div>
  <p v-else-if="!active">正在加载月度预测与历史实验…</p>
  <template v-if="active&&data">
    <p v-if="unlisted" class="notice">所选药材或品规不在经典回测中，下方展示经典批次可用的其他品规。</p>
    <div class="fields">
      <label>研究品规<select v-model="code"><option v-for="i in choices" :key="i.code" :value="i.code">{{i.herb}} · {{i.market}} · {{i.origin}} · {{i.specification}}</option></select></label>
      <label>预测步长<select v-model.number="h"><option :value="1">第 1 个月</option><option :value="3">第 3 个月</option></select></label>
    </div>
    <section class="box">
      <div class="row between"><h2>{{active.target}} 月均价推算</h2><span class="pill">输入截至 {{active.month}}</span></div>
      <div class="group">
        <div v-for="(v,k) in active.forecast" :key="k" class="metric" :class="{accent:k==='lstm_multivariate'}">
          <small>{{labels[k]}}</small><b>{{fmt(v)}} 元</b>
        </div>
      </div>
      <p class="sub">报价截至 {{data.as_of}}，生成于 {{new Date(data.created).toLocaleDateString()}}。LSTM 使用最近 12 个完整月和 {{data.version}} 批次的冻结权重。ARIMA 与 XGBoost 按已选参数重新拟合。目标月可能已经开始，结果仅供研究。重量单位尚未核实。</p>
    </section>
    <section class="box">
      <div class="row between"><h2>历史回测 · 第 {{h}} 个月</h2>
        <select v-model="model" aria-label="图表模型"><option v-for="(v,k) in labels" :key="k" :value="k">{{v}}</option></select>
      </div>
      <div class="plot" ref="chartElement" role="img" aria-label="测试集实际月均价与预测值对比"></div>
      <div class="scroll">
        <table><thead><tr><th>模型</th><th>样本</th><th>MAE ↓</th><th>RMSE ↓</th><th>MAPE ↓</th><th>方向准确率 ↑</th><th>R²</th></tr></thead>
        <tbody><tr v-for="r in active.metrics" :key="r.model" :class="{selected:model===r.model}">
          <td><button @click="model=r.model">{{labels[r.model]}}</button></td><td>{{r.n}}</td><td>{{fmt(r.mae)}}</td><td>{{fmt(r.rmse)}}</td><td>{{fmt(r.mape_pct)}}%</td><td>{{fmt(r.direction_accuracy_pct)}}%</td><td>{{fmt(r.r2)}}</td>
        </tr></tbody></table>
      </div>
      <small>六种设置采用相同步长和测试月份。零通道对照将关联品种输入置零。实值恒定时 R² 留空。回测误差不能代表新预测的准确度。</small>
      <details><summary>逐月查看实际值和预测值</summary>
        <div class="scroll"><table><thead><tr><th>目标月</th><th>实际均价</th><th v-for="(v,k) in labels" :key="k">{{v}}</th></tr></thead>
          <tbody><tr v-for="r in active.history" :key="r.target_month"><td>{{r.target_month}}</td><td>{{fmt(r.actual)}}</td><td v-for="(_,k) in labels" :key="k">{{fmt(Number(r[k]))}}</td></tr></tbody>
        </table></div>
      </details>
    </section>
    <section class="box">
      <h2>发布后跟踪</h2>
      <p v-if="!scored.length" class="sub">尚无可复核的完整目标月。仅统计目标月开始之前已发布的预测，每个模型按首次记录计算。</p>
      <div v-else class="group"><div v-for="r in scored" :key="r.model" class="metric"><small>{{labels[r.model]}} · {{r.count}} 个月</small><b>{{fmt(r.mae)}} 元</b><small>平均绝对误差</small></div></div>
    </section>
    <section class="box" v-if="exploration">
      <h2>全部主品规 · 波动特征分析</h2>
      <div class="columns">
        <div>
          <b>随机森林特征重要性</b>
          <div v-for="(v,k) in exploration.importance" :key="k" class="bar"><span>{{k}}</span><meter :value="v" min="0" max="1"></meter><span>{{fmt(v*100)}}%</span></div>
          <p class="sub">用 {{exploration.n}} 个历史品规月份拟合下月涨跌幅。重要性表示特征对树节点分裂的贡献，无法证明因果关系。</p>
        </div>
        <div>
          <b>{{data.month}} 多维异常筛查</b>
          <svg viewBox="0 0 360 212" aria-label="主成分投影，橙色表示孤立森林标记的异常候选" role="img">
            <path d="M10 105H350 M180 6V205" stroke="#cdd8e5"/>
            <circle v-for="p in exploration.points" :key="p.code" :cx="180+p.x*93/bounds" :cy="105-p.y*93/bounds" r="5" :fill="p.flag?'#cf641f':'#1378ca'" opacity=".75"><title>{{name(p.code)}} · {{p.flag?'候选异常':'常规'}}</title></circle>
          </svg>
          <p>异常候选 · {{exploration.points.filter(p=>p.flag).map(p=>name(p.code)).join('、')||'无'}}</p>
          <small>孤立森林按历史样本的 5% 设置阈值。横纵轴为前两个主成分，合计解释 {{fmt(exploration.variance*100)}}% 的方差。</small>
        </div>
      </div>
    </section>
  </template>
</section>
</template>
<style scoped>
.plot {height:300px;width:100%}
.columns {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:32px}
.bar {display:grid;grid-template-columns:70px 1fr 58px;gap:10px;align-items:center;margin:16px 0}
meter {width:100%}
svg {display:block;width:100%;max-height:240px;background:#f7fafc;margin:14px 0}
</style>
