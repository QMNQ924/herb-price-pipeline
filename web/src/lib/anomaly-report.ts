import type { AnomalyEvent, AnomalyResponse } from '../api/types'

export const levels = { high: '高风险', medium: '中风险', low: '低风险' }
export const states = { pending:'待复核', processing:'处理中', confirmed:'已确认', false_positive:'误报', ignored:'已忽略' }
const outcomes = { retained:'保留至少一半', faded:'不足一半或反向', pending:'未到观察日', missing:'观察日缺报' }
export const policy = '按未舍入的日涨跌幅绝对值分级。达到 15%，或达到 12% 且两条规则均命中，列为高风险。其余达到 8% 的列为中风险，剩余命中列为低风险。等级仅表示复核优先级。'
export const method = '以异动前一天报价为基准，若第 7 个自然日仍保留同方向价差的至少一半，计为延续。仅使用区间内观察日的实际报价，不补缺。该比例描述历史表现，不能衡量预测准确率或解释涨跌原因。'
export const reviewMethod = '定性率为已确认与误报合计占比。确认率只在这两类记录中计算。未抽查未命中样本，无法估计漏报率。'

export interface RiskEvent extends AnomalyEvent {
  risk: { level:keyof typeof levels; summary:string; action:string; version:string
    changes:{days:number;change:number|null}[] }
  follow_up: {date:string|null;price:string|null;state:keyof typeof outcomes}
}
export interface AnomalyReport extends AnomalyResponse { items:RiskEvent[]; model_enabled:boolean }
export type ReportRow = RiskEvent & AnomalyResponse['context'] & {
  series_id:number; status?:keyof typeof states; commentary?:string
}
export function comparisons(row:RiskEvent) {
  return row.risk.changes.map(c => `较 ${c.days} 天前 ${c.change === null ? '缺报' : (c.change>0?'+':'')+c.change.toFixed(2)+'%'}`).join(' · ')
}
export function outcome(row:RiskEvent) {
  const f = row.follow_up
  return [f.date, f.price && Number(f.price)+' 元', outcomes[f.state]].filter(Boolean).join(' · ')
}
export function ratio(n:number, total:number) {
  return total ? (100*n/total).toFixed(1)+'%' : '—'
}
export function evaluate(rows:ReportRow[]) {
  const count = (state:keyof typeof outcomes) => rows.filter(r=>r.follow_up.state===state).length
  const retained = count('retained'), observed = retained + count('faded')
  const same = rows.filter(r=>r.follow_up.price!==null && Number(r.price)===Number(r.follow_up.price)).length
  const confirmed = rows.filter(r=>r.status==='confirmed').length
  const falsePositive = rows.filter(r=>r.status==='false_positive').length
  const reviewed = confirmed + falsePositive
  return { total:rows.length, same, retained, observed, pending:count('pending'), missing:count('missing'),
    confirmed, falsePositive, reviewed, persistence:ratio(retained,observed),
    coverage:ratio(reviewed,rows.length), precision:ratio(confirmed,reviewed) }
}

export function samePrice(rows:ReportRow[]) {
  const {observed,same}=evaluate(rows)
  return observed ? `在 ${observed} 条可观察记录中，第 7 天有 ${same} 条与异动日同价。同价也计入延续，不代表期间持续涨跌。` : ''
}

export function breakdown(rows:ReportRow[], reviews:boolean) {
  const labels = ['风险等级','异动数','延续 / 可观察','延续率','未到期','缺报']
  if (reviews) labels.push('已确认','误报','定性率','确认率')
  function group(label:string, sample:ReportRow[]) {
    const e = evaluate(sample)
    const cells = [label,e.total,`${e.retained} / ${e.observed}`,e.persistence,e.pending,e.missing]
    if (reviews) cells.push(e.confirmed,e.falsePositive,e.coverage,e.precision)
    return cells
  }
  return [labels, ...Object.entries(levels).map(([key,label])=>group(label,rows.filter(r=>r.risk.level===key))),
    group('合计',rows)]
}

function evidence(row:ReportRow) {
  const interval = (a:number,b:number) => a.toFixed(2)+'% 至 '+b.toFixed(2)+'%'
  return `有效日涨跌幅 ${row.reference_count} 个，3σ 区间 ${interval(row.sigma_lower,row.sigma_upper)}，IQR 区间 ${interval(row.iqr_lower,row.iqr_upper)}。`
}

