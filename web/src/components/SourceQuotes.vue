<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { apiClient } from '../api/client'
import type { PriceTrend } from '../api/types'
import { formatPrice } from '../lib/format-price'
import PriceHistoryChart from './PriceHistoryChart.vue'

const props = defineProps<{ history?: boolean; currentHerb?: string }>()
type Series = { code:string; herb:string; market:string|null; origin:string; specification:string; frequency:string; unit:string|null }
type Quote = { date:string; price:string; partial:boolean }
const labels = { zyctd:'中药材天地网', kmzyw:'康美中药网', yt1998:'药通网' }
const route = useRoute()
const router = useRouter()
const source = computed<keyof typeof labels>({
  get: () => route.query.source === 'kmzyw' || route.query.source === 'yt1998' ? route.query.source : 'zyctd',
  set: (value: string) => { void router.replace({ query: { ...route.query, source:value==='zyctd'?undefined:value } }) },
})
const catalogue = ref<Series[]>([])
const herb = ref('')
const frequency = ref('daily')
const market = ref('')
const code = ref('')
const rows = ref<Quote[]>([])
const page = ref(1)
const start = ref('')
const end = ref('')
const loading = ref(false)
const error = ref('')
const retry = ref(0)
const herbs = computed(() => [...new Set(catalogue.value.map(x=>x.herb))].sort((a,b)=>a.localeCompare(b,'zh-CN')))
const choices = computed(() => catalogue.value.filter(x=>x.herb===herb.value && x.frequency===frequency.value))
const markets = computed(() => [...new Set(choices.value.map(x=>x.market||''))])
const specs = computed(() => choices.value.filter(x=>(x.market||'')===market.value))
const selected = computed(() => specs.value.find(x=>x.code===code.value))
const monthly = computed(() => frequency.value==='monthly')
const unit = computed(() => selected.value?.unit || '元')
const filtered = computed(() => rows.value.filter(x=>(!start.value||x.date>=start.value)&&(!end.value||x.date<=end.value)))
const visible = computed(() => [...filtered.value].reverse().slice((page.value-1)*30,page.value*30))
const trend = computed<PriceTrend>(() => ({
  points:filtered.value.map(x=>({...x,label:x.date})),currency:'CNY',display_unit:'元',
}))

watch([source,retry], async ([value],_,cleanup)=>{
  const request = new AbortController()
  cleanup(()=>request.abort())
  catalogue.value=[]; rows.value=[]; error.value=''; frequency.value='daily'
  loading.value=value!=='zyctd'
  if(value==='zyctd') return
  const previous = herb.value || props.currentHerb
  try {
    const response=await apiClient.get<Series[]>('/sources/'+value+'/catalog',{signal:request.signal})
    if(request.signal.aborted) return
    catalogue.value=response.data
    herb.value=previous && herbs.value.includes(previous) ? previous : herbs.value[0] || ''
    if(!herb.value) throw new Error()
  } catch {
    if(!request.signal.aborted){ error.value='来源目录暂不可用'; loading.value=false }
  }
},{immediate:true})

watch([herb,frequency,catalogue],()=>{ market.value=markets.value[0] || '' })
watch(specs,()=>{ code.value=specs.value[0]?.code || '' })
watch([code,source],async ([id,value],_,cleanup)=>{
  rows.value=[]; start.value=''; end.value=''
  if(!id || value==='zyctd' || !id.startsWith(value+'-')) return
  const request=new AbortController()
  cleanup(()=>request.abort())
  loading.value=true; error.value=''
  try {
    const response=await apiClient.get<{points:Quote[]}>('/sources/'+value+'/quotes/'+id,{signal:request.signal})
    if(!request.signal.aborted) rows.value=response.data.points
  } catch {
    if(!request.signal.aborted) error.value='该品规报价暂不可用'
  } finally {
    if(!request.signal.aborted) loading.value=false
  }
})
watch(filtered,()=>{page.value=1})

function download(){
  const s=selected.value
  if(!s) return
  const lines=[['数据来源','药材','市场','产地','规格','频率','日期','报价','单位','备注'],
    ...filtered.value.map(x=>[labels[source.value],s.herb,s.market||'未指定',s.origin,s.specification,
      monthly.value?'月度':'日度',x.date,x.price,unit.value,x.partial?'当月暂报':''])]
  const csv=lines.map(line=>line.map(x=>'"'+x.replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"').join(',')).join('\r\n')
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}))
  a.download=labels[source.value]+'-'+s.herb+'-'+s.specification+'.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
</script>

