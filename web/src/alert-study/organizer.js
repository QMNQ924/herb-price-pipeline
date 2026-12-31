$('title').textContent='异动预警 · 实验评价'
const cards = entries=>'<div class="cards">'+entries.map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('')+'</div>'
function score(rows){
  const counts={tp:0,fp:0,tn:0,fn:0}
  for(const r of rows){
    if(r.label==='待定')continue
    const positive=r.label==='需查'
    counts[(r.hit===positive?'t':'f')+(r.hit?'p':'n')]++
  }
  const {tp,fp,tn,fn}=counts, n=tp+fp+tn+fn
  const ratio=(a,b)=>b?a/b:null
  return {...counts,n,accuracy:ratio(tp+tn,n),precision:ratio(tp,tp+fp),recall:ratio(tp,tp+fn),
    f1:ratio(2*tp,2*tp+fp+fn),fpr:ratio(fp,fp+tn),fdr:ratio(fp,tp+fp)}
}
function indicators(r) {
  return cards([['准确率',pct(r?.accuracy)],['精确率',pct(r?.precision)],['召回率',pct(r?.recall)],
    ['F1',pct(r?.f1)],['误报率',pct(r?.fpr)],['预警中误报占比',pct(r?.fdr)]])+
    (r?'<p>有效 '+r.n+' 条　·　TP '+r.tp+'　FP '+r.fp+'　TN '+r.tn+'　FN '+r.fn+'</p>':'')
}
function list(rows,final){
  if(!rows.length)return '<small>无此类记录</small>'
  return '<div class="scroll"><table><thead><tr><th>日期</th><th>药材与市场</th><th>产地与规格</th><th>前日 → 当日</th><th>类型</th><th>'+
    (final?'人工依据':'第 7 天实价')+'</th></tr></thead><tbody>'+rows.map(r=>'<tr>'+
      [r.day,r.herb+' · '+r.market,r.origin+' · '+r.specification,r.previous+' → '+r.price,r.hit?'误报':'漏报',
       final?r.reason:r.after].map(c=>'<td>'+escapeText(c)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
function breakdown(rows,key){
  const lines=[]
  for(const name of new Set(rows.map(r=>r[key]))){
    const group=rows.filter(r=>r[key]===name)
    const stats=score(group)
    lines.push({name,total:group.length,...stats})
  }
  return lines
}
function groupTable(groups){
  const names={high:'高风险',medium:'中风险',low:'低风险',none:'未命中'}
  return '<div class="scroll"><table><thead><tr><th>分组</th><th>已定性 / 总计</th><th>TP</th><th>FP</th><th>TN</th><th>FN</th><th>预警中误报占比</th></tr></thead><tbody>'+
    groups.map(r=>'<tr>'+[names[r.name]||r.name,r.n+' / '+r.total,r.tp,r.fp,r.tn,r.fn,pct(r.fdr)].map(x=>'<td>'+escapeText(x)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
$('app').innerHTML='<section><h2>双人独立标注</h2><p>仅供研究负责人使用。将两份完整的 JSON 导入本页，所有计算在本机完成。待定与分歧需第三人复核。请勿将此页发给盲审人员。</p>'+
  '<div class="row actions"><label>A 组<input id="a" type="file" accept=".json"></label><label>B 组<input id="b" type="file" accept=".json"></label><button id="start" class="primary">检查并合并</button></div>'+
  '<div id="status"></div></section><div id="arbitration"></div><section id="result"></section>'+
  '<section id="objective"><h2>第 7 天实价对照</h2><p class="tip">只检验报价是否持续偏离。这些数字不能代替人工复核结论。</p>'+
  '<p>共 '+meta.evaluated+' 个可评价品规日，纳入全部 '+cases.length+' 次变价，其中命中 '+meta.hits+' 次。'+meta.eligible+' 次有第 7 天实价，其余 '+(cases.length-meta.eligible)+' 次未计分。</p>'+
  '<h3>口径一 · 第 7 天相对变价前一日仍同向偏离至少 5%</h3>'+indicators(meta.persistent)+
  '<small>此条件与触发规则共享幅度门槛。价格长期不变时，较高的一致性并不能证明识别了真正的风险。</small>'+
  '<details><summary>查看该口径下的分歧记录</summary>'+list(cases.filter(r=>r.persistent!=null&&r.hit!==r.persistent),false)+'</details>'+
  '<h3>口径二 · 第 7 天仍保留至少一半同向价差</h3>'+indicators(meta.retention)+
  '<small>两种口径均只评价变价日，第二种口径的实际负例仅 '+(meta.retention.fp+meta.retention.tn)+' 条，误报率对单条记录非常敏感。</small></section>'+
  '<section><h2>指标口径</h2><p>人工需查为正类，系统命中为预测正类。TP 为正确预警，FP 为误报，TN 为正确未报，FN 为漏报。准确率 = (TP + TN) / 有效数。精确率 = TP / (TP + FP)。召回率 = TP / (TP + FN)。F1 = 2TP / (2TP + FP + FN)。误报率 = FP / (FP + TN)。预警中误报占比 = FP / (TP + FP)。分母为零时显示横线。</p></section>'
function reset(){
  $('objective').style.display=''
  $('arbitration').innerHTML=''
  $('status').textContent=''
  $('result').innerHTML='<h2>人工评价 · 等待完整标注</h2>'+indicators(null)+'<small>未标注、待定和分歧不会自动视为无需核查。</small>'
}
reset()
$('a').onchange=$('b').onchange=reset
function combine(a,b){
  const first=checked(a,'A'),second=checked(b,'B')
  if(a.reviewer.toLowerCase()===b.reviewer.toLowerCase())throw Error('两名复核人的编号须不同')
  const count=(map,k)=>[...map.values()].filter(r=>r.label===k).length
  const agreed=cases.filter(r=>first.get(r.id).label===second.get(r.id).label).length
  const pe=choices.reduce((s,k)=>s+count(first,k)*count(second,k),0)/cases.length**2
  const kappa=pe===1?null:(agreed/cases.length-pe)/(1-pe)
  const conflicts=cases.filter(r=>first.get(r.id).label==='待定'||first.get(r.id).label!==second.get(r.id).label)
  const text='三分类原始一致率 '+pct(agreed/cases.length)+'　·　Cohen κ '+(kappa==null?'—':kappa.toFixed(3))+'　·　需仲裁 '+conflicts.length+' 条'
  $('status').textContent=text
  const decided=new Map()
  function finish(judge){
    if(conflicts.length && (!reviewerOK(judge)||[a.reviewer,b.reviewer].some(x=>x.toLowerCase()===judge.toLowerCase())))
      throw Error('请输入与前两人不同的第三人编号')
    if(conflicts.some(r=>!complete(decided.get(r.id))))throw Error('请完成全部争议条目。仍无法判定的条目选待定并写明理由。')
    const rows=cases.map(r=>{
      const final=decided.get(r.id)
      const one=first.get(r.id),two=second.get(r.id)
      return {...r,label:final?.label??one.label,reason:final?.reason??(one.reason+' / '+two.reason),
        reviewA:one,reviewB:two,adjudication:final??null}
    })
    const errors=rows.filter(r=>r.label!=='待定'&&r.hit!==(r.label==='需查'))
    const stats=score(rows)
    const groups={market:breakdown(rows,'market'),level:breakdown(rows,'level'),herb:breakdown(rows,'herb')}
    const unknown=rows.length-stats.n
    $('result').innerHTML='<h2>人工评价 · '+(unknown?'已定性子集':'变价日全量')+'</h2>'+indicators(stats)+
      '<p>定性覆盖率 '+pct(stats.n/rows.length)+'，排除待定 '+unknown+' 条。'+(unknown?'仅适用于已经定性的样本。':'')+'</p>'+
      '<h3>误报与漏报明细</h3>'+list(errors,true)+'<h3>按市场</h3>'+groupTable(groups.market)+
      '<h3>按风险等级</h3>'+groupTable(groups.level)+'<details><summary>按药材</summary>'+groupTable(groups.herb)+'</details>'+
      '<div class="row"><button class="primary" id="report">导出完整评价 JSON</button><button id="print">打印或另存为 PDF</button></div>'
    $('report').onclick=()=>download('预警人工评价-'+meta.batch,{meta,reviewers:[a.reviewer,b.reviewer,judge],
      agreement:agreed/rows.length,kappa,adjudicated:conflicts.length,unknown,stats,groups,rows})
    $('print').onclick=()=>window.print()
    $('arbitration').innerHTML=''
    $('objective').style.display=''
    note('计算完成。导出文件包含匿名编号和理由，请仅供研究使用。')
  }
  if(!conflicts.length)return finish(null)
  $('objective').style.display='none'
  $('arbitration').innerHTML='<section><h2>第三人复核</h2><small>仅展示当日可得证据。请在查看下方实价对照之前完成复核。</small>'+
    '<label>第三人匿名编号<input id="judge" maxlength="24"></label><div id="focus" class="stack"></div>'+
    '<div class="row"><button id="prev">上一条</button><button id="next">下一条</button><button id="apply" class="primary">完成并评价</button></div></section>'
  let pos=0
  function show(i){
    pos=i
    const r=conflicts[pos]
    $('focus').innerHTML='<b>争议 '+(pos+1)+' / '+conflicts.length+'</b>'+facts(r)+question(decided.get(r.id))
    $('focus').oninput=()=>decided.set(r.id,currentRow(r.id))
    $('prev').disabled=pos===0
    $('next').disabled=pos===conflicts.length-1
  }
  $('prev').onclick=()=>show(pos-1)
  $('next').onclick=()=>show(pos+1)
  $('apply').onclick=()=>{try{finish($('judge').value.trim())}catch(e){note(e.message)}}
  show(0)
}
$('start').onclick=async()=>{
  reset()
  note('')
  try{combine(...await Promise.all([loadFile($('a')),loadFile($('b'))]))}
  catch(e){note(e.message)}
}