// Export only the fields listed here. Feedback and account data stay in the workspace.
function detail(r:ReportRow) {
  return [r.series_id,r.herb,r.market,r.origin,r.specification,r.date,levels[r.risk.level],
    Number(r.previous_price),Number(r.price),Number(r.change_percent),r.rules.join(' / '),evidence(r),
    r.risk.summary,comparisons(r),r.risk.action,outcome(r),r.status ? states[r.status] : '',r.commentary ?? '']
}
function cell(value:string|number) {
  if(typeof value==='number') return String(value)
  const safe = /^\s*[=+@\-]/.test(value) ? "'"+value : value
  return '"'+safe.replaceAll('"','""')+'"'
}
function escape(value:string|number) {
  return String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
}

function html(rows:ReportRow[], scope:string, reviews:boolean) {
  const table = breakdown(rows,reviews).map((line,i)=>{
    const tag = i ? 'td' : 'th'
    return '<tr>'+line.map(v=>`<${tag}>${escape(v)}</${tag}>`).join('')+'</tr>'
  }).join('')
  const entries = rows.map(r=> {
    const [id,herb,market,origin,spec,day,level,base,price,change,,bounds,summary,comparison,action,follow,status,model] = detail(r).map(escape)
    return `<article><h3>${day}　${herb} · ${market} · ${origin} · ${spec}　#${id}</h3>
      <b>${level}　${base} → ${price} 元　${change}%　${status}</b>
      <p>${summary} ${action}</p><p>${comparison}</p>${model ? '<p>本地模型解读 · '+model+'</p>' : ''}
      <p>${bounds}</p><p>第 7 天回看 · ${follow}</p></article>`
  }).join('')
  return `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>中药材异动风险报告</title><style>
    body{font:15px/1.65 "Microsoft YaHei",sans-serif;color:#19382e;margin:4% auto;padding:0 4%;max-width:1000px}
    h1{border-bottom:3px solid #257256}p{margin:.4em 0}article{border-top:1px solid #ccc;break-inside:avoid}
    table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:6px;text-align:left;border-bottom:1px solid #ccc}th,tr:last-child{background:#edf5f0}
    section{overflow:auto}@media print{body{font-size:10pt}table{font-size:9pt}section{overflow:visible}}
    </style><body><h1>中药材异动风险报告</h1><p>${escape(scope)}</p><p>导出时间（本机） ${escape(new Date().toLocaleString('zh-CN'))}</p>
    <h2>效果评价</h2><section><table>${table}</table></section>
    <p>${method} ${samePrice(rows)}</p>${reviews?'<p>'+reviewMethod+'</p>':''}
    <h2>分级依据</h2><p>daily-returns-v1 · 相邻日报价涨跌幅绝对值至少 5%，且超出此前 60 天的 3σ 或 IQR 区间，至少需要 30 个有效日涨跌幅。</p>
    <p>${policy}</p><p>报价沿用原始单位，以元展示。未核实重量单位。模型文字仅在已生成且通过校验时附列。</p>
    <h2>异动明细 · ${rows.length} 条</h2>${entries || '<p>当前范围无可列出的异动。</p>'}</body></html>`
}

export function downloadReport(rows:ReportRow[], scope:string, reviews:boolean, format:'html'|'csv') {
  const head = ['序列ID','药材','市场','产地','规格','日期','风险等级','前日报价（元）','当日报价（元）','日涨跌幅（%）',
    '触发规则','统计依据','异动解读','时点比较','复核建议','第7天回看','复核状态','本地模型解读','统计范围']
  const content = format==='html' ? html(rows,scope,reviews)
    : '\uFEFF'+[head,...rows.map(r=>[...detail(r),scope])].map(line=>line.map(cell).join(',')).join('\r\n')
  const link = document.createElement('a')
  const url = URL.createObjectURL(new Blob([content],{type:'text/'+format+';charset=utf-8'}))
  link.href=url
  link.download=`异动风险${format==='html'?'报告':'明细'}-${new Date().toISOString().slice(0,10)}.${format}`
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}
