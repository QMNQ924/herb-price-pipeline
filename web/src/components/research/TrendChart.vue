<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { initChart, type MarketChart } from '../../lib/echarts'

const props = defineProps<{months:string[]; values:(number|null)[]; label:string; unit:string}>()
const el = ref<HTMLDivElement>()
let chart:MarketChart|undefined
let observer:ResizeObserver|undefined
function draw(){
  chart?.setOption({
    animationDuration:300,
    grid:{top:18,bottom:8,left:8,right:26,containLabel:true},
    tooltip:{trigger:'axis',confine:true,valueFormatter:(v:number|null)=>v==null?'缺报':Number(v).toFixed(2)+' '+props.unit},
    xAxis:{type:'category',data:props.months,boundaryGap:false,axisTick:{show:false},
      axisLine:{lineStyle:{color:'#dce6e1'}},axisLabel:{hideOverlap:true,color:'#63756d',margin:14}},
    yAxis:{type:'value',scale:true,splitNumber:4,axisLabel:{color:'#63756d'},splitLine:{lineStyle:{color:'#edf1ef'}}},
    series:[{type:'line',name:props.label,data:props.values,connectNulls:false,
      color:'#21644e',symbol:'circle',symbolSize:6,showSymbol:props.months.length<25,
      lineStyle:{width:2.5},areaStyle:{color:{type:'linear',x:0,y:0,x2:0,y2:1,
        colorStops:[{offset:0,color:'#badfcb'},{offset:1,color:'rgba(228,242,234,0.1)'}]}}}],
  },true)
}
watch(()=>[props.months,props.values],draw,{flush:'post'})
onMounted(()=>{
  chart=initChart(el.value!)
  draw()
  if(typeof ResizeObserver!=='undefined'){
    observer=new ResizeObserver(()=>chart?.resize())
    observer.observe(el.value!)
  }
})
onBeforeUnmount(()=>{observer?.disconnect();chart?.dispose()})
</script>

<template>
  <div ref="el" style="height:244px;width:100%" role="img" :aria-label="label+'趋势，单位为'+unit"></div>
</template>
