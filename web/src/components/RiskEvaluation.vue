<script setup lang="ts">
import { computed, ref } from 'vue'
import { breakdown, downloadReport, evaluate, method, policy, reviewMethod, samePrice, type ReportRow } from '../lib/anomaly-report'

const props = defineProps<{rows:ReportRow[];scope:string;reviews?:boolean}>()
const stats = computed(()=>evaluate(props.rows))
const table = computed(()=>breakdown(props.rows,!!props.reviews))
const failure = ref('')
function save(format:'html'|'csv') {
  failure.value=''
  try { downloadReport(props.rows,props.scope,!!props.reviews,format) }
  catch { failure.value='导出失败，请检查浏览器下载权限后重试。' }
}
</script>

<template>
  <section class="assessment" aria-label="异动效果评价">
    <div class="toolbar">
      <h2>效果评价</h2>
      <div class="actions">
        <button data-export="html" @click="save('html')">导出报告 · HTML</button>
        <button data-export="csv" :disabled="!rows.length" @click="save('csv')">明细 CSV</button>
      </div>
    </div>
    <p v-if="failure" role="alert">{{ failure }}</p>
    <p>{{ scope }}</p>
    <div class="indicators">
      <div><span>统计异动</span><strong>{{ stats.total }} 条</strong></div>
      <div><span>第 7 天延续率</span><strong>{{ stats.persistence }}</strong>
        <small>{{ stats.observed ? stats.retained+' / '+stats.observed+' 条可观察记录' : '暂无可观察样本' }}</small>
      </div>
      <div v-if="reviews"><span>人工定性率</span><strong>{{ stats.coverage }}</strong><small>已定性 {{ stats.reviewed }} 条</small></div>
      <div v-if="reviews"><span>复核确认率</span><strong>{{ stats.precision }}</strong>
        <small>{{ stats.reviewed ? '确认 '+stats.confirmed+' 条 · 误报 '+stats.falsePositive+' 条' : '暂无定性复核' }}</small>
      </div>
      <div v-else><span>暂未计入</span><strong>{{ stats.pending+stats.missing }} 条</strong>
        <small>未到期 {{ stats.pending }} 条 · 缺报 {{ stats.missing }} 条</small>
      </div>
    </div>
    <div class="grid-scroll" v-if="rows.length">
      <table aria-label="各风险等级效果">
        <thead><tr><th v-for="v in table[0]" :key="v">{{ v }}</th></tr></thead>
        <tbody><tr v-for="line in table.slice(1,-1)" :key="line[0]">
          <td v-for="(v,i) in line" :key="i">{{ v }}</td>
        </tr></tbody>
      </table>
    </div>
    <p>{{ method }} {{ samePrice(rows) }}</p>
    <p v-if="reviews">{{ reviewMethod }} 导出包含当前筛选的全部记录，省略反馈与备注。</p>
    <details><summary>查看分级标准与报告说明</summary>
      <p>{{ policy }} HTML 报告可在浏览器中打印或另存为 PDF。CSV 用于逐条核对。</p>
    </details>
  </section>
</template>

<style scoped>
.assessment {display:grid;gap:14px;min-width:0;font-size:14px;line-height:1.65}
.toolbar,.actions {display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.toolbar {justify-content:space-between}
h2 {margin:0;font-size:19px}
p,small,span {margin:0;color:var(--color-muted-strong)}
small {font-size:12px}
p[role=alert]{color:#ae261d}
.actions button {cursor:pointer;padding:9px 14px;border:1px solid var(--color-line-strong);border-radius:8px;color:var(--color-primary);background:white;font:inherit}
.actions button:first-child {background:var(--color-primary);color:white}
button:disabled {opacity:.55}
.indicators {display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:10px}
.indicators div {padding:14px 16px;background:var(--color-primary-soft);border-radius:10px}
strong {display:block;font-size:24px;line-height:1.5;font-variant-numeric:tabular-nums;color:var(--color-primary-dark)}
.grid-scroll {overflow:auto;min-width:0}
table {border-collapse:collapse;width:100%;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
th,td {padding:9px 12px;border-bottom:1px solid var(--color-line)}
th {color:var(--color-muted-strong);font-weight:500}
th:first-child,td:first-child {text-align:left}
summary {cursor:pointer;color:var(--color-primary)}
@media(max-width:600px){.indicators{grid-template-columns:1fr 1fr}.indicators div{padding:10px}.actions button{padding:8px 10px}.indicators div:last-child:nth-child(3){grid-column:1/-1}}
</style>