<template>
  <div class="source-bar">
    <label>数据来源
      <select v-model="source" aria-label="数据来源">
        <option v-for="(name,key) in labels" :key="key" :value="key">{{ name }}</option>
      </select>
    </label>
    <RouterLink class="comparison-link" to="/source-comparison">跨站报价对照</RouterLink>
    <template v-if="source!=='zyctd' && catalogue.length">
      <label>药材<select v-model="herb"><option v-for="h in herbs" :key="h">{{ h }}</option></select></label>
      <label v-if="source==='kmzyw'">报价频率<select v-model="frequency">
        <option value="daily">日度</option><option value="monthly">月度原报</option>
      </select></label>
      <label v-if="!monthly">市场<select v-model="market"><option v-for="m in markets" :key="m">{{ m }}</option></select></label>
      <label>产地与规格<select v-model="code"><option v-for="s in specs" :key="s.code" :value="s.code">{{ s.origin }} · {{ s.specification }}</option></select></label>
    </template>
  </div>
  <slot v-if="source==='zyctd'" />
  <p v-else-if="error" role="alert">{{ error }} <button @click="retry++">重新加载</button></p>
  <p v-else-if="loading" role="status">正在读取{{ labels[source] }}报价…</p>
  <p v-else-if="!selected" role="status">此来源暂无该组合的报价</p>
  <template v-else>
    <div class="source-bar">
      <label>开始日期<input v-model="start" :type="monthly?'month':'date'"></label>
      <label>结束日期<input v-model="end" :type="monthly?'month':'date'"></label>
      <button :disabled="!filtered.length" @click="download">导出当前数据</button>
    </div>
    <p v-if="start && end && start>end" role="alert">开始日期不能晚于结束日期</p>
    <p v-else-if="!filtered.length" role="status">当前范围暂无报价</p>
    <template v-else>
      <div class="quote-summary">
        <div>{{ labels[source] }} · {{ herb }} · {{ selected.origin }} {{ selected.specification }}
          <small>{{ monthly?'来源月度原报 · 未指定市场':market }} · {{ filtered.length }} 条{{ !selected.unit?' · 重量单位未核实':'' }}</small>
        </div>
        <div><strong>{{ formatPrice(filtered.at(-1)!.price) }} {{ unit }}</strong>
          <small>区间末次报价 {{ filtered.at(-1)!.date }}{{ filtered.at(-1)!.partial?'（当月暂报）':'' }}</small>
        </div>
      </div>
      <PriceHistoryChart v-if="history" :trend="trend" :granularity="monthly?'month':'day'" :source-unit="unit" :reported="monthly" />
      <div class="quotes-table">
        <table>
          <thead><tr><th>日期</th><th>药材</th><th>市场</th><th>产地</th><th>规格</th><th>报价（{{ unit }}）</th></tr></thead>
          <tbody><tr v-for="x in visible" :key="x.date"><td>{{ x.date }}{{ x.partial?'（暂报）':'' }}</td><td>{{ herb }}</td>
          <td>{{ selected.market||'未指定' }}</td><td>{{ selected.origin }}</td><td>{{ selected.specification }}</td><td>{{ formatPrice(x.price) }}</td></tr></tbody>
        </table>
      </div>
      <nav class="source-pages" aria-label="来源报价分页">
        <button :disabled="page===1" @click="page--">上一页</button>第 {{ page }} / {{ Math.ceil(filtered.length/30) }} 页
        <button :disabled="page*30>=filtered.length" @click="page++">下一页</button>
      </nav>
    </template>
  </template>
</template>

<style scoped>
.comparison-link{color:var(--color-primary-dark);font-size:.9rem;line-height:42px;font-weight:600;text-underline-offset:4px}
.source-bar,.quote-summary,.source-pages{display:flex;align-items:end;gap:16px;flex-wrap:wrap}
.source-bar,.quote-summary,.quotes-table{min-width:0;border:1px solid var(--color-line);border-radius:var(--radius-card);background:var(--color-surface);padding:18px}
label{display:grid;gap:7px;font-size:.875rem;color:var(--color-muted-strong);font-weight:600;flex:1 1 145px;min-width:0;max-width:270px}
select,input,button{min-width:0;max-width:100%;border:1px solid var(--color-line);border-radius:var(--radius-control);min-height:42px;background:white;padding:0 12px;color:var(--color-ink);font:inherit}
button{background:var(--color-primary-dark);color:white;cursor:pointer}button:disabled{opacity:.45;cursor:default}
.quote-summary{justify-content:space-between;align-items:center;background:#f3f8f4}
small{display:block;margin-top:6px;color:var(--color-muted-strong)}strong{font-size:1.45rem;color:var(--color-primary-dark)}
.quotes-table{overflow:auto;padding:0}table{border-collapse:collapse;width:100%;white-space:nowrap}
td,th{text-align:left;padding:13px 16px;border-bottom:1px solid var(--color-line)}th{background:#f3f8f4}
.source-pages{align-items:center;justify-content:center}
@media(max-width:560px){label{max-width:none;flex-basis:100%}select,input{width:100%}}
</style>
